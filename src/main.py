#!/usr/bin/env python3
"""
Personal Radio Engine - Main Orchestrator
Phase 2.5: Template-driven scheduling with full segment support.
"""

import sys
import json
from pathlib import Path
from datetime import datetime

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from harvester import (
    get_latest_news,
    get_latest_business,
    get_latest_show,
    get_short_news,
    get_feature_short,
    get_feature_long,
    download_episode,
    Episode,
)
from audio_engine import (
    stitch_broadcast,
    split_podcast,
    split_podcast_multi,
    get_duration_seconds,
    TEMP_AUDIO_DIR,
)
from scheduler import (
    get_current_daypart,
    get_current_template,
    get_schedule_context,
    format_schedule_status,
)
from database import (
    init_database,
    record_play,
    can_play_episode,
    add_to_queue,
    get_next_queued,
    mark_queue_played,
    get_queue_length,
    get_stats,
    log_decision,
)
from templates import (
    get_template,
    get_processable_slots,
    SegmentSlot,
    SEGMENT_SOURCES,
    QUEUE_ELIGIBLE,
)
from ai_host import (
    generate_ai_segment,
    ai_segment_to_broadcast_segment,
    get_ai_segment_type,
)
from logger import logger

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"


def filter_playable(episodes: list[Episode], feed_type: str) -> list[Episode]:
    """Filter episodes based on 48-hour no-repeat rule."""
    playable = []
    for ep in episodes:
        if can_play_episode(ep.guid, feed_type):
            playable.append(ep)
        else:
            logger.skip(f"Skipping (played recently): {ep.title[:40]}")
    return playable


def process_news_segment() -> dict | None:
    """Fetch and process a news segment."""
    logger.fetch("Fetching news block...")
    episodes = get_latest_news(limit=3)

    if not episodes:
        logger.error("No news episodes available")
        return None

    # News doesn't have no-repeat rule, just use latest
    news_ep = episodes[0]
    logger.download(f"News: {news_ep.title[:50]}")
    news_path = download_episode(news_ep)

    if not news_path:
        return None

    # Record in database
    duration = get_duration_seconds(news_path)
    record_play(
        episode_id=news_ep.guid,
        source_feed=news_ep.source_feed,
        title=news_ep.title,
        feed_type="news",
        duration_seconds=int(duration) if duration else 0,
        image_url=news_ep.image_url or ""
    )

    logger.info(f"News ready: {news_ep.title[:40]}")

    return {
        "path": news_path,
        "name": "Hard News Block",
        "type": "news",
        "title": news_ep.title,
        "source_feed": news_ep.source_feed,
        "author": news_ep.author or "",
        "image_url": news_ep.image_url or "",
        "description": news_ep.description or "",
    }


