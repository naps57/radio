"""
State Management Module
Persists system state across restarts.
"""

import json
from pathlib import Path
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, asdict

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
STATE_FILE = CONFIG_DIR / "system_state.json"


@dataclass
class SystemState:
    """Persisted system state."""
    current_broadcast: Optional[str] = None
    generated_at: Optional[str] = None
    daypart_override: Optional[str] = None
    playback_position: float = 0.0
    last_updated: Optional[str] = None


def load_state() -> SystemState:
    """Load state from file or return defaults."""
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE) as f:
                data = json.load(f)
                return SystemState(**data)
        except (json.JSONDecodeError, TypeError):
            pass
    return SystemState()


def save_state(state: SystemState) -> None:
    """Save state to file."""
    state.last_updated = datetime.now().isoformat()
    with open(STATE_FILE, "w") as f:
        json.dump(asdict(state), f, indent=2)


def update_state(**kwargs) -> SystemState:
    """Update specific state fields and save."""
    state = load_state()
    for key, value in kwargs.items():
        if hasattr(state, key):
            setattr(state, key, value)
    save_state(state)
    return state


def set_broadcast(filename: str) -> SystemState:
    """Record a new broadcast generation."""
    return update_state(
        current_broadcast=filename,
        generated_at=datetime.now().isoformat(),
        playback_position=0.0
    )


def set_playback_position(position: float) -> SystemState:
    """Update playback position."""
    return update_state(playback_position=position)


def set_daypart_override(daypart: Optional[str]) -> SystemState:
    """Set or clear daypart override."""
    return update_state(daypart_override=daypart)


def clear_state() -> SystemState:
    """Reset state to defaults."""
    state = SystemState()
    save_state(state)
    return state
