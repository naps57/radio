"""
RSS Harvester Module
Fetches podcast/news enclosures from RSS feeds with proper headers.
"""

import json
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
import xml.etree.ElementTree as ET

import requests

from config import get_config
from retry import retry

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
TEMP_AUDIO_DIR = DATA_DIR / "temp_audio"

# Ensure directories exist
TEMP_AUDIO_DIR.mkdir(parents=True, exist_ok=True)

# User-Agent to avoid 403 blocks
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) RadioEngine/1.0"
HEADERS = {"User-Agent": USER_AGENT}


@dataclass
class Episode:
    """Represents a podcast/news episode."""
    guid: str
    title: str
    url: str
    source_feed: str
    feed_type: str
    pub_date: Optional[datetime]
    duration_seconds: Optional[int]
    local_path: Optional[Path] = None
    # Enhanced metadata
    author: Optional[str] = None
    image_url: Optional[str] = None
    description: Optional[str] = None


def load_feeds() -> dict:
    """Load feed configuration from feeds.json."""
    feeds_path = CONFIG_DIR / "feeds.json"
    with open(feeds_path, "r") as f:
        return json.load(f)


def generate_episode_id(url: str) -> str:
    """Generate a unique ID from URL hash."""
    return hashlib.md5(url.encode()).hexdigest()[:12]


def parse_duration(duration_str: Optional[str]) -> Optional[int]:
    """Parse iTunes duration string to seconds."""
    if not duration_str:
        return None

    parts = duration_str.split(":")
    try:
        if len(parts) == 3:  # HH:MM:SS
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        elif len(parts) == 2:  # MM:SS
            return int(parts[0]) * 60 + int(parts[1])
        else:  # Seconds only
            return int(parts[0])
    except ValueError:
        return None


def parse_pub_date(date_str: Optional[str]) -> Optional[datetime]:
    """Parse RSS pubDate to datetime."""
    if not date_str:
        return None

    # Common RSS date formats
    formats = [
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S %Z",
        "%Y-%m-%dT%H:%M:%S%z",
    ]

    for fmt in formats:
        try:
            return datetime.strptime(date_str.strip(), fmt)
        except ValueError:
            continue

    return None


@retry(exceptions=(requests.RequestException,))
def _fetch_feed_with_retry(feed_url: str, timeout: int) -> requests.Response:
    """Internal function to fetch feed with retry logic."""
    response = requests.get(feed_url, headers=HEADERS, timeout=timeout)
    response.raise_for_status()
    return response


def fetch_feed(feed_url: str) -> Optional[ET.Element]:
    """Fetch and parse an RSS feed with retry logic."""
    config = get_config()
    try:
        response = _fetch_feed_with_retry(feed_url, timeout=config.feed_timeout)
        return ET.fromstring(response.content)
    except Exception as e:
        print(f"[ERROR] Failed to fetch feed {feed_url}: {e}")
        return None


def extract_episodes(root: ET.Element, feed_name: str, feed_type: str, limit: int = 5) -> list[Episode]:
    """Extract episodes from parsed RSS feed."""
    episodes = []

    # iTunes namespace
    itunes_ns = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"

    channel = root.find("channel")
    if channel is None:
        return episodes

    # Get channel-level image as fallback
    channel_image = None
    img_el = channel.find(f"{itunes_ns}image")
    if img_el is not None:
        channel_image = img_el.get("href")
    if not channel_image:
        img_el = channel.find("image/url")
        if img_el is not None:
            channel_image = img_el.text

    # Get channel-level author as fallback
    channel_author = channel.findtext(f"{itunes_ns}author")

    for item in channel.findall("item")[:limit]:
        # Find enclosure (the audio file)
        enclosure = item.find("enclosure")
        if enclosure is None:
            continue

        audio_url = enclosure.get("url")
        if not audio_url:
            continue

        # Extract metadata
        title = item.findtext("title", "Untitled")
        guid = item.findtext("guid", audio_url)
        pub_date_str = item.findtext("pubDate")

        # Duration
        duration_str = item.findtext(f"{itunes_ns}duration")

        # Author (item-level or channel-level fallback)
        author = item.findtext(f"{itunes_ns}author") or channel_author

        # Image (item-level or channel-level fallback)
        image_url = None
        item_img = item.find(f"{itunes_ns}image")
        if item_img is not None:
            image_url = item_img.get("href")
        if not image_url:
            image_url = channel_image

        # Description (prefer itunes:summary, fall back to description)
        description = item.findtext(f"{itunes_ns}summary")
        if not description:
            description = item.findtext("description")
        if description and len(description) > 500:
            description = description[:500] + "..."

        episode = Episode(
            guid=generate_episode_id(guid),
            title=title,
            url=audio_url,
            source_feed=feed_name,
            feed_type=feed_type,
            pub_date=parse_pub_date(pub_date_str),
            duration_seconds=parse_duration(duration_str),
            author=author,
            image_url=image_url,
            description=description,
        )
        episodes.append(episode)

    return episodes


