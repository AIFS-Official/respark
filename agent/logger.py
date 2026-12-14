"""ReSpark Agent Logger — JSON Lines operation log (D30).

Every operation (Modbus, iptables, SSH, systemd, file, network) is
recorded as a single JSON line in /var/log/respark-agent.log.

Log format:
    {"ts": "...", "level": "...", "category": "...", "action": "...",
     "target": "...", "result": "...", "detail": "..."}

The file is opened in append-only mode and is never truncated.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

LOG_PATH = Path("/var/log/respark-agent.log")

# Log levels
DEBUG = "DEBUG"
INFO = "INFO"
WARNING = "WARNING"
ERROR = "ERROR"
CRITICAL = "CRITICAL"

# Operation categories
CAT_MODBUS = "modbus"
CAT_IPTABLES = "iptables"
CAT_NETWORK = "network"
CAT_SYSTEMD = "systemd"
CAT_FILE = "file"
CAT_AUTH = "auth"
CAT_WS = "websocket"
CAT_COMMAND = "command"
CAT_HEARTBEAT = "heartbeat"
CAT_CONFIG = "config"
CAT_INSTALL = "install"
CAT_UNINSTALL = "uninstall"


class AgentLogger:
    """JSON Lines logger with append-only semantics."""

    def __init__(
        self,
        log_path: Path = LOG_PATH,
        level: str = INFO,
        stdout: bool = False,
    ) -> None:
        self.log_path = log_path
        self.level = level
        self.stdout = stdout
        self._level_rank = {
            DEBUG: 10,
            INFO: 20,
            WARNING: 30,
            ERROR: 40,
            CRITICAL: 50,
        }

    def _should_log(self, level: str) -> bool:
        return self._level_rank.get(level, 20) >= self._level_rank.get(self.level, 20)

    def _write_line(self, record: dict[str, Any]) -> None:
        """Write a single JSON line to the log file (append-only)."""
        if not self._should_log(record.get("level", INFO)):
            return
        try:
            line = json.dumps(record, separators=(",", ":"), ensure_ascii=False)
            # Open in append mode; file is never truncated
            with open(str(self.log_path), "a") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
            if self.stdout:
                print(line, file=sys.stderr, flush=True)
        except OSError as e:
            # Last resort: log to stderr if log file is unavailable
            print(
                json.dumps({
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "level": ERROR,
                    "category": "logger",
                    "action": "write_failed",
                    "target": str(self.log_path),
                    "result": "error",
                    "detail": str(e),
                }, separators=(",", ":")),
                file=sys.stderr,
                flush=True,
            )

    def log(
        self,
        level: str,
        category: str,
        action: str,
        target: str = "",
        result: str = "",
        detail: str = "",
        **extra: Any,
    ) -> None:
        """Emit a single structured log record."""
        record: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": level,
            "category": category,
            "action": action,
            "target": target,
            "result": result,
            "detail": detail,
        }
        if extra:
            record.update(extra)
        self._write_line(record)

    # --- Convenience methods ---------------------------------------------

    def debug(self, category: str, action: str, target: str = "", result: str = "", detail: str = "", **extra: Any) -> None:
        self.log(DEBUG, category, action, target, result, detail, **extra)

    def info(self, category: str, action: str, target: str = "", result: str = "", detail: str = "", **extra: Any) -> None:
        self.log(INFO, category, action, target, result, detail, **extra)

    def warning(self, category: str, action: str, target: str = "", result: str = "", detail: str = "", **extra: Any) -> None:
        self.log(WARNING, category, action, target, result, detail, **extra)

    def error(self, category: str, action: str, target: str = "", result: str = "", detail: str = "", **extra: Any) -> None:
        self.log(ERROR, category, action, target, result, detail, **extra)

    def critical(self, category: str, action: str, target: str = "", result: str = "", detail: str = "", **extra: Any) -> None:
        self.log(CRITICAL, category, action, target, result, detail, **extra)

    # --- Category helpers -------------------------------------------------

    def modbus(self, action: str, target: str, result: str, detail: str = "", level: str = INFO) -> None:
        self.log(level, CAT_MODBUS, action, target, result, detail)

    def iptables(self, action: str, target: str, result: str, detail: str = "", level: str = INFO) -> None:
        self.log(level, CAT_IPTABLES, action, target, result, detail)

    def network(self, action: str, target: str, result: str, detail: str = "", level: str = INFO) -> None:
        self.log(level, CAT_NETWORK, action, target, result, detail)

    def command(self, action: str, target: str, result: str, detail: str = "", level: str = INFO) -> None:
        self.log(level, CAT_COMMAND, action, target, result, detail)

    def ws(self, action: str, target: str, result: str, detail: str = "", level: str = INFO) -> None:
        self.log(level, CAT_WS, action, target, result, detail)