def process_show_segment(split_at_minutes: float = 22) -> dict | None:
    """
    Fetch and process a show segment.
    If the show is longer than split_at_minutes, split it and queue Part 2.
    """
    # First check if there's a queued segment
    queued = get_next_queued()
    if queued:
        logger.info(f"Using queued segment: {queued['segment_name']}")
        mark_queue_played(queued["id"])

        return {
            "path": Path(queued["file_path"]),
            "name": queued["segment_name"],
            "type": "show_segment",
            "title": queued["title"],
            "source_feed": queued["source_feed"],
            "author": "",
            "image_url": "",
            "description": "",
        }

    # Fetch fresh shows
    logger.fetch("Fetching feature interview...")
    episodes = get_latest_show(limit=5)

    if not episodes:
        logger.error("No show episodes available")
        return None

    # Filter by 48-hour rule
    playable = filter_playable(episodes, "show")

    if not playable:
        logger.error("All shows played recently, none available")
        return None

    show_ep = playable[0]
    logger.download(f"Show: {show_ep.title[:50]}")
    show_path = download_episode(show_ep)

    if not show_path:
        return None

    duration = get_duration_seconds(show_path)
    split_threshold = split_at_minutes * 60

    if duration and duration > split_threshold + 5 * 60:
        # Long episode - split it
        logger.info(f"Splitting podcast ({duration/60:.0f} mins) to {split_at_minutes} min segment")

        part1_path, part2_path = split_podcast(
            show_path,
            part1_minutes=split_at_minutes,
            output_prefix=f"show_{show_ep.guid}"
        )

        if part1_path and part2_path:
            part2_duration = get_duration_seconds(part2_path)

            # If Part 2 is also very long, split it into multiple segments
            if part2_duration and part2_duration > split_threshold + 5 * 60:
                logger.info(f"Part 2 is {part2_duration/60:.0f} mins - splitting further")
                remaining_parts = split_podcast_multi(
                    part2_path,
                    segment_minutes=split_at_minutes,
                    output_prefix=f"show_{show_ep.guid}_remainder"
                )

                # Queue all remaining parts
                for i, part_path in enumerate(remaining_parts):
                    part_num = i + 2  # Part 2, 3, 4, etc.
                    part_dur = get_duration_seconds(part_path)
                    add_to_queue(
                        episode_id=show_ep.guid,
                        source_feed=show_ep.source_feed,
                        title=show_ep.title,
                        segment_name=f"Feature Interview (Part {part_num})",
                        segment_number=part_num,
                        file_path=str(part_path),
                        duration_seconds=int(part_dur) if part_dur else 0,
                        priority=1
                    )
                    logger.info(f"Queued Part {part_num} ({part_dur/60:.1f} mins)")
            else:
                # Part 2 is short enough, queue as-is
                add_to_queue(
                    episode_id=show_ep.guid,
                    source_feed=show_ep.source_feed,
                    title=show_ep.title,
                    segment_name="Feature Interview (Part 2)",
                    segment_number=2,
                    file_path=str(part2_path),
                    duration_seconds=int(part2_duration) if part2_duration else 0,
                    priority=1
                )
                logger.info(f"Queued Part 2 ({part2_duration/60:.0f} mins) for later")

            # Record play with Part 1 duration
            part1_duration = get_duration_seconds(part1_path)
            record_play(
                episode_id=show_ep.guid,
                source_feed=show_ep.source_feed,
                title=show_ep.title,
                feed_type="show",
                duration_seconds=int(duration) if duration else 0,
                image_url=show_ep.image_url or ""
            )

            return {
                "path": part1_path,
                "name": "Feature Interview (Part 1)",
                "type": "show_segment",
                "title": show_ep.title,
                "source_feed": show_ep.source_feed,
                "author": show_ep.author or "",
                "image_url": show_ep.image_url or "",
                "description": show_ep.description or "",
            }

    # Short episode - use as-is
    record_play(
        episode_id=show_ep.guid,
        source_feed=show_ep.source_feed,
        title=show_ep.title,
        feed_type="show",
        duration_seconds=int(duration) if duration else 0,
        image_url=show_ep.image_url or ""
    )

    return {
        "path": show_path,
        "name": "Feature Interview",
        "type": "show",
        "title": show_ep.title,
        "source_feed": show_ep.source_feed,
        "author": show_ep.author or "",
        "image_url": show_ep.image_url or "",
        "description": show_ep.description or "",
    }


def process_business_segment() -> dict | None:
    """Fetch and process a business news segment."""
    logger.fetch("Fetching business update...")
    episodes = get_latest_business(limit=3)

    if not episodes:
        logger.warn("No business episodes available")
        return None

    # Business doesn't have strict no-repeat (news-like)
    biz_ep = episodes[0]
    logger.download(f"Business: {biz_ep.title[:50]}")
    biz_path = download_episode(biz_ep)

    if not biz_path:
        return None

    duration = get_duration_seconds(biz_path)
    record_play(
        episode_id=biz_ep.guid,
        source_feed=biz_ep.source_feed,
        title=biz_ep.title,
        feed_type="business",
        duration_seconds=int(duration) if duration else 0,
        image_url=biz_ep.image_url or ""
    )

    logger.info(f"Business ready: {biz_ep.title[:40]}")

    return {
        "path": biz_path,
        "name": "Business Update",
        "type": "business",
        "title": biz_ep.title,
        "source_feed": biz_ep.source_feed,
        "author": biz_ep.author or "",
        "image_url": biz_ep.image_url or "",
        "description": biz_ep.description or "",
    }


def process_short_news_segment() -> dict | None:
    """Fetch and process a short news segment (2-5 min)."""
    logger.fetch("Fetching short news...")
    episodes = get_short_news(limit=3)

    if not episodes:
        logger.error("No short news episodes available")
        return None

    news_ep = episodes[0]
    logger.download(f"Short News: {news_ep.title[:50]}")
    news_path = download_episode(news_ep)

    if not news_path:
        return None

    duration = get_duration_seconds(news_path)
    record_play(
        episode_id=news_ep.guid,
        source_feed=news_ep.source_feed,
        title=news_ep.title,
        feed_type="news_short",
        duration_seconds=int(duration) if duration else 0,
        image_url=news_ep.image_url or ""
    )

    logger.info(f"Short news ready: {news_ep.title[:40]}")

    return {
        "path": news_path,
        "name": "Quick Headlines",
        "type": "news_short",
        "title": news_ep.title,
        "source_feed": news_ep.source_feed,
        "author": news_ep.author or "",
        "image_url": news_ep.image_url or "",
        "description": news_ep.description or "",
    }