def validate_audio_file(path: Path) -> bool:
    """Validate that a file is a valid, playable MP3."""
    import subprocess

    # Check file exists and size > 1MB
    if not path.exists():
        return False

    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb < 1:
        print(f"[WARN] File too small: {size_mb:.2f}MB")
        return False

    # Check with ffprobe that it's a valid audio file
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True,
            text=True,
            timeout=30
        )
        duration = float(result.stdout.strip())
        if duration <= 0:
            print(f"[WARN] Invalid duration: {duration}")
            return False
        return True
    except Exception as e:
        print(f"[WARN] Validation failed: {e}")
        return False


@retry(exceptions=(requests.RequestException,))
def _download_with_retry(url: str, local_path: Path, timeout: int) -> None:
    """Internal function to download file with retry logic."""
    response = requests.get(url, headers=HEADERS, stream=True, timeout=timeout)
    response.raise_for_status()

    with open(local_path, "wb") as f:
        for chunk in response.iter_content(chunk_size=8192):
            f.write(chunk)


def download_episode(episode: Episode, force: bool = False) -> Optional[Path]:
    """Download an episode to temp_audio directory with retry logic."""
    config = get_config()

    # Create filename from episode ID
    filename = f"{episode.guid}.mp3"
    local_path = TEMP_AUDIO_DIR / filename

    # Skip if already downloaded and valid
    if local_path.exists() and not force:
        if validate_audio_file(local_path):
            print(f"[SKIP] Already downloaded: {episode.title[:50]}")
            episode.local_path = local_path
            return local_path
        else:
            print(f"[REDOWNLOAD] Invalid file, re-downloading: {episode.title[:50]}")

    print(f"[DOWNLOAD] {episode.title[:50]}...")

    try:
        _download_with_retry(episode.url, local_path, timeout=config.download_timeout)

        # Validate the downloaded file
        if not validate_audio_file(local_path):
            print(f"[ERROR] Downloaded file is invalid: {episode.title}")
            local_path.unlink(missing_ok=True)
            return None

        episode.local_path = local_path
        print(f"[OK] Downloaded to {filename}")
        return local_path

    except Exception as e:
        print(f"[ERROR] Download failed for {episode.title}: {e}")
        return None


def get_latest_news(limit: int = 1) -> list[Episode]:
    """Fetch the latest news episodes."""
    feeds = load_feeds()
    all_episodes = []

    for feed in sorted(feeds.get("news", []), key=lambda x: x.get("priority", 99)):
        print(f"[FETCH] News feed: {feed['name']}")
        root = fetch_feed(feed["url"])
        if root is not None:
            episodes = extract_episodes(root, feed["name"], "news", limit=limit)
            all_episodes.extend(episodes)
            if len(all_episodes) >= limit:
                break

    return all_episodes[:limit]


def get_latest_business(limit: int = 1) -> list[Episode]:
    """Fetch the latest business briefing episodes."""
    feeds = load_feeds()
    all_episodes = []

    for feed in sorted(feeds.get("business", []), key=lambda x: x.get("priority", 99)):
        print(f"[FETCH] Business feed: {feed['name']}")
        root = fetch_feed(feed["url"])
        if root is not None:
            episodes = extract_episodes(root, feed["name"], "business", limit=limit)
            all_episodes.extend(episodes)
            if len(all_episodes) >= limit:
                break

    return all_episodes[:limit]


