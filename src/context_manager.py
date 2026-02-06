"""
Context Manager
Gathers environmental context for AI script generation.
"""

import json
import urllib.request
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"


@dataclass
class BroadcastContext:
    """All context needed for AI script generation."""
    # Time
    time_of_day: str  # "morning", "afternoon", "evening", "night"
    greeting: str  # "Good morning", "Good afternoon", etc.
    hour: int
    day_of_week: str

    # Weather
    temperature_f: Optional[int]
    weather_condition: str  # "sunny", "cloudy", "rainy", etc.
    weather_summary: str  # "72°F and sunny"

    # Content
    daypart: str
    template: str
    next_segment_title: Optional[str]
    next_segment_type: Optional[str]
    previous_segment_title: Optional[str]

    # Location
    location_name: str


def load_ai_config() -> dict:
    """Load AI configuration."""
    config_path = CONFIG_DIR / "ai_config.json"
    if config_path.exists():
        with open(config_path) as f:
            return json.load(f)
    return {}


def get_time_context() -> tuple[str, str, int, str]:
    """
    Get time-based context.

    Returns:
        (time_of_day, greeting, hour, day_of_week)
    """
    now = datetime.now()
    hour = now.hour
    day = now.strftime("%A")

    if 5 <= hour < 12:
        return "morning", "Good morning", hour, day
    elif 12 <= hour < 17:
        return "afternoon", "Good afternoon", hour, day
    elif 17 <= hour < 21:
        return "evening", "Good evening", hour, day
    else:
        # Late night / early morning
        if hour < 5:
            return "night", "Still burning the midnight oil", hour, day
        return "night", "Good evening", hour, day


def fetch_weather(lat: float, lon: float) -> tuple[Optional[int], str, str]:
    """
    Fetch current weather from Open-Meteo API (free, no key required).

    Returns:
        (temperature_f, condition, summary)
    """
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,weather_code"
            f"&temperature_unit=fahrenheit"
        )

        with urllib.request.urlopen(url, timeout=5) as response:
            data = json.loads(response.read().decode())

        current = data.get("current", {})
        temp_f = int(current.get("temperature_2m", 0))
        weather_code = current.get("weather_code", 0)

        # Map weather codes to conditions
        # https://open-meteo.com/en/docs#weathervariables
        condition = _weather_code_to_condition(weather_code)
        summary = f"{temp_f}°F and {condition}"

        return temp_f, condition, summary

    except Exception as e:
        print(f"[WEATHER] Failed to fetch: {e}")
        return None, "unknown", "weather unavailable"


def _weather_code_to_condition(code: int) -> str:
    """Map Open-Meteo weather code to simple condition string."""
    if code == 0:
        return "clear"
    elif code in (1, 2, 3):
        return "partly cloudy"
    elif code in (45, 48):
        return "foggy"
    elif code in (51, 53, 55, 56, 57):
        return "drizzling"
    elif code in (61, 63, 65, 66, 67):
        return "rainy"
    elif code in (71, 73, 75, 77):
        return "snowing"
    elif code in (80, 81, 82):
        return "showery"
    elif code in (85, 86):
        return "snow showers"
    elif code in (95, 96, 99):
        return "stormy"
    else:
        return "cloudy"


def get_broadcast_context(
    daypart: str,
    template: str,
    next_segment: Optional[dict] = None,
    previous_segment: Optional[dict] = None
) -> BroadcastContext:
    """
    Build complete broadcast context for AI generation.

    Args:
        daypart: Current daypart name (DAWN, FOCUS, etc.)
        template: Current template name (sprinter, monolith, synthesis)
        next_segment: Info about upcoming segment
        previous_segment: Info about previous segment
    """
    config = load_ai_config()
    location = config.get("location", {"lat": 37.4241, "lon": -122.1661, "name": "Stanford"})

    # Time context
    time_of_day, greeting, hour, day = get_time_context()

    # Weather context
    temp_f, condition, weather_summary = fetch_weather(
        location["lat"],
        location["lon"]
    )

    # Content context
    next_title = next_segment.get("title") if next_segment else None
    next_type = next_segment.get("type") if next_segment else None
    prev_title = previous_segment.get("title") if previous_segment else None

    return BroadcastContext(
        time_of_day=time_of_day,
        greeting=greeting,
        hour=hour,
        day_of_week=day,
        temperature_f=temp_f,
        weather_condition=condition,
        weather_summary=weather_summary,
        daypart=daypart,
        template=template,
        next_segment_title=next_title,
        next_segment_type=next_type,
        previous_segment_title=prev_title,
        location_name=location["name"]
    )


def format_context_for_prompt(ctx: BroadcastContext) -> str:
    """Format context as a string for inclusion in LLM prompt."""
    lines = [
        f"Time: {ctx.greeting}, it's {ctx.day_of_week}",
        f"Weather: {ctx.weather_summary}",
        f"Location: {ctx.location_name}",
        f"Show vibe: {ctx.daypart} ({ctx.template} format)",
    ]

    if ctx.next_segment_title:
        lines.append(f"Coming up next: \"{ctx.next_segment_title}\"")

    if ctx.previous_segment_title:
        lines.append(f"Just finished: \"{ctx.previous_segment_title}\"")

    return "\n".join(lines)


if __name__ == "__main__":
    # Test context gathering
    print("=== Context Manager Test ===\n")

    ctx = get_broadcast_context(
        daypart="DAWN",
        template="sprinter",
        next_segment={"title": "State of AI in 2026", "type": "show_segment"}
    )

    print(f"Time: {ctx.time_of_day} ({ctx.greeting})")
    print(f"Weather: {ctx.weather_summary}")
    print(f"Daypart: {ctx.daypart}")
    print(f"Next segment: {ctx.next_segment_title}")
    print()
    print("--- Formatted for prompt ---")
    print(format_context_for_prompt(ctx))
