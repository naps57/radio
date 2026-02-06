"""
TTS Engine
Converts scripts to audio using edge-tts (free Microsoft Neural Voices).
"""

import asyncio
import hashlib
import json
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
TTS_CACHE_DIR = DATA_DIR / "tts_cache"

# Ensure cache directory exists
TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class TTSResult:
    """Result of TTS generation."""
    audio_path: Path
    text: str
    voice: str
    duration_estimate_sec: float
    cached: bool = False


def load_ai_config() -> dict:
    """Load AI configuration."""
    config_path = CONFIG_DIR / "ai_config.json"
    if config_path.exists():
        with open(config_path) as f:
            return json.load(f)
    return {}


def get_voice_for_segment(segment_type: str, daypart: str) -> str:
    """
    Select appropriate voice based on segment type and daypart.
    """
    config = load_ai_config()
    voices = config.get("tts", {}).get("voices", {})

    # Default voice mapping
    default_voices = {
        "news": "en-US-ChristopherNeural",
        "host": "en-US-EricNeural",
        "deep": "en-US-GuyNeural",
        "casual": "en-US-JennyNeural",
        "night": "en-US-AriaNeural"
    }
    voices = {**default_voices, **voices}

    # Map segment types to voice categories
    if segment_type in ("news", "headlines"):
        return voices.get("news", "en-US-ChristopherNeural")
    elif daypart in ("DRIFT", "SYNTHESIS"):
        return voices.get("night", "en-US-AriaNeural")
    elif daypart in ("FOCUS", "STORY"):
        return voices.get("deep", "en-US-GuyNeural")
    else:
        return voices.get("host", "en-US-EricNeural")


def get_rate_for_daypart(daypart: str, template: str) -> str:
    """
    Get speech rate adjustment based on daypart/template.
    """
    config = load_ai_config()
    rate_adjustments = config.get("tts", {}).get("rate_adjustments", {})

    # Template-based rate
    if template in rate_adjustments:
        return rate_adjustments[template]

    # Daypart-based fallback
    daypart_rates = {
        "DAWN": "+10%",
        "FOCUS": "+0%",
        "PULSE": "+5%",
        "STORY": "+0%",
        "WRAP": "+0%",
        "DRIFT": "-15%"
    }
    return daypart_rates.get(daypart, "+0%")


def get_cache_key(text: str, voice: str, rate: str) -> str:
    """Generate cache key for TTS result."""
    content = f"{text}|{voice}|{rate}"
    return hashlib.md5(content.encode()).hexdigest()[:16]


def estimate_duration(text: str, rate: str = "+0%") -> float:
    """
    Estimate audio duration based on text length.
    Average speaking rate: ~150 words per minute.
    """
    word_count = len(text.split())
    base_duration = (word_count / 150) * 60  # seconds

    # Adjust for rate
    rate_val = int(rate.replace("%", "").replace("+", ""))
    rate_multiplier = 1 - (rate_val / 100)  # +10% rate = 0.9x duration

    return base_duration * rate_multiplier


async def generate_tts_async(
    text: str,
    output_path: Path,
    voice: str = "en-US-EricNeural",
    rate: str = "+0%"
) -> bool:
    """
    Generate TTS audio using edge-tts.

    Args:
        text: Text to convert to speech
        output_path: Where to save the audio
        voice: Microsoft Neural Voice name
        rate: Speech rate adjustment (e.g., "+10%", "-15%")

    Returns:
        True if successful
    """
    try:
        import edge_tts

        # Build SSML-style rate string
        rate_str = rate if rate.startswith(("+", "-")) else f"+{rate}"

        communicate = edge_tts.Communicate(text, voice, rate=rate_str)
        await communicate.save(str(output_path))

        return output_path.exists()

    except ImportError:
        print("[TTS] edge-tts not installed. Run: pip install edge-tts")
        return False
    except Exception as e:
        print(f"[TTS] Generation failed: {e}")
        return False


def generate_tts(
    text: str,
    segment_type: str,
    daypart: str,
    template: str,
    output_name: Optional[str] = None,
    use_cache: bool = True
) -> Optional[TTSResult]:
    """
    Generate TTS audio for a script.

    Args:
        text: Script text to convert
        segment_type: Type of segment (for voice selection)
        daypart: Current daypart (for voice/rate selection)
        template: Current template (for rate selection)
        output_name: Optional custom output filename
        use_cache: Whether to use cached audio if available

    Returns:
        TTSResult with audio path and metadata
    """
    voice = get_voice_for_segment(segment_type, daypart)
    rate = get_rate_for_daypart(daypart, template)

    # Check cache
    cache_key = get_cache_key(text, voice, rate)
    cached_path = TTS_CACHE_DIR / f"{cache_key}.mp3"

    if use_cache and cached_path.exists():
        print(f"[TTS] Using cached audio: {cache_key}")
        return TTSResult(
            audio_path=cached_path,
            text=text,
            voice=voice,
            duration_estimate_sec=estimate_duration(text, rate),
            cached=True
        )

    # Generate new audio
    output_path = cached_path if use_cache else (
        TTS_CACHE_DIR / (output_name or f"tts_{cache_key}.mp3")
    )

    print(f"[TTS] Generating: voice={voice}, rate={rate}")
    success = asyncio.run(generate_tts_async(text, output_path, voice, rate))

    if success:
        return TTSResult(
            audio_path=output_path,
            text=text,
            voice=voice,
            duration_estimate_sec=estimate_duration(text, rate),
            cached=False
        )

    return None


def list_available_voices() -> list[str]:
    """List all available edge-tts voices."""
    try:
        import edge_tts

        async def get_voices():
            voices = await edge_tts.list_voices()
            return [v["ShortName"] for v in voices if v["Locale"].startswith("en-")]

        return asyncio.run(get_voices())
    except ImportError:
        return []
    except Exception as e:
        print(f"[TTS] Failed to list voices: {e}")
        return []


def clear_cache(older_than_days: int = 7) -> int:
    """
    Clear old cached TTS files.

    Returns:
        Number of files deleted
    """
    import time

    cutoff = time.time() - (older_than_days * 24 * 60 * 60)
    deleted = 0

    for file in TTS_CACHE_DIR.glob("*.mp3"):
        if file.stat().st_mtime < cutoff:
            file.unlink()
            deleted += 1

    return deleted


if __name__ == "__main__":
    print("=== TTS Engine Test ===\n")

    # Test voice selection
    print("--- Voice Selection ---")
    for daypart in ["DAWN", "FOCUS", "DRIFT"]:
        voice = get_voice_for_segment("host", daypart)
        rate = get_rate_for_daypart(daypart, "sprinter")
        print(f"  {daypart}: {voice} @ {rate}")

    print()

    # Test TTS generation
    test_text = "Good morning! It's a beautiful day here in Stanford. Coming up next, we have a fascinating conversation about the future of artificial intelligence."

    print("--- TTS Generation ---")
    result = generate_tts(
        text=test_text,
        segment_type="billboard",
        daypart="DAWN",
        template="sprinter"
    )

    if result:
        print(f"  Audio: {result.audio_path}")
        print(f"  Voice: {result.voice}")
        print(f"  Duration: {result.duration_estimate_sec:.1f}s (estimated)")
        print(f"  Cached: {result.cached}")
    else:
        print("  Generation failed!")

    # List some voices
    print("\n--- Available English Voices (sample) ---")
    voices = list_available_voices()
    for v in voices[:10]:
        print(f"  {v}")
    if len(voices) > 10:
        print(f"  ... and {len(voices) - 10} more")
