"""
Configuration Management
Loads settings from environment variables with validation.
"""

import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Config:
    """Application configuration loaded from environment variables."""

    # API Keys
    gemini_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None

    # Server settings
    dashboard_port: int = 5050
    stream_port: int = 8080
    dashboard_host: str = "0.0.0.0"

    # Authentication (empty = no auth)
    dashboard_username: str = ""
    dashboard_password: str = ""

    # Paths
    project_root: Path = field(default_factory=lambda: Path(__file__).parent.parent)

    # Retry settings
    max_retries: int = 3
    retry_backoff: float = 2.0  # Exponential backoff multiplier

    # Timeouts (seconds)
    feed_timeout: int = 30
    download_timeout: int = 300
    ai_timeout: int = 60

    @property
    def config_dir(self) -> Path:
        return self.project_root / "config"

    @property
    def data_dir(self) -> Path:
        return self.project_root / "data"

    @property
    def output_dir(self) -> Path:
        return self.project_root / "output"

    @property
    def stream_dir(self) -> Path:
        return self.project_root / "stream"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "radio.db"

    @property
    def has_auth(self) -> bool:
        return bool(self.dashboard_username and self.dashboard_password)

    @property
    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def has_groq(self) -> bool:
        return bool(self.groq_api_key)


def load_config() -> Config:
    """
    Load configuration from environment variables.
    Falls back to config/api_keys.env if env vars not set.
    """
    config = Config()

    # Load from environment variables first
    config.gemini_api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    config.groq_api_key = os.environ.get("GROQ_API_KEY")

    config.dashboard_port = int(os.environ.get("DASHBOARD_PORT", 5050))
    config.stream_port = int(os.environ.get("STREAM_PORT", 8080))
    config.dashboard_host = os.environ.get("DASHBOARD_HOST", "0.0.0.0")

    config.dashboard_username = os.environ.get("DASHBOARD_USERNAME", "")
    config.dashboard_password = os.environ.get("DASHBOARD_PASSWORD", "")

    config.max_retries = int(os.environ.get("MAX_RETRIES", 3))
    config.retry_backoff = float(os.environ.get("RETRY_BACKOFF", 2.0))

    config.feed_timeout = int(os.environ.get("FEED_TIMEOUT", 30))
    config.download_timeout = int(os.environ.get("DOWNLOAD_TIMEOUT", 300))
    config.ai_timeout = int(os.environ.get("AI_TIMEOUT", 60))

    # Fall back to config file for API keys if not in environment
    if not config.gemini_api_key or not config.groq_api_key:
        env_file = config.config_dir / "api_keys.env"
        if env_file.exists():
            with open(env_file) as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if "=" in line:
                        key, value = line.split("=", 1)
                        key = key.strip()
                        value = value.strip()

                        if key in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and not config.gemini_api_key:
                            config.gemini_api_key = value
                        elif key == "GROQ_API_KEY" and not config.groq_api_key:
                            config.groq_api_key = value

    return config


# Global config instance
_config: Optional[Config] = None


def get_config() -> Config:
    """Get the global configuration instance."""
    global _config
    if _config is None:
        _config = load_config()
    return _config


def reload_config() -> Config:
    """Reload configuration from environment."""
    global _config
    _config = load_config()
    return _config
