"""
Scheduler Module
Clock-based logic for daypart detection and template selection.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from dataclasses import dataclass

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"


@dataclass
class Daypart:
    """Represents a daypart configuration."""
    id: str
    name: str
    start: str  # HH:MM
    end: str    # HH:MM
    template: str
    vibe: str
    persona_prompt: str


@dataclass
class Template:
    """Represents a broadcast template."""
    name: str
    description: str
    segments: list[dict]


@dataclass
class ScheduleContext:
    """Full context for the current broadcast schedule."""
    daypart: Daypart
    template: Template
    current_time: datetime
    hour_start: datetime
    hour_end: datetime
    minutes_into_hour: int


def load_config() -> dict:
    """Load the dayparts configuration."""
    config_path = CONFIG_DIR / "dayparts.json"
    with open(config_path) as f:
        return json.load(f)


def get_all_dayparts() -> list[Daypart]:
    """Get all daypart configurations."""
    config = load_config()
    return [Daypart(**dp) for dp in config["dayparts"]]


def get_all_templates() -> dict[str, Template]:
    """Get all template configurations."""
    config = load_config()
    return {
        name: Template(
            name=t["name"],
            description=t["description"],
            segments=t["segments"]
        )
        for name, t in config["templates"].items()
    }


def time_to_minutes(time_str: str) -> int:
    """Convert HH:MM to minutes since midnight."""
    h, m = map(int, time_str.split(":"))
    return h * 60 + m


def is_time_in_range(current: str, start: str, end: str) -> bool:
    """
    Check if current time is within range.
    Handles overnight ranges (e.g., 22:00 - 06:00).
    """
    current_mins = time_to_minutes(current)
    start_mins = time_to_minutes(start)
    end_mins = time_to_minutes(end)

    if start_mins > end_mins:
        # Overnight range
        return current_mins >= start_mins or current_mins < end_mins
    else:
        return start_mins <= current_mins < end_mins


def get_current_daypart(override: Optional[str] = None) -> Daypart:
    """
    Get the current daypart based on system time.

    Args:
        override: Force a specific daypart by name (for testing)

    Returns:
        The active Daypart configuration
    """
    dayparts = get_all_dayparts()

    # Handle override
    if override:
        for dp in dayparts:
            if dp.name == override:
                return dp
        raise ValueError(f"Unknown daypart: {override}")

    # Find based on current time
    now = datetime.now()
    current_time = now.strftime("%H:%M")

    for dp in dayparts:
        if is_time_in_range(current_time, dp.start, dp.end):
            return dp

    # Default to first daypart (DAWN)
    return dayparts[0]


def get_current_template(override: Optional[str] = None) -> Template:
    """
    Get the current template based on system time.

    Args:
        override: Force a specific daypart by name (for testing)

    Returns:
        The active Template configuration
    """
    daypart = get_current_daypart(override)
    templates = get_all_templates()
    return templates[daypart.template]


def get_schedule_context(daypart_override: Optional[str] = None) -> ScheduleContext:
    """
    Get full scheduling context for the current moment.

    Returns:
        ScheduleContext with all relevant scheduling information
    """
    now = datetime.now()
    daypart = get_current_daypart(daypart_override)
    templates = get_all_templates()
    template = templates[daypart.template]

    # Calculate hour boundaries
    hour_start = now.replace(minute=0, second=0, microsecond=0)
    hour_end = hour_start + timedelta(hours=1)

    return ScheduleContext(
        daypart=daypart,
        template=template,
        current_time=now,
        hour_start=hour_start,
        hour_end=hour_end,
        minutes_into_hour=now.minute
    )


def get_segment_for_time(template: Template, minutes_into_hour: int) -> Optional[dict]:
    """
    Get which segment should be playing at a given minute within the hour.

    Args:
        template: The active template
        minutes_into_hour: Current minute (0-59)

    Returns:
        Segment dict or None if no match
    """
    for segment in template.segments:
        if segment["start"] <= minutes_into_hour < segment["end"]:
            return segment
    return None


def get_remaining_segments(template: Template, minutes_into_hour: int) -> list[dict]:
    """
    Get segments that haven't started yet this hour.

    Args:
        template: The active template
        minutes_into_hour: Current minute (0-59)

    Returns:
        List of upcoming segments
    """
    return [s for s in template.segments if s["start"] >= minutes_into_hour]


def calculate_segment_durations(template: Template) -> dict[str, int]:
    """
    Calculate the duration in minutes for each segment type.

    Returns:
        Dict mapping segment type to total minutes allocated
    """
    durations = {}
    for segment in template.segments:
        seg_type = segment["type"]
        seg_duration = segment["end"] - segment["start"]
        durations[seg_type] = durations.get(seg_type, 0) + seg_duration
    return durations


def get_next_daypart() -> tuple[Daypart, datetime]:
    """
    Get the next daypart and when it starts.

    Returns:
        Tuple of (next Daypart, start datetime)
    """
    now = datetime.now()
    current_time = now.strftime("%H:%M")
    dayparts = get_all_dayparts()

    # Find current daypart index
    current_idx = 0
    for i, dp in enumerate(dayparts):
        if is_time_in_range(current_time, dp.start, dp.end):
            current_idx = i
            break

    # Next daypart (wrap around)
    next_idx = (current_idx + 1) % len(dayparts)
    next_dp = dayparts[next_idx]

    # Calculate when it starts
    next_start_mins = time_to_minutes(next_dp.start)
    next_start = now.replace(
        hour=next_start_mins // 60,
        minute=next_start_mins % 60,
        second=0,
        microsecond=0
    )

    # If that time already passed today, it's tomorrow
    if next_start <= now:
        next_start += timedelta(days=1)

    return next_dp, next_start


def format_schedule_status() -> str:
    """Format a human-readable schedule status."""
    ctx = get_schedule_context()
    next_dp, next_start = get_next_daypart()

    lines = [
        f"Current Daypart: {ctx.daypart.name} ({ctx.daypart.vibe})",
        f"Template: {ctx.template.name}",
        f"Time: {ctx.current_time.strftime('%H:%M:%S')}",
        f"Minutes into hour: {ctx.minutes_into_hour}",
        f"Next daypart: {next_dp.name} at {next_start.strftime('%H:%M')}",
    ]

    current_segment = get_segment_for_time(ctx.template, ctx.minutes_into_hour)
    if current_segment:
        lines.append(f"Current segment: {current_segment['name']} ({current_segment['type']})")

    return "\n".join(lines)


if __name__ == "__main__":
    print("=== Scheduler Status ===\n")
    print(format_schedule_status())

    print("\n=== All Dayparts ===")
    for dp in get_all_dayparts():
        print(f"  {dp.name}: {dp.start} - {dp.end} ({dp.template})")

    print("\n=== Current Template Segments ===")
    ctx = get_schedule_context()
    for seg in ctx.template.segments:
        marker = "→" if seg["start"] <= ctx.minutes_into_hour < seg["end"] else " "
        print(f"  {marker} {seg['start']:02d}:00-{seg['end']:02d}:00  {seg['name']} ({seg['type']})")
