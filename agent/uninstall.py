"""ReSpark Self-Uninstall Module (D29, D30).

When the VPS sends a self_uninstall command, this module cleans up:
  - Agent files (/opt/respark-agent/)
  - Init script (/etc/init.d/respark-agent)
  - iptables DNAT rules
  - Crontab entries
  - Log files (/var/log/respark-agent.log)

D30 additions:
  - Encrypt local logs with user's public key before deletion
  - Upload encrypted logs to VPS (POST /api/devices/{id}/logs)
  - Hybrid encryption: RSA-2048-OAEP + AES-256-CBC
  - Key pair generation (if not exists)

After cleanup, it reports device.deleted_at back to the VPS.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any, Optional

# Paths to clean up
AGENT_DIR = Path("/opt/respark-agent")
INIT_SCRIPT = Path("/etc/init.d/respark-agent")
CONFIG_DIR = Path("/etc/respark")
LOG_FILE = Path("/var/log/respark-agent.log")
CRON_FILE = Path("/etc/crontabs/root")

# D30: Key pair paths
KEY_DIR = CONFIG_DIR / "keys"
PUBKEY_CACHE = KEY_DIR / "public.pem"
PRIVKEY_CACHE = KEY_DIR / "private.pem"


class UninstallError(Exception):
    """Raised when uninstall encounters a fatal error."""
    pass


class SelfUninstaller:
    """Handles agent self-cleanup when VPS sends self_uninstall command."""

    def __init__(self, logger: Any = None, config: Any = None) -> None:
        self._logger = logger
        self._config = config
        self._ws_client: Any = None  # WebSocket client for reporting back

    def set_ws_client(self, ws_client: Any) -> None:
        """Set the WebSocket client for post-cleanup reporting."""
        self._ws_client = ws_client

    async def uninstall(self) -> bool:
        """Execute full self-cleanup. Returns True on success.

        Order matters:
        1. Stop the init service first (kills the running process)
        2. Encrypt and upload logs (D30)
        3. Delete local log (after successful upload)
        4. Remove iptables rules
        5. Remove files
        6. Remove crontab
        7. Remove config
        8. Report to VPS (if WS still alive)
        """
        if self._logger:
            self._logger.info("uninstall", "self_uninstall", "start", "D29+D30 cleanup initiated")

        success = True

        # Step 1: Stop service
        await self._stop_service()

        # Step 2: Encrypt and upload log (D30)
        log_delivered = await self._encrypt_and_upload_log()

        # Step 3: Delete local log — only when the upload actually reached
        # the VPS (or there was nothing to deliver); on any failure branch
        # keep the audit trail on the device instead of destroying it
        if log_delivered:
            await self._remove_log()
        elif self._logger:
            self._logger.warning("uninstall", "remove_log", str(LOG_FILE),
                                 "kept: log upload did not succeed")

        # Step 4: Remove iptables DNAT
        await self._remove_iptables()

        # Step 5: Remove agent files
        await self._remove_files()

        # Step 6: Remove crontab
        await self._remove_crontab()

        # Step 7: Remove config
        await self._remove_config()

        # Step 8: Report to VPS (if WS is still alive)
        await self._report_to_vps()

        return success

    async def _stop_service(self) -> None:
        """Disable (not stop) the init service.

        Running 'init stop' here ran as a subprocess of the agent and killed
        the uninstaller itself (the uninstaller IS the service process), so
        steps 2-8 — log encryption/upload, iptables, crontab, config removal,
        the device_deleted report — never completed, and procd respawned the
        agent. Disabling removes it from boot; procd's respawn retries die on
        the removed files; the process exits on its own after the final step.
        """
        try:
            if INIT_SCRIPT.exists():
                proc = subprocess.run(
                    [str(INIT_SCRIPT), "disable"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if self._logger:
                    self._logger.command("disable_service", str(INIT_SCRIPT),
                                         "ok" if proc.returncode == 0 else "error",
                                         proc.stdout.strip())
        except Exception as e:
            if self._logger:
                self._logger.command("disable_service", str(INIT_SCRIPT), "error", str(e), level="ERROR")

    async def _remove_iptables(self) -> None:
        """Remove iptables DNAT rules using the iptables manager."""
        try:
            from .iptables import IptablesDNATManager
            mgr = IptablesDNATManager(logger=self._logger)
            await mgr.remove_dnat()
            if self._logger:
                self._logger.iptables("uninstall_remove_dnat", "all", "ok")
        except Exception as e:
            if self._logger:
                self._logger.iptables("uninstall_remove_dnat", "all", "error", str(e), level="ERROR")

    async def _remove_files(self) -> None:
        """Remove agent installation directory and init script."""
        try:
            if AGENT_DIR.exists():
                shutil.rmtree(str(AGENT_DIR), ignore_errors=True)
                if self._logger:
                    self._logger.command("remove_files", str(AGENT_DIR), "ok")
            else:
                if self._logger:
                    self._logger.command("remove_files", str(AGENT_DIR), "not_found")

            if INIT_SCRIPT.exists():
                INIT_SCRIPT.unlink()
                if self._logger:
                    self._logger.command("remove_files", str(INIT_SCRIPT), "ok")

            # Remove logrotate config
            logrotate_conf = Path("/etc/logrotate.d/respark-agent")
            if logrotate_conf.exists():
                logrotate_conf.unlink()
                if self._logger:
                    self._logger.command("remove_files", str(logrotate_conf), "ok")
        except Exception as e:
            if self._logger:
                self._logger.command("remove_files", str(AGENT_DIR), "error", str(e), level="ERROR")

    async def _remove_crontab(self) -> None:
        """Remove agent-related crontab entries."""
        try:
            if CRON_FILE.exists():
                with open(str(CRON_FILE), "r") as f:
                    lines = f.readlines()
                # Filter out respark-related lines
                filtered = [l for l in lines if "respark" not in l.lower()]
                with open(str(CRON_FILE), "w") as f:
                    f.writelines(filtered)
                if self._logger:
                    self._logger.command("remove_crontab", str(CRON_FILE), "ok",
                                         f"removed {len(lines) - len(filtered)} entries")
        except Exception as e:
            if self._logger:
                self._logger.command("remove_crontab", str(CRON_FILE), "error", str(e), level="ERROR")

    async def _remove_config(self) -> None:
        """Remove agent configuration directory."""
        try:
            if CONFIG_DIR.exists():
                shutil.rmtree(str(CONFIG_DIR), ignore_errors=True)
                if self._logger:
                    self._logger.command("remove_config", str(CONFIG_DIR), "ok")
        except Exception as e:
            if self._logger:
                self._logger.command("remove_config", str(CONFIG_DIR), "error", str(e), level="ERROR")

    async def _remove_log(self) -> None:
        """Remove the agent log file."""
        try:
            if LOG_FILE.exists():
                LOG_FILE.unlink()
                if self._logger:
                    self._logger.command("remove_log", str(LOG_FILE), "ok")
        except Exception as e:
            if self._logger:
                self._logger.command("remove_log", str(LOG_FILE), "error", str(e), level="ERROR")

    async def _report_to_vps(self) -> None:
        """Report device.deleted_at to VPS via WebSocket."""
        if self._ws_client is None:
            return
        try:
            import json
            report = {
                "type": "device_deleted",
                "action": "self_uninstall_complete",
                "timestamp": int(asyncio.get_event_loop().time()),
                "status": "success",
            }
            await self._ws_client.send(json.dumps(report))
            if self._logger:
                self._logger.ws("report_uninstall", "wss://respark.cloud/mqtt", "ok")
        except Exception as e:
            # Can't log to file anymore (log removed), print to stderr
            print(f"[uninstall] VPS report failed: {e}", flush=True)

    # --- D30: Key management and encrypted log upload --------------------

    def _generate_keypair(self) -> None:
        """Generate RSA-2048 key pair and save to local cache.

        Private key is saved unencrypted locally (it will be encrypted
        with user password and uploaded to VPS during registration).
        Public key is saved for local use and uploaded to VPS.
        """
        try:
            from cryptography.hazmat.primitives.asymmetric import rsa
            from cryptography.hazmat.primitives import serialization

            KEY_DIR.mkdir(parents=True, exist_ok=True)

            private_key = rsa.generate_private_key(
                public_exponent=65537,
                key_size=2048,
            )
            public_key = private_key.public_key()

            # Save private key (unencrypted locally — chmod to owner-only,
            # the default umask would leave it world-readable)
            priv_pem = private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
            PRIVKEY_CACHE.write_bytes(priv_pem)
            try:
                PRIVKEY_CACHE.chmod(0o600)
                KEY_DIR.chmod(0o700)
            except OSError:
                pass

            # Save public key
            pub_pem = public_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            PUBKEY_CACHE.write_bytes(pub_pem)

            if self._logger:
                self._logger.info("uninstall", "generate_keypair", str(KEY_DIR), "ok",
                                  "RSA-2048 key pair generated")
        except Exception as e:
            if self._logger:
                self._logger.error("uninstall", "generate_keypair", str(KEY_DIR), "error", str(e))

    async def _get_public_key(self) -> Optional[str]:
        """Fetch public key from VPS or local cache.

        Returns the PEM-encoded public key string, or None if unavailable.
        """
        # Try VPS first (most up-to-date)
        if self._config and self._config.serial:
            try:
                server = self._config.server_url
                serial = self._config.serial
                url = f"{server}/api/devices/{serial}/public-key"

                token = self._config.get_token() or ""
                headers = {"Authorization": f"Bearer {token}"}

                import aiohttp
                async with aiohttp.ClientSession() as session:
                    async with session.get(url, headers=headers, timeout=10) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            pubkey_pem = data.get("public_key", "")
                            if pubkey_pem:
                                # Cache locally for future use
                                KEY_DIR.mkdir(parents=True, exist_ok=True)
                                PUBKEY_CACHE.write_text(pubkey_pem)
                                if self._logger:
                                    self._logger.info("uninstall", "get_public_key", url, "ok",
                                                      "from VPS")
                                return pubkey_pem
                        else:
                            if self._logger:
                                self._logger.warning("uninstall", "get_public_key", url,
                                                    f"HTTP {resp.status}")
            except Exception as e:
                if self._logger:
                    self._logger.warning("uninstall", "get_public_key", "vps", "error", str(e))

        # Fall back to local cache
        if PUBKEY_CACHE.exists():
            if self._logger:
                self._logger.info("uninstall", "get_public_key", str(PUBKEY_CACHE), "ok",
                                  "from local cache")
            return PUBKEY_CACHE.read_text()

        # No key available — generate one as fallback
        if self._logger:
            self._logger.warning("uninstall", "get_public_key", "none", "warning",
                                "no public key found, generating new pair")
        self._generate_keypair()
        if PUBKEY_CACHE.exists():
            return PUBKEY_CACHE.read_text()

        return None

    async def _encrypt_and_upload_log(self) -> bool:
        """Encrypt local log with public key and upload to VPS.

        Returns True when the log was uploaded (or there was nothing to
        deliver) — False on every failure branch, so the caller can keep
        the local audit trail instead of deleting an undelivered log.

        Uses hybrid encryption:
        - RSA-2048-OAEP encrypts a random AES-256 key
        - AES-256-CBC encrypts the log data
        - Payload format: [enc_key_len:4][enc_key][iv:16][enc_log]
        """
        if not LOG_FILE.exists():
            if self._logger:
                self._logger.info("uninstall", "upload_log", str(LOG_FILE), "not_found")
            return True

        # Get public key
        pubkey_pem = await self._get_public_key()
        if not pubkey_pem:
            if self._logger:
                self._logger.warning("uninstall", "upload_log", "skipped", "no public key available")
            return False

        if not self._config or not self._config.serial:
            if self._logger:
                self._logger.warning("uninstall", "upload_log", "skipped", "no serial/config")
            return False

        try:
            from cryptography.hazmat.primitives.asymmetric import padding
            from cryptography.hazmat.primitives import serialization, hashes
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

            public_key = serialization.load_pem_public_key(pubkey_pem.encode())

            # Read log file
            log_data = LOG_FILE.read_bytes()
            if not log_data:
                if self._logger:
                    self._logger.info("uninstall", "upload_log", str(LOG_FILE), "empty")
                return True  # empty log: nothing to preserve

            # Generate random AES key and IV
            aes_key = os.urandom(32)
            iv = os.urandom(16)

            # Encrypt log with AES-256-CBC
            cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
            encryptor = cipher.encryptor()

            # PKCS7 padding
            pad_len = 16 - (len(log_data) % 16)
            padded = log_data + bytes([pad_len] * pad_len)
            encrypted_log = encryptor.update(padded) + encryptor.finalize()

            # Encrypt AES key with RSA-OAEP
            encrypted_key = public_key.encrypt(
                aes_key,
                padding.OAEP(
                    mgf=padding.MGF1(algorithm=hashes.SHA256()),
                    algorithm=hashes.SHA256(),
                    label=None,
                ),
            )

            # Pack payload: [enc_key_len:4][enc_key][iv:16][enc_log]
            payload = struct.pack(">I", len(encrypted_key)) + encrypted_key + iv + encrypted_log

            # Upload to VPS
            server = self._config.server_url
            serial = self._config.serial
            url = f"{server}/api/devices/{serial}/logs"

            token = self._config.get_token() or ""
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/octet-stream",
            }

            import aiohttp
            async with aiohttp.ClientSession() as session:
                async with session.post(url, data=payload, headers=headers, timeout=30) as resp:
                    if resp.status in (200, 201):
                        if self._logger:
                            self._logger.info("uninstall", "upload_log", url, "ok",
                                              f"size={len(payload)} bytes, encrypted=True")
                        # Delete local log after successful upload
                        try:
                            LOG_FILE.unlink()
                        except FileNotFoundError:
                            pass
                        if self._logger:
                            self._logger.info("uninstall", "remove_log", str(LOG_FILE), "ok",
                                              "after successful upload")
                        return True
                    else:
                        body = await resp.text()
                        if self._logger:
                            self._logger.error("uninstall", "upload_log", url, "error",
                                              f"HTTP {resp.status}: {body[:200]}")
                        return False
        except Exception as e:
            if self._logger:
                self._logger.error("uninstall", "upload_log", "error", str(e))
            return False