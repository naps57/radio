"""
Audio Engine Module
Handles audio stitching, normalization, and crossfades using ffmpeg directly.
"""

import subprocess
import json
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, asdict
from datetime import datetime

from splitter import calculate_virtual_segments, extract_segment

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data"
TEMP_AUDIO_DIR = DATA_DIR / "temp_audio"
OUTPUT_DIR = PROJECT_ROOT / "output"

# Ensure directories exist
TEMP_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Audio constants
TARGET_LUFS = -14  # Broadcast standard
CROSSFADE_SEC = 1.5  # 1.5 second crossfade
SAMPLE_RATE = 44100
CHANNELS = 2


@dataclass
class SegmentInfo:
    """Information about a broadcast segment."""
    index: int
    name: str
    segment_type: str
    title: str
    source_feed: str
    start_sec: float
    end_sec: float
    duration_sec: float
    normalized: bool = True
    # Enhanced metadata
    author: str = ""
    image_url: str = ""
    description: str = ""


@dataclass
class BroadcastManifest:
    """Manifest describing a generated broadcast."""
    generated_at: str
    template: str
    daypart: str
    total_duration: float
    audio_file: str
    segments: list


def get_duration_seconds(path: Path) -> Optional[float]:
    """Get duration of audio file in seconds using ffprobe."""
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(path)
            ],
            capture_output=True,
            text=True,
            timeout=30
        )
        return float(result.stdout.strip())
    except Exception as e:
        print(f"[ERROR] Failed to get duration for {path}: {e}")
        return None