def process_feature_short_segment() -> dict | None:
    """Fetch and process a short feature segment (8-15 min) with 48h rule."""
    logger.fetch("Fetching short feature...")
    episodes = get_feature_short(limit=5)

    if not episodes:
        logger.error("No short feature episodes available")
        return None

    # Filter by 48-hour rule
    playable = filter_playable(episodes, "feature_short")

    if not playable:
        logger.error("All short features played recently, none available")
        return None

    feature_ep = playable[0]
    logger.download(f"Short Feature: {feature_ep.title[:50]}")
    feature_path = download_episode(feature_ep)

    if not feature_path:
        return None

    duration = get_duration_seconds(feature_path)
    record_play(
        episode_id=feature_ep.guid,
        source_feed=feature_ep.source_feed,
        title=feature_ep.title,
        feed_type="feature_short",
        duration_seconds=int(duration) if duration else 0,
        image_url=feature_ep.image_url or ""
    )

    logger.info(f"Short feature ready: {feature_ep.title[:40]}")

    return {
        "path": feature_path,
        "name": "Quick Feature",
        "type": "feature_short",
        "title": feature_ep.title,
        "source_feed": feature_ep.source_feed,
        "author": feature_ep.author or "",
        "image_url": feature_ep.image_url or "",
        "description": feature_ep.description or "",
    }


def process_feature_long_segment(split_at_minutes: float = 30) -> dict | None:
    """
    Fetch and process a long feature segment (20-45 min).
    If longer than split_at_minutes, split and queue remainder.
    """
    # First check if there's a queued segment
    queued = get_next_queued()
    if queued:
        logger.info(f"Using queued segment: {queued['segment_name']}")
        mark_queue_played(queued["id"])

        return {
            "path": Path(queued["file_path"]),
            "name": queued["segment_name"],
            "type": "feature_long",
            "title": queued["title"],
            "source_feed": queued["source_feed"],
            "author": "",
            "image_url": "",
            "description": "",
        }

    logger.fetch("Fetching long feature...")
    episodes = get_feature_long(limit=5)

    if not episodes:
        logger.error("No long feature episodes available")
        return None

    # Filter by 48-hour rule
    playable = filter_playable(episodes, "feature_long")

    if not playable:
        logger.error("All long features played recently, none available")
        return None

    feature_ep = playable[0]
    logger.download(f"Long Feature: {feature_ep.title[:50]}")
    feature_path = download_episode(feature_ep)

    if not feature_path:
        return None

    duration = get_duration_seconds(feature_path)
    split_threshold = split_at_minutes * 60

    if duration and duration > split_threshold + 5 * 60:
        # Long episode - split it
        logger.info(f"Splitting feature ({duration/60:.0f} mins) to {split_at_minutes} min segment")

        part1_path, part2_path = split_podcast(
            feature_path,
            part1_minutes=split_at_minutes,
            output_prefix=f"feature_{feature_ep.guid}"
        )

        if part1_path and part2_path:
            part2_duration = get_duration_seconds(part2_path)

            # Queue remainder
            add_to_queue(
                episode_id=feature_ep.guid,
                source_feed=feature_ep.source_feed,
                title=feature_ep.title,
                segment_name="Long Feature (Part 2)",
                segment_number=2,
                file_path=str(part2_path),
                duration_seconds=int(part2_duration) if part2_duration else 0,
                priority=1
            )
            logger.info(f"Queued Part 2 ({part2_duration/60:.0f} mins) for later")

            # Record play with full duration
            record_play(
                episode_id=feature_ep.guid,
                source_feed=feature_ep.source_feed,
                title=feature_ep.title,
                feed_type="feature_long",
                duration_seconds=int(duration) if duration else 0,
                image_url=feature_ep.image_url or ""
            )

            return {
                "path": part1_path,
                "name": "Long Feature (Part 1)",
                "type": "feature_long",
                "title": feature_ep.title,
                "source_feed": feature_ep.source_feed,
                "author": feature_ep.author or "",
                "image_url": feature_ep.image_url or "",
                "description": feature_ep.description or "",
            }

    # Short enough - use as-is
    record_play(
        episode_id=feature_ep.guid,
        source_feed=feature_ep.source_feed,
        title=feature_ep.title,
        feed_type="feature_long",
        duration_seconds=int(duration) if duration else 0,
        image_url=feature_ep.image_url or ""
    )

    return {
        "path": feature_path,
        "name": "Long Feature",
        "type": "feature_long",
        "title": feature_ep.title,
        "source_feed": feature_ep.source_feed,
        "author": feature_ep.author or "",
        "image_url": feature_ep.image_url or "",
        "description": feature_ep.description or "",
    }


