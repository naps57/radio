"""
Template Engine
Processes daypart templates and generates segment lists.
"""

import json
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"


@dataclass
class SegmentSlot:
    """A slot in a template that needs to be filled."""
    name: str
    segment_type: str
    target_duration_min: float
    start_min: float
    end_min: float
    required: bool = True
    fallback_type: Optional[str] = None
    duration_pool: Optional[str] = None  # "news_short", "features_short", etc.


@dataclass
class Template:
    """A broadcast template with segment slots."""
    name: str
    description: str
    slots: list[SegmentSlot]
    total_duration_min: float = 60


# Segment type categories for content sourcing
SEGMENT_SOURCES = {
    # News content
    "news": "news_feed",

    # Business content
    "business": "business_feed",

    # Long-form show content (can be split)
    "show_segment": "show_feed",
    "deep_dive": "show_feed",
    "roundtable": "show_feed",

    # Duration-based pools
    "news_short": "news_short_pool",
    "feature_short": "feature_short_pool",
    "feature_long": "feature_long_pool",

    # AI-generated (Phase 3)
    "ai_host": "ai_generate",
    "ai_recap": "ai_generate",
    "ai_billboard": "ai_generate",
    "ai_synthesis": "ai_generate",
    "ai_wrap": "ai_generate",
    "signoff": "ai_generate",
    "ai_bit": "ai_generate",

    # Pre-recorded/static
    "evergreen": "evergreen_library",
    "newsletter": "newsletter_tts",
}

# Which segment types can use queued content
QUEUE_ELIGIBLE = {"show_segment", "deep_dive", "roundtable"}

# Fallback mapping when primary source fails
FALLBACKS = {
    "business": "news",  # If no business, use news
    "newsletter": "evergreen",  # If no newsletter, use evergreen
    "evergreen": "show_segment",  # If no evergreen, use show
}


def load_templates() -> dict[str, Template]:
    """Load template definitions from config."""
    with open(CONFIG_DIR / "dayparts.json") as f:
        config = json.load(f)

    templates = {}
    for template_id, template_def in config.get("templates", {}).items():
        slots = []
        for seg in template_def.get("segments", []):
            slot = SegmentSlot(
                name=seg["name"],
                segment_type=seg["type"],
                target_duration_min=seg["end"] - seg["start"],
                start_min=seg["start"],
                end_min=seg["end"],
                required=seg.get("required", True),
                fallback_type=FALLBACKS.get(seg["type"])
            )
            slots.append(slot)

        templates[template_id] = Template(
            name=template_def["name"],
            description=template_def["description"],
            slots=slots,
            total_duration_min=60  # Standard hour format
        )

    return templates


def get_template(template_id: str) -> Optional[Template]:
    """Get a specific template by ID."""
    templates = load_templates()
    return templates.get(template_id)


def get_processable_slots(template: Template, skip_ai: bool = False) -> list[SegmentSlot]:
    """
    Get slots that can be processed with current capabilities.

    Args:
        template: The template to process
        skip_ai: Skip AI-generated segments

    Returns:
        List of slots that have available content sources
    """
    processable = []

    for slot in template.slots:
        source = SEGMENT_SOURCES.get(slot.segment_type)

        # Skip AI segments if requested
        if skip_ai and source == "ai_generate":
            continue

        # Skip segments without sources
        if source in ("evergreen_library", "newsletter_tts"):
            # These need pre-recorded content we don't have yet
            continue

        processable.append(slot)

    return processable


def calculate_fill_time(slots: list[SegmentSlot], filled_slots: list[dict]) -> float:
    """
    Calculate how much time is filled vs target.

    Returns:
        Remaining minutes to fill (negative if overfilled)
    """
    target_total = sum(s.target_duration_min for s in slots)
    actual_total = sum(f.get("duration_sec", 0) / 60 for f in filled_slots)
    return target_total - actual_total


def print_template_summary(template: Template, skip_ai: bool = True):
    """Print a summary of what will be generated."""
    print(f"\n=== Template: {template.name} ===")
    print(f"{template.description}\n")

    for slot in template.slots:
        source = SEGMENT_SOURCES.get(slot.segment_type, "unknown")
        status = "READY"

        if skip_ai and source == "ai_generate":
            status = "SKIP (Phase 3)"
        elif source in ("evergreen_library", "newsletter_tts"):
            status = "SKIP (no content)"

        duration = f"{slot.target_duration_min:.0f}min"
        print(f"  [{slot.start_min:2.0f}-{slot.end_min:2.0f}] {slot.name:<25} ({slot.segment_type}) - {status}")


if __name__ == "__main__":
    templates = load_templates()

    for tid, template in templates.items():
        print(f"\n{'='*60}")
        print_template_summary(template)

        processable = get_processable_slots(template)
        print(f"\n  Processable slots: {len(processable)}/{len(template.slots)}")