def normalize_audio(input_path: Path, output_path: Path, target_lufs: float = TARGET_LUFS) -> bool:
    """
    Normalize audio to target LUFS using ffmpeg's loudnorm filter.
    This is the broadcast-standard method.
    """
    print(f"  Normalizing to {target_lufs} LUFS...")

    # Calculate timeout based on file duration (2x duration + 60s buffer, min 120s)
    duration = get_duration_seconds(input_path)
    timeout = max(120, int((duration or 300) * 2) + 60)

    try:
        cmd = [
            "ffmpeg", "-y", "-i", str(input_path),
            "-af", f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
            "-ar", str(SAMPLE_RATE),
            "-ac", str(CHANNELS),
            "-b:a", "192k",
            str(output_path)
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return output_path.exists()
    except subprocess.TimeoutExpired:
        print(f"[ERROR] Normalization timed out after {timeout}s")
        return False
    except Exception as e:
        print(f"[ERROR] Normalization failed: {e}")
        return False


def trim_audio(input_path: Path, output_path: Path, start_sec: float = 0, duration_sec: Optional[float] = None) -> bool:
    """Trim audio to specified range."""
    try:
        cmd = ["ffmpeg", "-y", "-i", str(input_path), "-ss", str(start_sec)]
        if duration_sec:
            cmd.extend(["-t", str(duration_sec)])
        cmd.extend(["-c:a", "libmp3lame", "-b:a", "192k", str(output_path)])

        result = subprocess.run(cmd, capture_output=True, timeout=300)
        return output_path.exists()
    except Exception as e:
        print(f"[ERROR] Trim failed: {e}")
        return False


def concatenate_with_crossfade(
    input_paths: list[Path],
    output_path: Path,
    crossfade_sec: float = CROSSFADE_SEC
) -> bool:
    """
    Concatenate audio files with crossfade transitions using ffmpeg.
    """
    if not input_paths:
        return False

    if len(input_paths) == 1:
        cmd = ["ffmpeg", "-y", "-i", str(input_paths[0]), "-c:a", "libmp3lame", "-b:a", "192k", str(output_path)]
        result = subprocess.run(cmd, capture_output=True, timeout=300)
        return output_path.exists()

    inputs = []
    for path in input_paths:
        inputs.extend(["-i", str(path)])

    if len(input_paths) == 2:
        filter_complex = f"[0:a][1:a]acrossfade=d={crossfade_sec}:c1=tri:c2=tri[out]"
    else:
        filters = []
        for i in range(len(input_paths) - 1):
            if i == 0:
                filters.append(f"[0:a][1:a]acrossfade=d={crossfade_sec}:c1=tri:c2=tri[a{i}]")
            elif i == len(input_paths) - 2:
                filters.append(f"[a{i-1}][{i+1}:a]acrossfade=d={crossfade_sec}:c1=tri:c2=tri[out]")
            else:
                filters.append(f"[a{i-1}][{i+1}:a]acrossfade=d={crossfade_sec}:c1=tri:c2=tri[a{i}]")
        filter_complex = ";".join(filters)

    cmd = ["ffmpeg", "-y"] + inputs + [
        "-filter_complex", filter_complex,
        "-map", "[out]",
        "-b:a", "192k",
        str(output_path)
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode != 0:
            print(f"[ERROR] ffmpeg crossfade failed: {result.stderr[:500]}")
            return False
        return output_path.exists()
    except Exception as e:
        print(f"[ERROR] Crossfade concatenation failed: {e}")
        return False


def simple_concatenate(input_paths: list[Path], output_path: Path) -> bool:
    """Simple concatenation without crossfade (faster, for testing)."""
    if not input_paths:
        return False

    concat_file = TEMP_AUDIO_DIR / "concat_list.txt"
    with open(concat_file, "w") as f:
        for path in input_paths:
            f.write(f"file '{path}'\n")

    cmd = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", str(concat_file),
        "-c:a", "libmp3lame", "-b:a", "192k",
        str(output_path)
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        concat_file.unlink()
        return output_path.exists()
    except Exception as e:
        print(f"[ERROR] Simple concatenation failed: {e}")
        return False


def split_podcast(
    path: Path,
    part1_minutes: float = 22,
    output_prefix: str = "podcast_part"
) -> tuple[Optional[Path], Optional[Path]]:
    """
    Split a podcast into two parts using intelligent silence detection.
    Finds natural break points near the target split time.
    """
    duration = get_duration_seconds(path)
    if not duration:
        return None, None

    target_sec = part1_minutes * 60

    # Use silence detection to find optimal split points
    segments = calculate_virtual_segments(path, target_sec, duration)

    if len(segments) < 2:
        print(f"[SPLIT] File too short to split ({duration/60:.1f} mins)")
        return None, None

    part1_path = TEMP_AUDIO_DIR / f"{output_prefix}_1.mp3"
    part2_path = TEMP_AUDIO_DIR / f"{output_prefix}_2.mp3"

    seg1 = segments[0]
    print(f"[SPLIT] Split point: {seg1.end_sec:.1f}s [{seg1.split_confidence}]")

    # Extract Part 1
    success1 = extract_segment(
        path, part1_path,
        start_sec=seg1.start_sec,
        end_sec=seg1.end_sec,
        apply_fade=seg1.needs_fade
    )

    # Extract Part 2 (everything after split point)
    success2 = extract_segment(
        path, part2_path,
        start_sec=seg1.end_sec,
        end_sec=duration,
        apply_fade=False
    )

    if success1 and success2 and part1_path.exists() and part2_path.exists():
        p1_dur = get_duration_seconds(part1_path)
        p2_dur = get_duration_seconds(part2_path)
        fade_note = " (with fade)" if seg1.needs_fade else ""
        print(f"[SPLIT] Part 1: {p1_dur:.1f}s ({p1_dur/60:.1f} mins){fade_note}")
        print(f"[SPLIT] Part 2: {p2_dur:.1f}s ({p2_dur/60:.1f} mins)")
        return part1_path, part2_path

    return None, None


def split_podcast_multi(
    path: Path,
    segment_minutes: float = 22,
    output_prefix: str = "podcast_part"
) -> list[Path]:
    """
    Split a long podcast into multiple segments, each ~segment_minutes long.
    Uses silence detection for natural break points.

    Returns:
        List of paths to generated segment files.
    """
    duration = get_duration_seconds(path)
    if not duration:
        return []

    target_sec = segment_minutes * 60

    # If file is short enough, no split needed
    if duration <= target_sec + 60:
        return [path]

    segments = []
    current_start = 0.0
    part_num = 1

    while current_start < duration - 60:  # Stop if less than 1 min remaining
        remaining = duration - current_start

        # If remaining is short enough, this is the last segment
        if remaining <= target_sec + 60:
            part_path = TEMP_AUDIO_DIR / f"{output_prefix}_{part_num}.mp3"
            success = extract_segment(path, part_path, current_start, duration)
            if success:
                segments.append(part_path)
                print(f"[SPLIT] Part {part_num}: {remaining/60:.1f} mins (final)")
            break

        # Find split point for this segment
        virtual_segs = calculate_virtual_segments(
            path,
            target_sec,
            remaining
        )

        if not virtual_segs or len(virtual_segs) < 2:
            # Fallback: use fixed split
            split_point = current_start + target_sec
        else:
            split_point = current_start + virtual_segs[0].end_sec

        part_path = TEMP_AUDIO_DIR / f"{output_prefix}_{part_num}.mp3"
        needs_fade = virtual_segs[0].needs_fade if virtual_segs else False

        success = extract_segment(
            path, part_path,
            start_sec=current_start,
            end_sec=split_point,
            apply_fade=needs_fade
        )

        if success:
            seg_dur = split_point - current_start
            segments.append(part_path)
            print(f"[SPLIT] Part {part_num}: {seg_dur/60:.1f} mins")

        current_start = split_point
        part_num += 1

    return segments


def stitch_broadcast(
    segments: list[dict],
    output_name: str = "broadcast_test.mp3",
    normalize: bool = True,
    crossfade: bool = True,
    template: str = "sprinter",
    daypart: str = "UNKNOWN"
) -> Optional[Path]:
    """
    Stitch multiple audio files into a single broadcast.

    Args:
        segments: List of segment dicts with keys:
            - path: Path to audio file
            - name: Segment name (e.g., "Hard News Block")
            - type: Segment type (news, show, business, ai_host)
            - title: Content title
            - source_feed: Feed name
        output_name: Output filename
        normalize: Whether to normalize loudness
        crossfade: Whether to use crossfade transitions
        template: Template name for manifest
        daypart: Daypart name for manifest

    Returns:
        Path to output file or None on failure
    """
    print(f"\n{'='*60}")
    print("AUDIO STITCHER")
    print(f"{'='*60}")

    processed_paths = []
    segment_infos = []
    current_position = 0.0

    for i, seg in enumerate(segments):
        path = seg["path"]
        name = seg.get("name", f"Segment {i+1}")
        seg_type = seg.get("type", "unknown")
        title = seg.get("title", "Untitled")
        source_feed = seg.get("source_feed", "Unknown")

        print(f"\n[PROCESSING] {name}")

        duration = get_duration_seconds(path)
        if not duration:
            print(f"  [SKIP] Could not get duration")
            continue

        print(f"  Duration: {duration:.1f}s ({duration/60:.1f} mins)")

        if normalize:
            normalized_path = TEMP_AUDIO_DIR / f"normalized_{i}.mp3"
            if normalize_audio(path, normalized_path):
                processed_paths.append(normalized_path)
                # Duration might change slightly after normalization
                duration = get_duration_seconds(normalized_path) or duration
            else:
                print(f"  [WARN] Normalization failed, using original")
                processed_paths.append(path)
        else:
            processed_paths.append(path)

        # Account for crossfade overlap (except first segment)
        if crossfade and i > 0:
            current_position -= CROSSFADE_SEC

        segment_info = SegmentInfo(
            index=i,
            name=name,
            segment_type=seg_type,
            title=title,
            source_feed=source_feed,
            start_sec=current_position,
            end_sec=current_position + duration,
            duration_sec=duration,
            normalized=normalize,
            author=seg.get("author", ""),
            image_url=seg.get("image_url", ""),
            description=seg.get("description", ""),
        )
        segment_infos.append(segment_info)
        current_position += duration

    if not processed_paths:
        print("[ERROR] No valid audio segments to stitch")
        return None

    # Stitch segments
    output_path = OUTPUT_DIR / output_name
    print(f"\n[STITCH] Combining {len(processed_paths)} segments...")

    if crossfade and len(processed_paths) > 1:
        print(f"  Using {CROSSFADE_SEC}s crossfade transitions")
        success = concatenate_with_crossfade(processed_paths, output_path)
    else:
        success = simple_concatenate(processed_paths, output_path)

    if success:
        final_duration = get_duration_seconds(output_path)
        print(f"\n[INFO] Total duration: {final_duration:.1f}s ({final_duration/60:.1f} mins)")
        print(f"[DONE] Created {output_name}")

        # Generate manifest
        manifest = BroadcastManifest(
            generated_at=datetime.now().isoformat(),
            template=template,
            daypart=daypart,
            total_duration=final_duration,
            audio_file=output_name,
            segments=[asdict(s) for s in segment_infos]
        )

        manifest_path = OUTPUT_DIR / "broadcast_manifest.json"
        with open(manifest_path, "w") as f:
            json.dump(asdict(manifest), f, indent=2)
        print(f"[MANIFEST] Saved to {manifest_path.name}")

        # Cleanup normalized temp files
        for p in processed_paths:
            if "normalized_" in p.name:
                p.unlink(missing_ok=True)

        return output_path
    else:
        print("[ERROR] Failed to stitch broadcast")
        return None


def load_manifest() -> Optional[dict]:
    """Load the current broadcast manifest."""
    manifest_path = OUTPUT_DIR / "broadcast_manifest.json"
    if manifest_path.exists():
        with open(manifest_path) as f:
            return json.load(f)
    return None


if __name__ == "__main__":
    print("Audio Engine Module Loaded")
    print(f"Output directory: {OUTPUT_DIR}")

    manifest = load_manifest()
    if manifest:
        print(f"\nCurrent broadcast manifest:")
        print(f"  Generated: {manifest['generated_at']}")
        print(f"  Template: {manifest['template']}")
        print(f"  Duration: {manifest['total_duration']:.1f}s")
        print(f"  Segments: {len(manifest['segments'])}")