def process_slot(
    slot: SegmentSlot,
    broadcast_id: str,
    daypart: str = "FOCUS",
    template: str = "monolith",
    previous_segment: dict = None,
    next_segment: dict = None,
    dry_run: bool = False
) -> dict | None:
    """
    Process a single template slot and return segment data.

    Routes to the appropriate processor based on segment type.
    """
    source = SEGMENT_SOURCES.get(slot.segment_type)
    segment = None
    decision_reason = ""

    # Check queue first for eligible types
    if slot.segment_type in QUEUE_ELIGIBLE:
        queued = get_next_queued()
        if queued:
            logger.info(f"Using queued segment for {slot.name}: {queued['segment_name']}")
            mark_queue_played(queued["id"])
            segment = {
                "path": Path(queued["file_path"]),
                "name": queued["segment_name"],
                "type": slot.segment_type,
                "title": queued["title"],
                "source_feed": queued["source_feed"],
                "author": "",
                "image_url": "",
                "description": "",
            }
            decision_reason = f"Used queued segment: {queued['segment_name']}"

    # If no queued content, fetch/generate
    if not segment:
        if source == "news_feed":
            segment = process_news_segment()
            if segment:
                segment["name"] = slot.name  # Use slot name
                decision_reason = f"Fetched fresh news"

        elif source == "business_feed":
            segment = process_business_segment()
            if segment:
                segment["name"] = slot.name
                decision_reason = f"Fetched fresh business"

        elif source == "show_feed":
            # Calculate target duration from slot
            target_mins = slot.target_duration_min
            segment = process_show_segment(split_at_minutes=target_mins)
            if segment:
                segment["name"] = slot.name
                segment["type"] = slot.segment_type
                decision_reason = f"Fetched show, target {target_mins:.0f}min"

        elif source == "news_short_pool":
            segment = process_short_news_segment()
            if segment:
                segment["name"] = slot.name
                decision_reason = "Fetched short news"

        elif source == "feature_short_pool":
            segment = process_feature_short_segment()
            if segment:
                segment["name"] = slot.name
                decision_reason = "Fetched short feature"

        elif source == "feature_long_pool":
            target_mins = slot.target_duration_min
            segment = process_feature_long_segment(split_at_minutes=target_mins)
            if segment:
                segment["name"] = slot.name
                decision_reason = f"Fetched long feature, target {target_mins:.0f}min"

        elif source == "ai_generate":
            # AI-generated segment
            ai_type = get_ai_segment_type(slot.segment_type)
            logger.info(f"Generating AI segment: {slot.name} ({ai_type})")

            ai_segment = generate_ai_segment(
                segment_type=ai_type,
                daypart=daypart,
                template=template,
                next_segment=next_segment,
                previous_segment=previous_segment,
                dry_run=dry_run
            )

            if ai_segment:
                segment = ai_segment_to_broadcast_segment(ai_segment, slot.name)
                decision_reason = f"AI generated ({ai_segment.model}, {ai_segment.tokens_used} tokens)"
                logger.info(f"AI script: \"{ai_segment.script_text[:60]}...\"")
            else:
                logger.warn(f"AI generation failed for {slot.name}")
                decision_reason = "AI generation failed"

    # Log the decision
    log_decision(
        broadcast_id=broadcast_id,
        decision_type="slot_fill",
        segment_slot=slot.name,
        chosen_option=segment["title"] if segment else "NONE",
        reason=decision_reason
    )

    return segment


