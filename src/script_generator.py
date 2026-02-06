"""
Script Generator
Uses Gemini Flash to generate radio host scripts.
"""

import os
import json
import re
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

from context_manager import BroadcastContext, format_context_for_prompt

PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"

# Daypart-specific system prompts
DAYPART_PROMPTS = {
    "DAWN": """You are an energetic morning radio host. Be concise, punchy, and upbeat.
Use short sentences. Focus on getting listeners ready for their day.
Tone: Urgent, efficient, caffeinated.""",

    "FOCUS": """You are a calm, professional radio host for deep work hours.
Speak with quiet authority. Minimal words, maximum clarity.
Tone: Academic, minimalist, steady.""",

    "PULSE": """You are a friendly midday radio host. Keep things light and engaging.
Perfect for a mental break. Be curious and conversational.
Tone: Casual, warm, discovery-focused.""",

    "STORY": """You are a thoughtful storyteller host for the afternoon.
Draw connections between ideas. Build narrative tension.
Tone: Sophisticated, engaging, intellectual.""",

    "WRAP": """You are a sharp, analytical evening host wrapping up the day.
Offer synthesis and perspective. Be witty but substantive.
Tone: Opinionated, reflective, incisive.""",

    "DRIFT": """You are a late-night radio host. Speak in a lower register.
Use pauses. Be contemplative and calming. Guide listeners toward rest.
Tone: Ambient, slow, meditative."""
}

# Segment type prompts
SEGMENT_PROMPTS = {
    "billboard": """Write a brief show opener/billboard.
Greet the listener, mention the weather if relevant, and tease what's coming up.
{word_target} words maximum. No emojis. No hashtags.""",

    "bridge": """Write a brief transition between segments.
Wrap up what we just heard and smoothly introduce what's next.
{word_target} words maximum. No emojis. No hashtags.""",

    "outro": """Write a brief show closer/sign-off.
Thank the listener, maybe mention the time or weather, and sign off warmly.
{word_target} words maximum. No emojis. No hashtags.""",

    "recap": """Write a brief recap of the segment we just heard.
Highlight the key insight or most interesting point.
{word_target} words maximum. No emojis. No hashtags."""
}


@dataclass
class GeneratedScript:
    """A generated script with metadata."""
    text: str
    segment_type: str
    word_count: int
    daypart: str
    model: str
    tokens_used: int = 0


def load_ai_config() -> dict:
    """Load AI configuration."""
    config_path = CONFIG_DIR / "ai_config.json"
    if config_path.exists():
        with open(config_path) as f:
            return json.load(f)
    return {}


def sanitize_for_tts(text: str) -> str:
    """
    Clean text for TTS processing.
    Removes emojis, special characters, and problematic patterns.
    """
    # Remove emojis
    emoji_pattern = re.compile(
        "["
        "\U0001F600-\U0001F64F"  # emoticons
        "\U0001F300-\U0001F5FF"  # symbols & pictographs
        "\U0001F680-\U0001F6FF"  # transport & map symbols
        "\U0001F1E0-\U0001F1FF"  # flags
        "\U00002702-\U000027B0"  # dingbats
        "\U000024C2-\U0001F251"
        "]+",
        flags=re.UNICODE
    )
    text = emoji_pattern.sub('', text)

    # Remove hashtags
    text = re.sub(r'#\w+', '', text)

    # Remove URLs
    text = re.sub(r'https?://\S+', '', text)

    # Expand common abbreviations for better TTS
    abbreviations = {
        r'\bAI\b': 'A.I.',
        r'\bLLM\b': 'L.L.M.',
        r'\bAPI\b': 'A.P.I.',
        r'\bGPU\b': 'G.P.U.',
        r'\bCPU\b': 'C.P.U.',
        r'\bML\b': 'M.L.',
        r'\bNLP\b': 'N.L.P.',
    }
    for pattern, replacement in abbreviations.items():
        text = re.sub(pattern, replacement, text)

    # Clean up extra whitespace
    text = re.sub(r'\s+', ' ', text).strip()

    return text


