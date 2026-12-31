"""ReSpark Agent Configuration Manager.

Handles reading/writing /etc/respark/agent.conf, device identity,
JWT token lifecycle, and server URL management.
"""

from __future__ import annotations

import configparser
import os
import time
from pathlib import Path
from typing import Optional

CONFIG_PATH = Path("/etc/respark/agent.conf")
CONFIG_DIR = CONFIG_PATH.parent

# D30: Key cache paths
KEY_DIR = CONFIG_DIR / "keys"
PUBKEY_CACHE = KEY_DIR / "public.pem"
PRIVKEY_CACHE = KEY_DIR / "private.pem"

# Default values for a fresh install
DEFAULTS: dict[str, str] = {
    "serial": "",
    "model": "HP-6M",
    "firmware": "",
    "server_url": "https://respark.cloud",
    "ws_url": "wss://respark.cloud/mqtt",
    "auth_endpoint": "/api/auth/agent-login",
    "log_upload_endpoint": "/api/devices/{serial}/logs",
    "public_key_endpoint": "/api/devices/{serial}/public-key",
    "token": "",
    "token_expiry": "0",
    "agent_version": "2.0.0-99",
    "install_timestamp": str(int(time.time())),
    "log_level": "INFO",
    "heartbeat_interval": "30",
    "modbus_port": "/dev/ttyUSB0",
    "modbus_baud": "9600",
    "modbus_slave": "1",
    "modbus_timeout": "2",
    "reconnect_initial": "5",
    "reconnect_max": "300",
    "reconnect_factor": "2",
    "max_retries": "10",
}


class AgentConfig:
    """Manage agent configuration persisted in INI format."""

    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self.path = path
        self._config = configparser.ConfigParser()
        self._load()

    def _load(self) -> None:
        """Load config from disk; create defaults if missing."""
        if self.path.exists():
            self._config.read(str(self.path))
            if "agent" not in self._config.sections():
                self._config["agent"] = {}
        else:
            self._config["agent"] = dict(DEFAULTS)

    def save(self) -> None:
        """Persist current config to disk (secrets inside: restrict to root)."""
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(str(CONFIG_DIR), 0o700)
        except OSError:
            pass
        old_umask = os.umask(0o077)
        try:
            with open(str(self.path), "w") as f:
                self._config.write(f)
        finally:
            os.umask(old_umask)
        try:
            os.chmod(str(self.path), 0o600)
        except OSError:
            pass

    # --- Typed accessors -------------------------------------------------

    def get(self, key: str, fallback: str = "") -> str:
        return self._config.get("agent", key, fallback=fallback)

    def getint(self, key: str, fallback: int = 0) -> int:
        return self._config.getint("agent", key, fallback=fallback)

    def getfloat(self, key: str, fallback: float = 0.0) -> float:
        return self._config.getfloat("agent", key, fallback=fallback)

    def getbool(self, key: str, fallback: bool = False) -> bool:
        val = self.get(key, str(fallback).lower())
        return val.lower() in ("true", "1", "yes", "on")

    def set(self, key: str, value: str) -> None:
        self._config.set("agent", key, value)

    # --- Device identity -------------------------------------------------

    @property
    def serial(self) -> str:
        return self.get("serial")

    @serial.setter
    def serial(self, val: str) -> None:
        self.set("serial", val)

    @property
    def model(self) -> str:
        return self.get("model", "HP-6M")

    @property
    def firmware(self) -> str:
        return self.get("firmware")

    # --- Server endpoints ------------------------------------------------

    @property
    def server_url(self) -> str:
        return self.get("server_url", "https://respark.cloud")

    @property
    def ws_url(self) -> str:
        return self.get("ws_url", "wss://respark.cloud/mqtt")

    @property
    def auth_endpoint(self) -> str:
        return self.get("auth_endpoint", "/api/auth/agent-login")

    @property
    def log_upload_endpoint(self) -> str:
        return self.get("log_upload_endpoint", "/api/devices/{serial}/logs")

    @property
    def public_key_endpoint(self) -> str:
        return self.get("public_key_endpoint", "/api/devices/{serial}/public-key")

    # --- Token management -------------------------------------------------

    def get_token(self) -> Optional[str]:
        """Return stored JWT token, or None if absent."""
        tok = self.get("token")
        return tok if tok else None

    def get_token_expiry(self) -> float:
        return self.getfloat("token_expiry", 0.0)

    def is_token_valid(self, margin_seconds: float = 60.0) -> bool:
        """Check if the current JWT token is still valid."""
        expiry = self.get_token_expiry()
        if not expiry:
            return False
        return (expiry - margin_seconds) > time.time()

    def set_token(self, token: str, expires_in: int = 3600) -> None:
        """Store a new JWT token and its expiry."""
        self.set("token", token)
        self.set("token_expiry", str(time.time() + expires_in))
        self.save()

    def clear_token(self) -> None:
        """Invalidate the current token."""
        self.set("token", "")
        self.set("token_expiry", "0")
        self.save()

    # --- Operational parameters -----------------------------------------

    @property
    def heartbeat_interval(self) -> int:
        return self.getint("heartbeat_interval", 30)

    @property
    def modbus_port(self) -> str:
        return self.get("modbus_port", "/dev/ttyUSB0")

    @property
    def modbus_baud(self) -> int:
        return self.getint("modbus_baud", 9600)

    @property
    def modbus_slave(self) -> int:
        return self.getint("modbus_slave", 1)

    @property
    def modbus_timeout(self) -> int:
        return self.getint("modbus_timeout", 2)

    @property
    def reconnect_initial(self) -> int:
        return self.getint("reconnect_initial", 5)

    @property
    def reconnect_max(self) -> int:
        return self.getint("reconnect_max", 300)

    @property
    def reconnect_factor(self) -> float:
        return self.getfloat("reconnect_factor", 2.0)

    @property
    def max_retries(self) -> int:
        return self.getint("max_retries", 10)