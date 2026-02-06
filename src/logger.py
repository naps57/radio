"""
Logging Module
Thread-safe logging for the radio engine with in-memory buffer and file persistence.
"""

import threading
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass, asdict
from typing import Optional
from collections import deque

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
LOG_FILE = PROJECT_ROOT / "data" / "system.log"

# Ensure data directory exists
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

# Maximum log entries to keep in memory
MAX_LOG_ENTRIES = 200
# Maximum log file size (1MB)
MAX_LOG_FILE_SIZE = 1024 * 1024


@dataclass
class LogEntry:
    """A single log entry."""
    timestamp: str
    level: str
    message: str
    details: Optional[str] = None


class RadioLogger:
    """Thread-safe logger with in-memory buffer and file persistence."""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._logs = deque(maxlen=MAX_LOG_ENTRIES)
        self._file_lock = threading.Lock()
        self._initialized = True

    def _log(self, level: str, message: str, details: Optional[str] = None):
        """Add a log entry."""
        entry = LogEntry(
            timestamp=datetime.now().strftime("%H:%M:%S"),
            level=level,
            message=message,
            details=details
        )
        self._logs.append(entry)

        # Print to console
        detail_str = f" - {details}" if details else ""
        print(f"{entry.timestamp} [{level}] {message}{detail_str}")

        # Write to file
        self._write_to_file(entry)

    def _write_to_file(self, entry: LogEntry):
        """Append log entry to file."""
        with self._file_lock:
            try:
                # Rotate log if too large
                if LOG_FILE.exists() and LOG_FILE.stat().st_size > MAX_LOG_FILE_SIZE:
                    backup = LOG_FILE.with_suffix(".log.old")
                    if backup.exists():
                        backup.unlink()
                    LOG_FILE.rename(backup)

                detail_str = f" - {entry.details}" if entry.details else ""
                line = f"{datetime.now().strftime('%Y-%m-%d')} {entry.timestamp} [{entry.level}] {entry.message}{detail_str}\n"

                with open(LOG_FILE, "a") as f:
                    f.write(line)
            except Exception:
                pass  # Don't fail on logging errors

    def fetch(self, message: str, details: Optional[str] = None):
        """Log a fetch operation."""
        self._log("FETCH", message, details)

    def download(self, message: str, details: Optional[str] = None):
        """Log a download operation."""
        self._log("DOWNLOAD", message, details)

    def normalize(self, message: str, details: Optional[str] = None):
        """Log a normalization operation."""
        self._log("NORMALIZE", message, details)

    def stitch(self, message: str, details: Optional[str] = None):
        """Log a stitch operation."""
        self._log("STITCH", message, details)

    def daypart(self, message: str, details: Optional[str] = None):
        """Log a daypart change."""
        self._log("DAYPART", message, details)

    def play(self, message: str, details: Optional[str] = None):
        """Log playback events."""
        self._log("PLAY", message, details)

    def skip(self, message: str, details: Optional[str] = None):
        """Log skip events."""
        self._log("SKIP", message, details)

    def error(self, message: str, details: Optional[str] = None):
        """Log an error."""
        self._log("ERROR", message, details)

    def warn(self, message: str, details: Optional[str] = None):
        """Log a warning."""
        self._log("WARN", message, details)

    def info(self, message: str, details: Optional[str] = None):
        """Log general info."""
        self._log("INFO", message, details)

    def get_logs(self, limit: int = 50) -> list[dict]:
        """Get recent log entries as dicts."""
        logs = list(self._logs)[-limit:]
        return [asdict(entry) for entry in logs]

    def clear(self):
        """Clear all logs."""
        self._logs.clear()


# Singleton instance
logger = RadioLogger()
