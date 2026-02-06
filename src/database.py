"""
Database Module
SQLite database for tracking episode history and enforcing scheduling rules.
"""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
from contextlib import contextmanager

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "radio.db"

# Ensure data directory exists
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Scheduling rules
NO_REPEAT_HOURS = 48  # Don't replay long-form content within this window


@dataclass
class EpisodeRecord:
    """Database record for a played episode."""
    episode_id: str
    source_feed: str
    title: str
    feed_type: str
    duration_seconds: int
    last_played_at: datetime
    play_count: int = 1
    image_url: str = ""


@contextmanager
def get_connection():
    """Context manager for database connections."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_database():
    """Initialize the database schema."""
    with get_connection() as conn:
        cursor = conn.cursor()

        # Episodes table - tracks all played episodes
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS episodes (
                episode_id TEXT PRIMARY KEY,
                source_feed TEXT NOT NULL,
                title TEXT NOT NULL,
                feed_type TEXT NOT NULL,
                duration_seconds INTEGER,
                last_played_at TIMESTAMP NOT NULL,
                play_count INTEGER DEFAULT 1,
                image_url TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Queue table - tracks podcast segments waiting to be played
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                episode_id TEXT NOT NULL,
                source_feed TEXT NOT NULL,
                title TEXT NOT NULL,
                segment_name TEXT NOT NULL,
                segment_number INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                duration_seconds INTEGER,
                priority INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                played_at TIMESTAMP,
                UNIQUE(episode_id, segment_number)
            )
        """)

        # Segment cache - stores pre-split segments for reuse
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS segment_cache (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                episode_id TEXT NOT NULL,
                segment_number INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                start_sec REAL NOT NULL,
                end_sec REAL NOT NULL,
                duration_seconds INTEGER,
                split_confidence TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP,
                UNIQUE(episode_id, segment_number)
            )
        """)

        # Decisions log - tracks scheduling decisions for debugging
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                broadcast_id TEXT NOT NULL,
                decision_type TEXT NOT NULL,
                segment_slot TEXT,
                chosen_option TEXT,
                reason TEXT,
                alternatives TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Index for faster lookups
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_episodes_last_played
            ON episodes(last_played_at DESC)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_episodes_feed_type
            ON episodes(feed_type, last_played_at DESC)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_queue_priority
            ON queue(played_at, priority DESC, created_at ASC)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_segment_cache_episode
            ON segment_cache(episode_id, segment_number)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_decisions_broadcast
            ON decisions(broadcast_id, created_at DESC)
        """)

    print(f"[DB] Initialized database at {DB_PATH}")


def record_play(
    episode_id: str,
    source_feed: str,
    title: str,
    feed_type: str,
    duration_seconds: int,
    image_url: str = ""
) -> None:
    """Record that an episode was played."""
    with get_connection() as conn:
        cursor = conn.cursor()
        now = datetime.now()

        # Upsert - update if exists, insert if not
        cursor.execute("""
            INSERT INTO episodes (episode_id, source_feed, title, feed_type,
                                  duration_seconds, last_played_at, play_count, image_url)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(episode_id) DO UPDATE SET
                last_played_at = ?,
                play_count = play_count + 1
        """, (episode_id, source_feed, title, feed_type, duration_seconds,
              now, image_url, now))

    print(f"[DB] Recorded play: {title[:50]}")


def can_play_episode(episode_id: str, feed_type: str) -> bool:
    """
    Check if an episode can be played based on no-repeat rules.

    - News: Always playable (no repeat rule)
    - Shows/Features: Must not have played in last 48 hours
    """
    # News is always playable
    if feed_type == "news":
        return True

    with get_connection() as conn:
        cursor = conn.cursor()
        cutoff = datetime.now() - timedelta(hours=NO_REPEAT_HOURS)

        cursor.execute("""
            SELECT last_played_at FROM episodes
            WHERE episode_id = ? AND last_played_at > ?
        """, (episode_id, cutoff))

        result = cursor.fetchone()

        if result:
            print(f"[DB] Episode {episode_id[:8]} played recently, skipping")
            return False
        return True


def get_recent_episodes(feed_type: Optional[str] = None, limit: int = 10) -> list[EpisodeRecord]:
    """Get recently played episodes, optionally filtered by type."""
    with get_connection() as conn:
        cursor = conn.cursor()

        if feed_type:
            cursor.execute("""
                SELECT * FROM episodes
                WHERE feed_type = ?
                ORDER BY last_played_at DESC
                LIMIT ?
            """, (feed_type, limit))
        else:
            cursor.execute("""
                SELECT * FROM episodes
                ORDER BY last_played_at DESC
                LIMIT ?
            """, (limit,))

        rows = cursor.fetchall()
        return [EpisodeRecord(
            episode_id=row["episode_id"],
            source_feed=row["source_feed"],
            title=row["title"],
            feed_type=row["feed_type"],
            duration_seconds=row["duration_seconds"],
            last_played_at=datetime.fromisoformat(row["last_played_at"]),
            play_count=row["play_count"],
            image_url=row["image_url"] or ""
        ) for row in rows]


def get_playable_episodes(episodes: list, feed_type: str) -> list:
    """Filter a list of episodes to only those that can be played."""
    return [ep for ep in episodes if can_play_episode(ep.guid, feed_type)]