def generate_script_gemini(
    segment_type: str,
    context: BroadcastContext,
    dry_run: bool = False
) -> GeneratedScript:
    """
    Generate a script using Gemini Flash.

    Args:
        segment_type: Type of segment (billboard, bridge, outro, recap)
        context: Broadcast context
        dry_run: If True, return fallback without API call
    """
    config = load_ai_config()
    word_target = config.get("word_targets", {}).get(segment_type, 50)

    # Build the prompt
    daypart_system = DAYPART_PROMPTS.get(context.daypart, DAYPART_PROMPTS["FOCUS"])
    segment_instruction = SEGMENT_PROMPTS.get(segment_type, SEGMENT_PROMPTS["bridge"])
    segment_instruction = segment_instruction.format(word_target=word_target)

    context_str = format_context_for_prompt(context)

    full_prompt = f"""You are a radio host. Write a short script for a {segment_type} segment.

{segment_instruction}

Current info:
{context_str}

Write only the spoken words. Keep it natural and friendly."""

    # Dry run - return fallback
    if dry_run:
        fallback = config.get("fallback_scripts", {}).get(segment_type, "Welcome back.")
        return GeneratedScript(
            text=fallback,
            segment_type=segment_type,
            word_count=len(fallback.split()),
            daypart=context.daypart,
            model="dry-run"
        )

    # Call Gemini API
    try:
        import google.generativeai as genai

        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            # Try loading from env file
            env_file = CONFIG_DIR / "api_keys.env"
            if env_file.exists():
                with open(env_file) as f:
                    for line in f:
                        if line.startswith("GEMINI_API_KEY=") or line.startswith("GOOGLE_API_KEY="):
                            api_key = line.split("=", 1)[1].strip()
                            break

        if not api_key:
            raise ValueError("No Gemini API key found. Set GEMINI_API_KEY env var or add to config/api_keys.env")

        genai.configure(api_key=api_key)

        model = genai.GenerativeModel(config.get("llm", {}).get("model", "gemini-1.5-flash"))

        response = model.generate_content(
            full_prompt,
            generation_config=genai.types.GenerationConfig(
                max_output_tokens=150,
                temperature=0.7,
            )
        )

        # Check if response was blocked
        if not response.candidates or not response.candidates[0].content.parts:
            raise ValueError(f"Response blocked (finish_reason: {response.candidates[0].finish_reason if response.candidates else 'none'})")

        raw_text = response.text.strip()
        clean_text = sanitize_for_tts(raw_text)

        # Get token count if available
        tokens = 0
        if hasattr(response, 'usage_metadata'):
            tokens = getattr(response.usage_metadata, 'total_token_count', 0)

        return GeneratedScript(
            text=clean_text,
            segment_type=segment_type,
            word_count=len(clean_text.split()),
            daypart=context.daypart,
            model=config.get("llm", {}).get("model", "gemini-1.5-flash"),
            tokens_used=tokens
        )

    except ImportError:
        print("[SCRIPT] google-generativeai not installed. Run: pip install google-generativeai")
        fallback = config.get("fallback_scripts", {}).get(segment_type, "Welcome back.")
        return GeneratedScript(
            text=fallback,
            segment_type=segment_type,
            word_count=len(fallback.split()),
            daypart=context.daypart,
            model="fallback"
        )

    except Exception as e:
        print(f"[SCRIPT] Gemini API error: {e}")
        fallback = config.get("fallback_scripts", {}).get(segment_type, "Welcome back.")
        return GeneratedScript(
            text=fallback,
            segment_type=segment_type,
            word_count=len(fallback.split()),
            daypart=context.daypart,
            model="fallback-error"
        )


