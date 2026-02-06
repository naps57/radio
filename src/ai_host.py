"""
AI Host Module
Generates complete AI host segments (script + voice).
"""

import json
from pathlib import Path
from dataclasses import dataclass
from typing import Optional
from datetime import datetime

from context_manager import get_broadcast_context, BroadcastContext
from script_generator import generate_script, GeneratedScript
from tts_engine import generate_tts, TTSResult
from audio_engine import get_duration_seconds

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data"
AI_AUDIO_DIR = DATA_DIR / "ai_audio"

# Ensure directory exists
AI_AUDIO_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class AISegment:
    """A complete AI-generated segment."""
    segment_type: str  # billboard, bridge, outro, recap
    audio_path: Path
    script_text: str
    duration_sec: float
    voice: str
    daypart: str
    model: str
    tokens_used: int
    generated_at: str
    cached_tts: bool = False


def generate_ai_segment(
    segment_type: str,
    daypart: str,
    template: str,
    next_segment: Optional[dict] = None,
    previous_segment: Optional[dict] = None,
    dry_run: bool = False
) -> Optional[AISegment]:
    """
    Generate a complete AI host segment.

    Args:
        segment_type: Type of AI segment (billboard, bridge, outro, recap)
        daypart: Current daypart
        template: Current template
        next_segment: Info about upcoming segment (for context)
        previous_segment: Info about previous segment (for context)
        dry_run: If True, don't call LLM API (use fallback scripts)

    Returns:
        AISegment with audio path and metadata, or None on failure
    """
    print(f"[AI] Generating {segment_type} for {daypart}")

    # 1. Build context
    ctx = get_broadcast_context(
        daypart=daypart,
        template=template,
        next_segment=next_segment,
        previous_segment=previous_segment
    )

    # 2. Generate script
    print(f"[AI] Generating script...")
    script = generate_script(segment_type, ctx, dry_run=dry_run)
    print(f"[AI] Script ({script.word_count} words): \"{script.text[:80]}...\"")

    # 3. Generate TTS
    print(f"[AI] Generating audio...")
    tts_result = generate_tts(
        text=script.text,
        segment_type=segment_type,
        daypart=daypart,
        template=template
    )

    if not tts_result:
        print(f"[AI] TTS generation failed")
        return None

    # Get actual duration
    actual_duration = get_duration_seconds(tts_result.audio_path)
    if not actual_duration:
        actual_duration = tts_result.duration_estimate_sec

    # Copy to ai_audio dir with descriptive name
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_name = f"{segment_type}_{daypart}_{timestamp}.mp3"
    output_path = AI_AUDIO_DIR / output_name

    # If not cached, the file is already in the right place (TTS cache)
    # Just create a reference or copy
    if tts_result.cached:
        # Use cached file directly
        output_path = tts_result.audio_path
    else:
        # File is in cache, use it from there
        output_path = tts_result.audio_path

    print(f"[AI] Generated: {output_path.name} ({actual_duration:.1f}s)")

    return AISegment(
        segment_type=segment_type,
        audio_path=output_path,
        script_text=script.text,
        duration_sec=actual_duration,
        voice=tts_result.voice,
        daypart=daypart,
        model=script.model,
        tokens_used=script.tokens_used,
        generated_at=datetime.now().isoformat(),
        cached_tts=tts_result.cached
    )


def ai_segment_to_broadcast_segment(ai_seg: AISegment, slot_name: str) -> dict:
    """
    Convert an AISegment to a broadcast segment dict for stitching.
    """
    return {
        "path": ai_seg.audio_path,
        "name": slot_name,
        "type": f"ai_{ai_seg.segment_type}",
        "title": f"AI {ai_seg.segment_type.title()}",
        "source_feed": "AI Generated",
        "author": f"{ai_seg.voice}",
        "image_url": "",
        "description": ai_seg.script_text,
        "ai_metadata": {
            "model": ai_seg.model,
            "tokens": ai_seg.tokens_used,
            "voice": ai_seg.voice,
            "cached": ai_seg.cached_tts
        }
    }


# Mapping from template segment types to AI segment types
AI_SEGMENT_TYPE_MAP = {
    "ai_host": "bridge",
    "ai_billboard": "billboard",
    "ai_recap": "recap",
    "ai_synthesis": "recap",
    "ai_wrap": "billboard",
    "signoff": "outro",
    "ai_bit": "bit"
}


def get_ai_segment_type(template_segment_type: str) -> str:
    """Map template segment type to AI segment type."""
    return AI_SEGMENT_TYPE_MAP.get(template_segment_type, "bridge")


if __name__ == "__main__":
    print("=== AI Host Test ===\n")

    # Test with dry run (no API)
    print("--- Dry Run Test ---")
    segment = generate_ai_segment(
        segment_type="billboard",
        daypart="DAWN",
        template="sprinter",
        next_segment={"title": "State of AI in 2026", "type": "show_segment"},
        dry_run=True
    )

    if segment:
        print(f"\nResult:")
        print(f"  Audio: {segment.audio_path}")
        print(f"  Duration: {segment.duration_sec:.1f}s")
        print(f"  Script: {segment.script_text}")
        print(f"  Model: {segment.model}")
    else:
        print("Generation failed!")

    # Test real generation
    print("\n--- Real Generation Test ---")
    segment = generate_ai_segment(
        segment_type="billboard",
        daypart="DAWN",
        template="sprinter",
        next_segment={"title": "State of AI in 2026", "type": "show_segment"},
        dry_run=False
    )

    if segment:
        print(f"\nResult:")
        print(f"  Audio: {segment.audio_path}")
        print(f"  Duration: {segment.duration_sec:.1f}s")
        print(f"  Script: {segment.script_text}")
        print(f"  Model: {segment.model}")
        print(f"  Tokens: {segment.tokens_used}")