def get_latest_show(category: Optional[str] = None, limit: int = 1) -> list[Episode]:
    """Fetch the latest show episodes, optionally filtered by category."""
    feeds = load_feeds()
    all_episodes = []

    for feed in feeds.get("shows", []):
        if category and feed.get("category") != category:
            continue

        print(f"[FETCH] Show feed: {feed['name']}")
        root = fetch_feed(feed["url"])
        if root is not None:
            episodes = extract_episodes(root, feed["name"], "show", limit=limit)
            all_episodes.extend(episodes)

    # Sort by pub_date (newest first)
    all_episodes.sort(
        key=lambda x: x.pub_date or datetime.min.replace(tzinfo=None),
        reverse=True
    )

    return all_episodes[:limit]


def get_short_news(limit: int = 1) -> list[Episode]:
    """
    Fetch short news episodes (2-5 min) from news_short feeds.
    Falls back to regular news if news_short category is empty.
    """
    feeds = load_feeds()
    all_episodes = []

    # Try news_short feeds first
    news_short_feeds = feeds.get("news_short", [])
    if news_short_feeds:
        for feed in sorted(news_short_feeds, key=lambda x: x.get("priority", 99)):
            print(f"[FETCH] Short news feed: {feed['name']}")
            root = fetch_feed(feed["url"])
            if root is not None:
                episodes = extract_episodes(root, feed["name"], "news_short", limit=limit)
                all_episodes.extend(episodes)
                if len(all_episodes) >= limit:
                    break

    # Fallback to regular news if no short news available
    if not all_episodes:
        print("[FALLBACK] No short news, using regular news feeds")
        return get_latest_news(limit=limit)

    return all_episodes[:limit]


def get_feature_short(limit: int = 1) -> list[Episode]:
    """
    Fetch short feature episodes (8-15 min) from features_short feeds.
    Falls back to regular shows if features_short category is empty.
    """
    feeds = load_feeds()
    all_episodes = []

    features_short_feeds = feeds.get("features_short", [])
    if features_short_feeds:
        for feed in sorted(features_short_feeds, key=lambda x: x.get("priority", 99)):
            print(f"[FETCH] Short feature feed: {feed['name']}")
            root = fetch_feed(feed["url"])
            if root is not None:
                episodes = extract_episodes(root, feed["name"], "feature_short", limit=limit)
                all_episodes.extend(episodes)
                if len(all_episodes) >= limit:
                    break

    # Fallback to regular shows if no short features available
    if not all_episodes:
        print("[FALLBACK] No short features, using regular show feeds")
        return get_latest_show(limit=limit)

    # Sort by pub_date (newest first)
    all_episodes.sort(
        key=lambda x: x.pub_date or datetime.min.replace(tzinfo=None),
        reverse=True
    )

    return all_episodes[:limit]


def get_feature_long(limit: int = 1) -> list[Episode]:
    """
    Fetch long feature episodes (20-45 min) from features_long feeds.
    Falls back to regular shows if features_long category is empty.
    """
    feeds = load_feeds()
    all_episodes = []

    features_long_feeds = feeds.get("features_long", [])
    if features_long_feeds:
        for feed in sorted(features_long_feeds, key=lambda x: x.get("priority", 99)):
            print(f"[FETCH] Long feature feed: {feed['name']}")
            root = fetch_feed(feed["url"])
            if root is not None:
                episodes = extract_episodes(root, feed["name"], "feature_long", limit=limit)
                all_episodes.extend(episodes)
                if len(all_episodes) >= limit:
                    break

    # Fallback to regular shows if no long features available
    if not all_episodes:
        print("[FALLBACK] No long features, using regular show feeds")
        return get_latest_show(limit=limit)

    # Sort by pub_date (newest first)
    all_episodes.sort(
        key=lambda x: x.pub_date or datetime.min.replace(tzinfo=None),
        reverse=True
    )

    return all_episodes[:limit]


if __name__ == "__main__":
    # Test the harvester
    print("=" * 60)
    print("Testing RSS Harvester")
    print("=" * 60)

    print("\n--- Latest News ---")
    news = get_latest_news(limit=1)
    for ep in news:
        print(f"  {ep.title[:60]}")
        download_episode(ep)

    print("\n--- Latest Show ---")
    shows = get_latest_show(limit=1)
    for ep in shows:
        print(f"  {ep.title[:60]} ({ep.duration_seconds}s)")
        download_episode(ep)

    print("\n[DONE]")