# === Queue Management ===

def add_to_queue(
    episode_id: str,
    source_feed: str,
    title: str,
    segment_name: str,
    segment_number: int,
    file_path: str,
    duration_seconds: int,
    priority: int = 0
) -> None:
    """Add a segment to the playback queue."""
    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            INSERT OR REPLACE INTO queue
            (episode_id, source_feed, title, segment_name, segment_number,
             file_path, duration_seconds, priority)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (episode_id, source_feed, title, segment_name, segment_number,
              file_path, duration_seconds, priority))

    print(f"[DB] Queued: {segment_name} ({title[:30]})")


def get_next_queued() -> Optional[dict]:
    """Get the next unplayed item from the queue."""
    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT * FROM queue
            WHERE played_at IS NULL
            ORDER BY priority DESC, created_at ASC
            LIMIT 1
        """)

        row = cursor.fetchone()
        if row:
            return dict(row)
        return None


def mark_queue_played(queue_id: int) -> None:
    """Mark a queue item as played."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE queue SET played_at = ? WHERE id = ?
        """, (datetime.now(), queue_id))


def get_queue_length() -> int:
    """Get number of items waiting in queue."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM queue WHERE played_at IS NULL")
        return cursor.fetchone()[0]


def get_pending_queue() -> list[dict]:
    """Get all pending items in the queue."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM queue
            WHERE played_at IS NULL
            ORDER BY priority DESC, created_at ASC
        """)
        return [dict(row) for row in cursor.fetchall()]


def clear_old_queue(days: int = 7) -> int:
    """Clear queue items older than specified days."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cutoff = datetime.now() - timedelta(days=days)
        cursor.execute("DELETE FROM queue WHERE created_at < ?", (cutoff,))
        return cursor.rowcount


# === Segment Cache ===

def cache_segment(
    episode_id: str,
    segment_number: int,
    file_path: str,
    start_sec: float,
    end_sec: float,
    split_confidence: str = "unknown",
    expire_days: int = 7
) -> None:
    """Cache a split segment for potential reuse."""
    with get_connection() as conn:
        cursor = conn.cursor()
        expires_at = datetime.now() + timedelta(days=expire_days)
        duration = int(end_sec - start_sec)

        cursor.execute("""
            INSERT OR REPLACE INTO segment_cache
            (episode_id, segment_number, file_path, start_sec, end_sec,
             duration_seconds, split_confidence, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (episode_id, segment_number, file_path, start_sec, end_sec,
              duration, split_confidence, expires_at))


def get_cached_segment(episode_id: str, segment_number: int) -> Optional[dict]:
    """Get a cached segment if it exists and hasn't expired."""
    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT * FROM segment_cache
            WHERE episode_id = ? AND segment_number = ?
            AND expires_at > ?
        """, (episode_id, segment_number, datetime.now()))

        row = cursor.fetchone()
        if row:
            # Verify file still exists
            if Path(row["file_path"]).exists():
                return dict(row)
            else:
                # File gone, remove cache entry
                cursor.execute(
                    "DELETE FROM segment_cache WHERE id = ?",
                    (row["id"],)
                )
        return None


def clear_expired_cache() -> int:
    """Remove expired segment cache entries."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM segment_cache WHERE expires_at < ?",
            (datetime.now(),)
        )
        return cursor.rowcount


# === Decision Logging ===

def log_decision(
    broadcast_id: str,
    decision_type: str,
    segment_slot: str = "",
    chosen_option: str = "",
    reason: str = "",
    alternatives: list = None
) -> None:
    """Log a scheduling decision for debugging."""
    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            INSERT INTO decisions
            (broadcast_id, decision_type, segment_slot, chosen_option, reason, alternatives)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            broadcast_id,
            decision_type,
            segment_slot,
            chosen_option,
            reason,
            ",".join(alternatives) if alternatives else ""
        ))


def get_broadcast_decisions(broadcast_id: str) -> list[dict]:
    """Get all decisions for a specific broadcast."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM decisions
            WHERE broadcast_id = ?
            ORDER BY created_at ASC
        """, (broadcast_id,))

        return [dict(row) for row in cursor.fetchall()]


# === Statistics ===

def get_stats() -> dict:
    """Get database statistics."""
    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM episodes")
        total_episodes = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM queue WHERE played_at IS NULL")
        queue_length = cursor.fetchone()[0]

        cursor.execute("""
            SELECT feed_type, COUNT(*) as count
            FROM episodes
            GROUP BY feed_type
        """)
        by_type = {row["feed_type"]: row["count"] for row in cursor.fetchall()}

        cursor.execute("""
            SELECT SUM(duration_seconds) / 3600.0 as hours FROM episodes
        """)
        total_hours = cursor.fetchone()[0] or 0

        return {
            "total_episodes": total_episodes,
            "queue_length": queue_length,
            "episodes_by_type": by_type,
            "total_hours_played": round(total_hours, 1)
        }


if __name__ == "__main__":
    # Initialize and test
    init_database()

    print("\n=== Database Stats ===")
    stats = get_stats()
    print(f"Total episodes: {stats['total_episodes']}")
    print(f"Queue length: {stats['queue_length']}")
    print(f"Total hours played: {stats['total_hours_played']}")
