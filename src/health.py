"""
Health Check Module
Provides health status for the application and its dependencies.
"""

import socket
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional
from dataclasses import dataclass, asdict

from config import get_config


@dataclass
class HealthStatus:
    """Health check result."""
    status: str  # "healthy", "degraded", "unhealthy"
    database: str  # "connected", "error"
    disk_space: str  # "ok", "low", "critical"
    gemini_api: str  # "configured", "missing"
    stream_server: str  # "running", "stopped"
    last_broadcast: Optional[str]  # "2 minutes ago" or None
    uptime_seconds: int
    errors: list[str]


# Track when the app started
_start_time = datetime.now()


def check_database() -> tuple[str, Optional[str]]:
    """Check database connectivity."""
    config = get_config()
    db_path = config.db_path

    try:
        if not db_path.exists():
            return "error", "Database file not found"

        # Try to connect
        import sqlite3
        conn = sqlite3.connect(str(db_path), timeout=5)
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        conn.close()
        return "connected", None
    except Exception as e:
        return "error", str(e)


def check_disk_space() -> tuple[str, Optional[str]]:
    """Check available disk space."""
    config = get_config()

    try:
        import shutil
        total, used, free = shutil.disk_usage(config.data_dir)
        free_gb = free / (1024 ** 3)
        free_percent = (free / total) * 100

        if free_percent < 5 or free_gb < 1:
            return "critical", f"Only {free_gb:.1f}GB free ({free_percent:.1f}%)"
        elif free_percent < 15 or free_gb < 5:
            return "low", f"{free_gb:.1f}GB free ({free_percent:.1f}%)"
        else:
            return "ok", None
    except Exception as e:
        return "error", str(e)


def check_gemini_api() -> tuple[str, Optional[str]]:
    """Check if Gemini API is configured."""
    config = get_config()

    if config.has_gemini:
        return "configured", None
    else:
        return "missing", "GEMINI_API_KEY not set"


def check_stream_server(port: int = 8080) -> tuple[str, Optional[str]]:
    """Check if stream server is running."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2)
        result = sock.connect_ex(('localhost', port))
        sock.close()

        if result == 0:
            return "running", None
        else:
            return "stopped", f"Port {port} not responding"
    except Exception as e:
        return "error", str(e)


def check_last_broadcast() -> Optional[str]:
    """Check when the last broadcast was generated."""
    config = get_config()
    manifest_path = config.output_dir / "broadcast_manifest.json"

    if not manifest_path.exists():
        return None

    try:
        import json
        with open(manifest_path) as f:
            manifest = json.load(f)

        generated_at = datetime.fromisoformat(manifest.get("generated_at", ""))
        age = datetime.now() - generated_at

        if age < timedelta(minutes=1):
            return "just now"
        elif age < timedelta(hours=1):
            minutes = int(age.total_seconds() / 60)
            return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
        elif age < timedelta(days=1):
            hours = int(age.total_seconds() / 3600)
            return f"{hours} hour{'s' if hours != 1 else ''} ago"
        else:
            days = age.days
            return f"{days} day{'s' if days != 1 else ''} ago"
    except Exception:
        return "unknown"


def get_health_status() -> HealthStatus:
    """
    Perform all health checks and return status.

    Returns:
        HealthStatus with overall status and individual check results
    """
    config = get_config()
    errors = []

    # Run all checks
    db_status, db_error = check_database()
    if db_error:
        errors.append(f"Database: {db_error}")

    disk_status, disk_error = check_disk_space()
    if disk_error and disk_status in ("critical", "error"):
        errors.append(f"Disk: {disk_error}")

    gemini_status, gemini_error = check_gemini_api()
    if gemini_error:
        errors.append(f"Gemini API: {gemini_error}")

    stream_status, stream_error = check_stream_server(config.stream_port)
    # Stream being stopped is not an error, just informational

    last_broadcast = check_last_broadcast()

    # Calculate uptime
    uptime = datetime.now() - _start_time
    uptime_seconds = int(uptime.total_seconds())

    # Determine overall status
    if db_status == "error" or disk_status == "critical":
        overall_status = "unhealthy"
    elif disk_status == "low" or gemini_status == "missing":
        overall_status = "degraded"
    else:
        overall_status = "healthy"

    return HealthStatus(
        status=overall_status,
        database=db_status,
        disk_space=disk_status,
        gemini_api=gemini_status,
        stream_server=stream_status,
        last_broadcast=last_broadcast,
        uptime_seconds=uptime_seconds,
        errors=errors
    )


def health_to_dict(health: HealthStatus) -> dict:
    """Convert HealthStatus to dictionary for JSON response."""
    return asdict(health)
