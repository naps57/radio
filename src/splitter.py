"""
Intelligent Audio Splitter
Finds natural break points using silence detection for clean splits.
"""

import subprocess
import re
from pathlib import Path
from typing import Optional
from dataclasses import dataclass

from logger import logger


@dataclass
class SplitPoint:
    """Represents a detected split point."""
    timestamp: float
    duration: float  # Duration of silence
    confidence: str  # 'silence', 'near_target', 'fallback'


@dataclass
class SegmentSpec:
    """Virtual segment specification (non-destructive)."""
    part_number: int
    start_sec: float
    end_sec: float
    duration_sec: float
    split_confidence: str
    needs_fade: bool = False


def detect_silence_points(
    audio_path: Path,
    noise_threshold_db: float = -50,
    min_silence_duration: float = 0.5,
    start_sec: float = 0,
    end_sec: Optional[float] = None
) -> list[SplitPoint]:
    """
    Detect silence points in an audio file using ffmpeg's silencedetect filter.

    Args:
        audio_path: Path to audio file
        noise_threshold_db: Volume threshold for silence (default -50dB)
        min_silence_duration: Minimum silence length in seconds
        start_sec: Start scanning from this point
        end_sec: Stop scanning at this point

    Returns:
        List of SplitPoint objects sorted by timestamp
    """
    # Build ffmpeg command
    input_args = ["-i", str(audio_path)]
    if start_sec > 0:
        input_args = ["-ss", str(start_sec)] + input_args
    if end_sec:
        input_args.extend(["-t", str(end_sec - start_sec)])

    cmd = [
        "ffmpeg",
        *input_args,
        "-af", f"silencedetect=noise={noise_threshold_db}dB:d={min_silence_duration}",
        "-f", "null", "-"
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        output = result.stderr  # ffmpeg outputs to stderr

        # Parse silence detection output
        # Format: [silencedetect @ ...] silence_start: 123.456
        # Format: [silencedetect @ ...] silence_end: 125.789 | silence_duration: 2.333
        silence_starts = re.findall(r'silence_start: ([\d.]+)', output)
        silence_ends = re.findall(r'silence_end: ([\d.]+)', output)
        silence_durations = re.findall(r'silence_duration: ([\d.]+)', output)

        points = []
        for i, (start, end, dur) in enumerate(zip(silence_starts, silence_ends, silence_durations)):
            # Calculate midpoint of silence as the split point
            start_f = float(start) + (start_sec if start_sec > 0 else 0)
            dur_f = float(dur)
            midpoint = start_f + dur_f / 2

            points.append(SplitPoint(
                timestamp=midpoint,
                duration=dur_f,
                confidence='silence'
            ))

        return sorted(points, key=lambda p: p.timestamp)

    except subprocess.TimeoutExpired:
        logger.error("Silence detection timed out")
        return []
    except Exception as e:
        logger.error(f"Silence detection failed: {e}")
        return []


def find_best_split_point(
    audio_path: Path,
    target_sec: float,
    window_sec: float = 60,
    total_duration: Optional[float] = None
) -> SplitPoint:
    """
    Find the best split point near a target timestamp.

    Algorithm:
    1. Search for silence within [target - window, target + window]
    2. Prefer silence closest to target
    3. If no silence found, return target (will apply fade)

    Args:
        audio_path: Path to audio file
        target_sec: Desired split point in seconds
        window_sec: Search window (+/- seconds around target)
        total_duration: Total file duration (for bounds checking)

    Returns:
        Best SplitPoint found
    """
    search_start = max(0, target_sec - window_sec)
    search_end = target_sec + window_sec
    if total_duration:
        search_end = min(search_end, total_duration)

    logger.info(f"Searching for split point: target={target_sec:.1f}s, window=[{search_start:.1f}, {search_end:.1f}]")

    # Detect silence in the search window
    silence_points = detect_silence_points(
        audio_path,
        start_sec=search_start,
        end_sec=search_end
    )

    if not silence_points:
        logger.info(f"No silence found, using target with fade-out")
        return SplitPoint(
            timestamp=target_sec,
            duration=0,
            confidence='fallback'
        )

    # Find silence point closest to target
    best_point = min(silence_points, key=lambda p: abs(p.timestamp - target_sec))

    # Prefer longer silences if multiple are close to target
    close_points = [p for p in silence_points if abs(p.timestamp - target_sec) < 10]
    if close_points:
        best_point = max(close_points, key=lambda p: p.duration)

    distance = abs(best_point.timestamp - target_sec)
    logger.info(f"Found split at {best_point.timestamp:.1f}s (silence={best_point.duration:.2f}s, distance={distance:.1f}s from target)")

    return best_point


def calculate_virtual_segments(
    audio_path: Path,
    target_duration_sec: float,
    total_duration: Optional[float] = None
) -> list[SegmentSpec]:
    """
    Calculate virtual segment specifications without creating physical files.

    Args:
        audio_path: Path to audio file
        target_duration_sec: Target duration for first segment
        total_duration: Total file duration (will probe if not provided)

    Returns:
        List of SegmentSpec objects representing the virtual segments
    """
    # Get total duration if not provided
    if total_duration is None:
        try:
            result = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
                capture_output=True, text=True, timeout=30
            )
            total_duration = float(result.stdout.strip())
        except Exception as e:
            logger.error(f"Could not get duration: {e}")
            return []

    # If file is shorter than target, return single segment
    if total_duration <= target_duration_sec + 60:  # +60s buffer
        return [SegmentSpec(
            part_number=1,
            start_sec=0,
            end_sec=total_duration,
            duration_sec=total_duration,
            split_confidence='single',
            needs_fade=False
        )]

    # Find optimal split point
    split_point = find_best_split_point(
        audio_path,
        target_sec=target_duration_sec,
        window_sec=60,
        total_duration=total_duration
    )

    segments = [
        SegmentSpec(
            part_number=1,
            start_sec=0,
            end_sec=split_point.timestamp,
            duration_sec=split_point.timestamp,
            split_confidence=split_point.confidence,
            needs_fade=(split_point.confidence == 'fallback')
        ),
        SegmentSpec(
            part_number=2,
            start_sec=split_point.timestamp,
            end_sec=total_duration,
            duration_sec=total_duration - split_point.timestamp,
            split_confidence=split_point.confidence,
            needs_fade=False
        )
    ]

    return segments