def generate_broadcast(daypart_override: str = None, dry_run: bool = False, skip_ai: bool = False) -> Path:
    """
    Generate a broadcast based on current daypart and template.

    Uses template-driven slot processing to build the segment list.

    Args:
        daypart_override: Force a specific daypart
        dry_run: If True, use fallback scripts instead of calling LLM API
        skip_ai: If True, skip AI segments entirely

    Returns:
        Path to the generated broadcast file.
    """
    # Get schedule context
    ctx = get_schedule_context(daypart_override)

    logger.daypart(f"Generating for {ctx.daypart.name}", f"Template: {ctx.template.name}")

    # Generate unique broadcast ID for decision tracking
    broadcast_id = f"{ctx.daypart.name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    print("\n" + "=" * 60)
    print(f"PERSONAL RADIO ENGINE - {ctx.daypart.name}")
    print(f"Template: {ctx.template.name}")
    print(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    if dry_run:
        print("Mode: DRY RUN (no LLM API calls)")
    print("=" * 60)

    # Load template and get processable slots
    template = get_template(ctx.daypart.template)
    if not template:
        logger.error(f"Template not found: {ctx.daypart.template}")
        raise RuntimeError(f"Unknown template: {ctx.daypart.template}")

    slots = get_processable_slots(template, skip_ai=skip_ai)

    print(f"\n--- Template Slots ({len(slots)}/{len(template.slots)} processable) ---")
    for slot in template.slots:
        source = SEGMENT_SOURCES.get(slot.segment_type, "unknown")
        status = "PROCESS" if slot in slots else "SKIP"
        print(f"  [{slot.start_min:2.0f}-{slot.end_min:2.0f}] {slot.name:<30} [{status}]")

    print()

    # Process each slot with context
    segments = []
    for i, slot in enumerate(slots):
        logger.info(f"Processing slot: {slot.name} ({slot.segment_type})")

        # Build context for AI (what came before, what's next)
        prev_seg = segments[-1] if segments else None
        next_slot = slots[i + 1] if i + 1 < len(slots) else None
        next_seg_hint = {"title": next_slot.name, "type": next_slot.segment_type} if next_slot else None

        segment = process_slot(
            slot,
            broadcast_id,
            daypart=ctx.daypart.name,
            template=ctx.daypart.template,
            previous_segment=prev_seg,
            next_segment=next_seg_hint,
            dry_run=dry_run
        )
        if segment:
            segments.append(segment)
        else:
            logger.warn(f"No content for slot: {slot.name}")

    # === STITCH ===
    if not segments:
        logger.error("No segments available to create broadcast")
        raise RuntimeError("No segments available")

    logger.stitch(f"Stitching {len(segments)} segments...")

    output_path = stitch_broadcast(
        segments,
        output_name="broadcast_test.mp3",
        normalize=True,
        crossfade=True,
        template=ctx.daypart.template,
        daypart=ctx.daypart.name
    )

    if output_path:
        logger.info(f"Broadcast complete: {output_path.name}")

        # Log queue status
        queue_len = get_queue_length()
        if queue_len > 0:
            logger.info(f"Queue has {queue_len} segment(s) waiting")

        print("\n" + "=" * 60)
        print("BROADCAST COMPLETE")
        print(f"Output: {output_path}")
        print("=" * 60)
        return output_path
    else:
        logger.error("Failed to create broadcast")
        raise RuntimeError("Broadcast generation failed")


def show_status():
    """Display current system status."""
    print("\n" + "=" * 60)
    print("SYSTEM STATUS")
    print("=" * 60)

    # Schedule
    print("\n--- Schedule ---")
    print(format_schedule_status())

    # Database stats
    print("\n--- Database ---")
    stats = get_stats()
    print(f"Total episodes played: {stats['total_episodes']}")
    print(f"Queue length: {stats['queue_length']}")
    print(f"Total hours played: {stats['total_hours_played']}")
    if stats['episodes_by_type']:
        print("By type:", stats['episodes_by_type'])


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(description="Personal Radio Engine")
    parser.add_argument("--daypart", "-d", help="Force a specific daypart")
    parser.add_argument("--status", "-s", action="store_true", help="Show system status")
    parser.add_argument("--init-db", action="store_true", help="Initialize database")
    parser.add_argument("--dry-run", action="store_true", help="Use fallback scripts instead of LLM API")
    parser.add_argument("--skip-ai", action="store_true", help="Skip AI segments entirely")
    args = parser.parse_args()

    print("\n🎙️  Personal Radio Engine v0.3")
    print("   Phase 3: AI Host\n")

    # Initialize database if needed
    init_database()

    if args.status:
        show_status()
        return

    try:
        output = generate_broadcast(
            daypart_override=args.daypart,
            dry_run=args.dry_run,
            skip_ai=args.skip_ai
        )
        print(f"\n✅ Success! Play with: open \"{output}\"")
    except KeyboardInterrupt:
        print("\n[INTERRUPTED]")
        sys.exit(0)
    except Exception as e:
        print(f"\n[FATAL ERROR] {e}")
        raise


if __name__ == "__main__":
    main()
