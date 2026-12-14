"""ReSpark iptables DNAT Manager.

Install: create DNAT rule to intercept MQTT traffic (port 1884 → local broker).
Uninstall: remove all DNAT rules, restore factory state.
Every change is logged (D30).
"""

from __future__ import annotations

import asyncio
import subprocess
from typing import Any, List, Optional

# Chain used for DNAT rules
CHAIN = "RESPARK_DNAT"
# Port the original MQTT broker listens on
MQTT_PORT = 1884
# Local broker port (where the agent bridges to)
LOCAL_MQTT_PORT = 1884


class IptablesError(Exception):
    """Raised on iptables command errors."""
    pass


def _run_iptables(args: List[str], logger: Any = None, action: str = "") -> str:
    """Run an iptables command and return stdout."""
    cmd = ["iptables"] + args
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            err = result.stderr.strip()
            if logger:
                logger.iptables(action, " ".join(args), "error", err, level="ERROR")
            raise IptablesError(f"iptables {' '.join(args)}: {err}")
        if logger:
            logger.iptables(action, " ".join(args), "ok", result.stdout.strip())
        return result.stdout.strip()
    except subprocess.TimeoutExpired:
        if logger:
            logger.iptables(action, " ".join(args), "error", "timeout", level="ERROR")
        raise IptablesError(f"iptables {' '.join(args)}: timeout")
    except FileNotFoundError:
        if logger:
            logger.iptables(action, " ".join(args), "error", "iptables not found", level="ERROR")
        raise IptablesError("iptables not found")


async def _run_iptables_async(args: List[str], logger: Any = None, action: str = "") -> str:
    """Async wrapper around _run_iptables."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _run_iptables, args, logger, action)


class IptablesDNATManager:
    """Manage iptables DNAT rules for MQTT interception."""

    def __init__(self, logger: Any = None, mqtt_port: int = MQTT_PORT) -> None:
        self._logger = logger
        self.mqtt_port = mqtt_port
        self._installed = False

    async def install_dnat(self) -> bool:
        """Create DNAT rule: intercept outbound MQTT traffic to local broker.

        Creates a dedicated chain RESPARK_DNAT in the nat table.
        """
        try:
            # Create custom chain (ignore error if already exists)
            try:
                await _run_iptables_async(
                    ["-t", "nat", "-N", CHAIN],
                    self._logger, "install_chain"
                )
            except IptablesError:
                pass  # Chain already exists

            # Flush existing rules in our chain
            try:
                await _run_iptables_async(
                    ["-t", "nat", "-F", CHAIN],
                    self._logger, "flush_chain"
                )
            except IptablesError:
                pass

            # Add DNAT rule: redirect outbound MQTT to local broker
            await _run_iptables_async(
                ["-t", "nat", "-A", CHAIN,
                 "-p", "tcp",
                 "--dport", str(self.mqtt_port),
                 "-j", "DNAT",
                 "--to-destination", f"127.0.0.1:{LOCAL_MQTT_PORT}"],
                self._logger, "add_dnat_rule"
            )

            # Insert jump from OUTPUT chain to our chain
            # First remove any existing jump to avoid duplicates
            try:
                await _run_iptables_async(
                    ["-t", "nat", "-D", "OUTPUT",
                     "-p", "tcp",
                     "--dport", str(self.mqtt_port),
                     "-j", CHAIN],
                    self._logger, "remove_old_jump"
                )
            except IptablesError:
                pass

            await _run_iptables_async(
                ["-t", "nat", "-I", "OUTPUT", "1",
                 "-p", "tcp",
                 "--dport", str(self.mqtt_port),
                 "-j", CHAIN],
                self._logger, "insert_jump_rule"
            )

            self._installed = True
            if self._logger:
                self._logger.iptables("install_dnat", f"port={self.mqtt_port}", "ok",
                                      f"chain={CHAIN}, local_port={LOCAL_MQTT_PORT}")
            return True
        except IptablesError as e:
            if self._logger:
                self._logger.iptables("install_dnat", f"port={self.mqtt_port}", "error",
                                      str(e), level="ERROR")
            return False

    async def remove_dnat(self) -> bool:
        """Remove all DNAT rules, restore factory state."""
        try:
            # Remove jump rule from OUTPUT
            try:
                await _run_iptables_async(
                    ["-t", "nat", "-D", "OUTPUT",
                     "-p", "tcp",
                     "--dport", str(self.mqtt_port),
                     "-j", CHAIN],
                    self._logger, "remove_jump"
                )
            except IptablesError:
                pass

            # Flush our chain
            try:
                await _run_iptables_async(
                    ["-t", "nat", "-F", CHAIN],
                    self._logger, "flush_chain"
                )
            except IptablesError:
                pass

            # Delete our chain
            try:
                await _run_iptables_async(
                    ["-t", "nat", "-X", CHAIN],
                    self._logger, "delete_chain"
                )
            except IptablesError:
                pass

            self._installed = False
            if self._logger:
                self._logger.iptables("remove_dnat", f"port={self.mqtt_port}", "ok",
                                      f"chain={CHAIN}")
            return True
        except IptablesError as e:
            if self._logger:
                self._logger.iptables("remove_dnat", f"port={self.mqtt_port}", "error",
                                      str(e), level="ERROR")
            return False

    async def is_installed(self) -> bool:
        """Check if our DNAT rules are active."""
        try:
            output = await _run_iptables_async(
                ["-t", "nat", "-L", "OUTPUT", "-n", "--line-numbers"],
                self._logger, "check_rules"
            )
            return CHAIN in output
        except IptablesError:
            return False

    async def get_rules(self) -> List[str]:
        """Return current nat OUTPUT rules as a list of strings."""
        try:
            output = await _run_iptables_async(
                ["-t", "nat", "-L", "OUTPUT", "-n"],
                self._logger, "list_rules"
            )
            return output.splitlines()
        except IptablesError:
            return []