def extract_segment(
    audio_path: Path,
    output_path: Path,
    start_sec: float,
    end_sec: float,
    apply_fade: bool = False,
    fade_duration: float = 5.0
) -> bool:
    """
    Extract a segment from an audio file using virtual timecodes.

    Args:
        audio_path: Source audio file
        output_path: Destination path
        start_sec: Start timestamp
        end_sec: End timestamp
        apply_fade: Whether to apply fade-out at end
        fade_duration: Fade-out duration in seconds

    Returns:
        True if successful
    """
    duration = end_sec - start_sec

    filter_parts = []
    if apply_fade:
        fade_start = duration - fade_duration
        filter_parts.append(f"afade=t=out:st={fade_start}:d={fade_duration}")

    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start_sec),
        "-i", str(audio_path),
        "-t", str(duration),
    ]

    if filter_parts:
        cmd.extend(["-af", ",".join(filter_parts)])

    cmd.extend(["-c:a", "libmp3lame", "-b:a", "192k", str(output_path)])

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=300)
        return output_path.exists()
    except Exception as e:
        logger.error(f"Segment extraction failed: {e}")
        return False


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python splitter.py <audio_file> [target_minutes]")
        sys.exit(1)

    audio_file = Path(sys.argv[1])
    target_mins = float(sys.argv[2]) if len(sys.argv) > 2 else 22

    print(f"\n=== Analyzing: {audio_file.name} ===")
    print(f"Target split: {target_mins} minutes")

    segments = calculate_virtual_segments(audio_file, target_mins * 60)

    print(f"\n=== Virtual Segments ===")
    for seg in segments:
        fade_note = " (with fade-out)" if seg.needs_fade else ""
        print(f"  Part {seg.part_number}: {seg.start_sec/60:.1f} - {seg.end_sec/60:.1f} min "
              f"({seg.duration_sec/60:.1f} min) [{seg.split_confidence}]{fade_note}")