def generate_script_groq(
    segment_type: str,
    context: BroadcastContext,
    dry_run: bool = False
) -> GeneratedScript:
    """
    Generate a script using Groq (free tier with Llama).
    """
    config = load_ai_config()
    word_target = config.get("word_targets", {}).get(segment_type, 50)

    # Build the prompt
    daypart_system = DAYPART_PROMPTS.get(context.daypart, DAYPART_PROMPTS["FOCUS"])
    segment_instruction = SEGMENT_PROMPTS.get(segment_type, SEGMENT_PROMPTS["bridge"])
    segment_instruction = segment_instruction.format(word_target=word_target)

    context_str = format_context_for_prompt(context)

    user_prompt = f"""{segment_instruction}

Context:
{context_str}

Write the script now. Just the spoken words, nothing else."""

    if dry_run:
        fallback = config.get("fallback_scripts", {}).get(segment_type, "Welcome back.")
        return GeneratedScript(
            text=fallback,
            segment_type=segment_type,
            word_count=len(fallback.split()),
            daypart=context.daypart,
            model="dry-run"
        )

    try:
        from groq import Groq

        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            env_file = CONFIG_DIR / "api_keys.env"
            if env_file.exists():
                with open(env_file) as f:
                    for line in f:
                        if line.startswith("GROQ_API_KEY="):
                            api_key = line.split("=", 1)[1].strip()
                            break

        if not api_key:
            raise ValueError("No Groq API key found")

        client = Groq(api_key=api_key)

        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": daypart_system},
                {"role": "user", "content": user_prompt}
            ],
            max_tokens=150,
            temperature=0.7,
        )

        raw_text = response.choices[0].message.content.strip()
        clean_text = sanitize_for_tts(raw_text)

        tokens = response.usage.total_tokens if response.usage else 0

        return GeneratedScript(
            text=clean_text,
            segment_type=segment_type,
            word_count=len(clean_text.split()),
            daypart=context.daypart,
            model="llama-3.3-70b-versatile",
            tokens_used=tokens
        )

    except ImportError:
        print("[SCRIPT] groq not installed. Run: pip install groq")
        fallback = config.get("fallback_scripts", {}).get(segment_type, "Welcome back.")
        return GeneratedScript(
            text=fallback,
            segment_type=segment_type,
            word_count=len(fallback.split()),
            daypart=context.daypart,
            model="fallback"
        )
    except Exception as e:
        print(f"[SCRIPT] Groq API error: {e}")
        fallback = config.get("fallback_scripts", {}).get(segment_type, "Welcome back.")
        return GeneratedScript(
            text=fallback,
            segment_type=segment_type,
            word_count=len(fallback.split()),
            daypart=context.daypart,
            model="fallback-error"
        )


def generate_script(
    segment_type: str,
    context: BroadcastContext,
    dry_run: bool = False
) -> GeneratedScript:
    """
    Main entry point for script generation.
    Routes to appropriate provider based on config.
    """
    config = load_ai_config()
    provider = config.get("llm", {}).get("provider", "gemini")

    if provider == "gemini":
        return generate_script_gemini(segment_type, context, dry_run)
    elif provider == "groq":
        return generate_script_groq(segment_type, context, dry_run)
    else:
        # Fallback
        fallback = config.get("fallback_scripts", {}).get(segment_type, "Welcome back.")
        return GeneratedScript(
            text=fallback,
            segment_type=segment_type,
            word_count=len(fallback.split()),
            daypart=context.daypart,
            model="fallback"
        )


if __name__ == "__main__":
    from context_manager import get_broadcast_context

    print("=== Script Generator Test ===\n")

    # Get context
    ctx = get_broadcast_context(
        daypart="DAWN",
        template="sprinter",
        next_segment={"title": "State of AI in 2026 with Lex Fridman", "type": "show_segment"}
    )

    # Test dry run first
    print("--- Dry Run (no API call) ---")
    script = generate_script("billboard", ctx, dry_run=True)
    print(f"Text: {script.text}")
    print(f"Model: {script.model}")
    print()

    # Test real generation (requires API key)
    print("--- Real Generation ---")
    script = generate_script("billboard", ctx, dry_run=False)
    print(f"Text: {script.text}")
    print(f"Words: {script.word_count}")
    print(f"Model: {script.model}")
    print(f"Tokens: {script.tokens_used}")
