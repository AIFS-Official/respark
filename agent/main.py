"""ReSpark Home Agent — Main asyncio event loop.

Connects to VPS via WebSocket+JSON (D27), reads battery Modbus registers,
manages iptables DNAT, and handles self-uninstall (D29).

Architecture:
    1. Bootstrap: load config, obtain JWT token
    2. Connect WebSocket to wss://respark.cloud/mqtt
    3. Heartbeat loop (≤45s to survive Cloudflare 100s timeout)
    4. Modbus telemetry loop (read registers, send to VPS)
    5. Control command handler (execute, verify, report)
    6. Self-uninstall handler (D29)
"""

from __future__ import annotations

import asyncio
import json
import signal
import sys
import time
from typing import Any, Dict, Optional

from .config import AgentConfig
from .logger import AgentLogger, INFO
from .modbus import ModbusRTUClient, ModbusError, ModbusReadOnlyViolation
from .iptables import IptablesDNATManager
from .uninstall import SelfUninstaller

# Protocol constants
PING_INTERVAL = 45  # Cloudflare closes idle WS at 100s; ping at 45s
TELEMETRY_INTERVAL = 30  # Read Modbus telemetry every 30s
MAX_RECONNECT_ATTEMPTS = 5


class ReSparkAgent:
    """Main agent orchestrator."""

    def __init__(self) -> None:
        self.config = AgentConfig()
        self.logger = AgentLogger(
            level=self.config.get("log_level", "INFO"),
            stdout=True,
        )
        self.modbus: Optional[ModbusRTUClient] = None
        self.ws: Optional[Any] = None  # websockets connection
        self.iptables_mgr = IptablesDNATManager(logger=self.logger)
        self.uninstaller = SelfUninstaller(logger=self.logger, config=self.config)
        self._shutdown = asyncio.Event()
        self._token: Optional[str] = None
        self._reconnect_attempts = 0
        self._ws_url: str = self.config.ws_url

    async def run(self) -> None:
        """Main entry point — runs until shutdown signal."""
        self.logger.info("agent", "startup", "respark-agent", "ok",
                         f"version={self.config.get('agent_version', 'unknown')}")

        # Setup signal handlers
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda: asyncio.create_task(self.shutdown()))

        # Step 1: Authenticate and get JWT token
        if not await self._authenticate():
            self.logger.error("agent", "auth", "JWT", "error",
                              "Failed to obtain token — cannot start")
            return

        # Step 2: Connect Modbus
        await self._init_modbus()

        # Step 3: Run main loop (WebSocket + telemetry)
        await self._main_loop()

    async def shutdown(self) -> None:
        """Graceful shutdown."""
        self.logger.info("agent", "shutdown", "signal", "initiated")
        self._shutdown.set()
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
        if self.modbus:
            await self.modbus.disconnect()

    # --- Authentication ---------------------------------------------------

    async def _authenticate(self) -> bool:
        """Obtain JWT token from VPS via HTTP POST to /api/auth/agent-login."""
        if self.config.is_token_valid():
            self._token = self.config.get_token()
            self.logger.info("agent", "auth", "JWT", "ok", "using cached token")
            return True

        import aiohttp  # or fall back to requests in executor

        server = self.config.server_url
        endpoint = self.config.auth_endpoint
        url = f"{server}{endpoint}"

        payload = {
            "serial": self.config.serial,
            "model": self.config.model,
            "firmware": self.config.firmware,
            "agent_version": self.config.get("agent_version", "2.0.0-99"),
        }

        self.logger.info("agent", "auth", url, "requesting", f"serial={self.config.serial}")

        try:
            # Use aiohttp for async HTTP
            import aiohttp
            async with aiohttp.ClientSession() as session:
                async with session.post(url, json=payload, timeout=15) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        token = data.get("token") or data.get("access_token")
                        expires_in = data.get("expires_in", 3600)
                        if token:
                            self._token = token
                            self.config.set_token(token, expires_in)
                            self.logger.info("agent", "auth", url, "ok",
                                             f"expires_in={expires_in}s")
                            return True
                        else:
                            self.logger.error("agent", "auth", url, "error",
                                              "No token in response")
                            return False
                    else:
                        body = await resp.text()
                        self.logger.error("agent", "auth", url, "error",
                                          f"HTTP {resp.status}: {body[:200]}")
                        return False
        except ImportError:
            # Fallback: use requests in executor (OpenWrt may lack aiohttp)
            return await self._authenticate_fallback()
        except Exception as e:
            self.logger.error("agent", "auth", url, "error", str(e))
            return False

    async def _authenticate_fallback(self) -> bool:
        """Fallback auth using requests in a thread executor."""
        import concurrent.futures
        loop = asyncio.get_event_loop()

        def _do_auth() -> Optional[str]:
            try:
                import requests
                server = self.config.server_url
                endpoint = self.config.auth_endpoint
                url = f"{server}{endpoint}"
                payload = {
                    "serial": self.config.serial,
                    "model": self.config.model,
                    "firmware": self.config.firmware,
                }
                resp = requests.post(url, json=payload, timeout=15)
                if resp.status_code == 200:
                    data = resp.json()
                    token = data.get("token") or data.get("access_token")
                    expires_in = data.get("expires_in", 3600)
                    if token:
                        self._token = token
                        self.config.set_token(token, expires_in)
                        self.logger.info("agent", "auth", url, "ok",
                                         f"expires_in={expires_in}s (fallback)")
                        return token
                self.logger.error("agent", "auth", url, "error",
                                  f"HTTP {resp.status_code}")
                return None
            except Exception as e:
                self.logger.error("agent", "auth", url, "error", str(e))
                return None

        with concurrent.futures.ThreadPoolExecutor() as pool:
            token = await loop.run_in_executor(pool, _do_auth)
            return token is not None

    # --- Modbus initialization --------------------------------------------

    async def _init_modbus(self) -> None:
        """Initialize Modbus RTU client."""
        self.modbus = ModbusRTUClient(
            port=self.config.modbus_port,
            baudrate=self.config.modbus_baud,
            slave=self.config.modbus_slave,
            timeout=self.config.modbus_timeout,
            logger=self.logger,
        )
        connected = await self.modbus.connect()
        if not connected:
            self.logger.error("agent", "modbus", self.config.modbus_port, "error",
                              "Failed to connect to Modbus — telemetry will be unavailable")

    # --- Main loop --------------------------------------------------------

    async def _main_loop(self) -> None:
        """Main asyncio loop: WebSocket + telemetry."""
        while not self._shutdown.is_set():
            try:
                await self._ws_connect()
                self._reconnect_attempts = 0

                # Run WS receiver and telemetry concurrently
                await asyncio.gather(
                    self._ws_receive_loop(),
                    self._telemetry_loop(),
                    self._ping_loop(),
                    return_exceptions=True,
                )
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error("agent", "main_loop", "ws", "error", str(e))

            # Reconnect with exponential backoff
            if not self._shutdown.is_set():
                await self._backoff_reconnect()

    async def _ws_connect(self) -> None:
        """Connect WebSocket to VPS."""
        import websockets

        # A drop later than the token lifetime must not be terminal: refresh
        # the JWT before reconnecting (is_token_valid was only consulted once
        # at startup, so the old code reused an expired token forever and the
        # device stayed offline until a physical power-cycle).
        if not self._token or not self.config.is_token_valid():
            self.logger.info("agent", "auth", "renew", "token missing/expired",
                             "re-authenticating before reconnect")
            if not await self._authenticate():
                raise RuntimeError("re-authentication failed")

        headers = {"Authorization": f"Bearer {self._token}"}
        self.logger.ws("connect", self._ws_url, "connecting")
        self.ws = await websockets.connect(
            self._ws_url,
            extra_headers=headers,
            ping_interval=None,  # We handle pings ourselves
            close_timeout=5,
        )
        self.logger.ws("connect", self._ws_url, "ok")

        # Send initial registration
        reg_msg = {
            "type": "agent_register",
            "serial": self.config.serial,
            "model": self.config.model,
            "firmware": self.config.firmware,
            "agent_version": self.config.get("agent_version", "2.0.0-99"),
        }
        await self.ws.send(json.dumps(reg_msg))
        self.logger.ws("register", self._ws_url, "ok", f"serial={self.config.serial}")

    async def _ws_receive_loop(self) -> None:
        """Receive and dispatch control commands from VPS."""
        try:
            async for message in self.ws:
                try:
                    msg = json.loads(message)
                    await self._handle_command(msg)
                except json.JSONDecodeError:
                    self.logger.ws("receive", self._ws_url, "error", "Invalid JSON")
                except Exception as e:
                    self.logger.ws("receive", self._ws_url, "error", str(e), level="ERROR")
        except Exception as e:
            self.logger.ws("receive", self._ws_url, "disconnected", str(e))

    async def _ping_loop(self) -> None:
        """Send periodic pings to keep WebSocket alive (Cloudflare 100s timeout)."""
        while not self._shutdown.is_set():
            try:
                await asyncio.wait_for(self._shutdown.wait(), timeout=PING_INTERVAL)
                break  # Shutdown signaled
            except asyncio.TimeoutError:
                pass
            if self.ws and self.ws.open:
                try:
                    await self.ws.send(json.dumps({"type": "ping", "ts": int(time.time())}))
                    self.logger.ws("ping", self._ws_url, "ok")
                except Exception as e:
                    self.logger.ws("ping", self._ws_url, "error", str(e), level="WARNING")
                    break

    async def _telemetry_loop(self) -> None:
        """Periodically read Modbus telemetry and send to VPS in real-time (D30).

        Telemetry is NOT stored locally — sent immediately via WebSocket
        to preserve flash storage (16MB constraint).
        """
        while not self._shutdown.is_set():
            try:
                await asyncio.wait_for(self._shutdown.wait(), timeout=TELEMETRY_INTERVAL)
                break  # Shutdown signaled
            except asyncio.TimeoutError:
                pass

            if not self.modbus or not self.modbus.is_connected:
                continue
            if not self.ws or not self.ws.open:
                continue

            try:
                telemetry = await self.modbus.read_all_telemetry()
                telemetry["type"] = "telemetry"
                telemetry["serial"] = self.config.serial
                telemetry["timestamp"] = int(time.time())
                await self.ws.send(json.dumps(telemetry))
                self.logger.ws("telemetry", self._ws_url, "ok",
                               f"fields={len(telemetry) - 3}")
            except ModbusError as e:
                self.logger.ws("telemetry", self._ws_url, "error", str(e), level="WARNING")
            except Exception as e:
                self.logger.ws("telemetry", self._ws_url, "error", str(e), level="ERROR")

    # --- Command handling -------------------------------------------------

    async def _handle_command(self, msg: Dict[str, Any]) -> None:
        """Process a control command from the VPS."""
        cmd_type = msg.get("type", "")
        cmd_id = msg.get("id", "")
        payload = msg.get("payload", {})

        self.logger.ws("command", cmd_id, "received", f"type={cmd_type}")

        if cmd_type == "self_uninstall":
            await self._handle_self_uninstall()
        elif cmd_type == "set_charge_setpoint":
            await self._handle_set_setpoint(payload, cmd_id)
        elif cmd_type == "pong":
            pass  # Heartbeat reply, no action needed
        elif cmd_type == "reboot":
            await self._handle_reboot(cmd_id)
        else:
            self.logger.ws("command", cmd_id, "unknown", f"type={cmd_type}", level="WARNING")
            await self._send_result(cmd_id, "error", f"Unknown command: {cmd_type}")

    async def _handle_self_uninstall(self) -> None:
        """Execute self-uninstall (D29)."""
        self.logger.critical("agent", "self_uninstall", "D29", "ok",
                             "VPS requested self-uninstall")
        self.uninstaller.set_ws_client(self.ws)
        await self.uninstaller.uninstall()
        await self.shutdown()

    async def _handle_set_setpoint(self, payload: Dict[str, Any], cmd_id: str) -> None:
        """Handle charge power setpoint change (register 89)."""
        value = payload.get("charge_power_setpoint_pct")
        if value is None:
            await self._send_result(cmd_id, "error", "Missing charge_power_setpoint_pct")
            return

        try:
            value = int(value)
            if not (0 <= value <= 100):
                await self._send_result(cmd_id, "error", "Value must be 0-100")
                return
        except (ValueError, TypeError):
            await self._send_result(cmd_id, "error", "Invalid value type")
            return

        if not self.modbus or not self.modbus.is_connected:
            await self._send_result(cmd_id, "error", "Modbus not connected")
            return

        try:
            await self.modbus.write_register(89, value)
            # Verify: read back
            read_back = await self.modbus.read_scaled(89)
            await self._send_result(cmd_id, "ok", f"setpoint={value}, read_back={read_back}")
        except ModbusReadOnlyViolation as e:
            await self._send_result(cmd_id, "error", f"Read-only violation: {e}")
        except ModbusError as e:
            await self._send_result(cmd_id, "error", str(e))

    async def _handle_reboot(self, cmd_id: str) -> None:
        """Handle gateway reboot command."""
        await self._send_result(cmd_id, "ok", "Reboot initiated")
        self.logger.critical("agent", "reboot", "system", "ok", "Gateway reboot requested")
        subprocess.run(["/sbin/reboot"], timeout=10)

    async def _send_result(self, cmd_id: str, result: str, detail: str = "") -> None:
        """Send command result back to VPS."""
        if not self.ws or not self.ws.open:
            return
        try:
            msg = {
                "type": "command_result",
                "id": cmd_id,
                "result": result,
                "detail": detail,
                "timestamp": int(time.time()),
            }
            await self.ws.send(json.dumps(msg))
            self.logger.ws("result", cmd_id, result, detail)
        except Exception as e:
            self.logger.ws("result", cmd_id, "error", str(e), level="ERROR")

    # --- Reconnect logic --------------------------------------------------

    async def _backoff_reconnect(self) -> None:
        """Exponential backoff before reconnecting."""
        self._reconnect_attempts += 1
        if self._reconnect_attempts > MAX_RECONNECT_ATTEMPTS:
            # Reset counter after sustained failures
            self._reconnect_attempts = 1

        delay = min(
            self.config.reconnect_initial * (self.config.reconnect_factor ** (self._reconnect_attempts - 1)),
            self.config.reconnect_max,
        )
        self.logger.info("agent", "reconnect", f"attempt={self._reconnect_attempts}",
                         f"delay={delay}s")
        try:
            await asyncio.wait_for(self._shutdown.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass


async def main() -> None:
    """Entry point for respark-agent."""
    agent = ReSparkAgent()
    await agent.run()


if __name__ == "__main__":
    asyncio.run(main())
