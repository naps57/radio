# Product Requirements Document: Custom Radio Engine

**Version:** 1.0
**Status:** Initialization
**Target User:** John Napoli

---

## 1. Executive Summary

The goal is to build an autonomous, 24/7 "Personal Radio Station" engine. Unlike standard playlist generators, this system emulates the flow of a professional broadcast station. It stitches together real-time hourly news, long-form podcast content (split across segments), and AI-generated "Host Bits" that provide context, weather, and continuity.

The system is defined by a **6-Daypart Macro Schedule** that adapts the content pacing and "AI Host Persona" to match the listener's circadian rhythm (e.g., high-energy briefings in the morning, deep-focus narratives in the afternoon).

---

## 2. System Architecture: The "Time-Based" Logic

### 2.1. The Macro Schedule (6 Dayparts)

The system must query the current system time and switch between these 6 "Logic Templates."

| ID | Time Block | Daypart Name | Vibe / Pacing | Logic Template |
|----|------------|--------------|---------------|----------------|
| 01 | 06:00 – 09:00 | DAWN | Urgent, Efficient, High-Frequency | The Sprinter |
| 02 | 09:00 – 12:00 | FOCUS | Academic, Minimalist, Steady | The Monolith |
| 03 | 12:00 – 14:00 | PULSE | Casual, Discovery-Focused | The Shuffle |
| 04 | 14:00 – 18:00 | STORY | Sophisticated, Narrative | The Monolith (Narrative) |
| 05 | 18:00 – 22:00 | WRAP | Witty, Opinionated, Analytical | The Synthesis |
| 06 | 22:00 – 06:00 | DRIFT | Low-Register, Ambient, Slow | The Ambient |

### 2.2. The Micro Schedule (Hourly Logic Loops)

Every hour is constructed dynamically using one of these three templates.

---

#### Template A: "The Sprinter" (High Turnover)

**Used in:** DAWN, PULSE

| Time | Segment | Description |
|------|---------|-------------|
| 00:00 - 05:00 | Hard News Block | Latest available hourly news bulletin |
| 05:00 - 15:00 | Business Short | 10-min market briefing or tech update |
| 15:00 - 18:00 | AI Host Bit | Time check, Local Weather (Palo Alto), and intro to next segment |
| 18:00 - 30:00 | Newsletter Audio | AI-narrated summary of top industry newsletters (Text-to-Speech) |
| 30:00 - 33:00 | Headlines Refresh | 3-minute secondary news update |
| 33:00 - 55:00 | Feature Interview (Part 1) | First 22 mins of a relevant podcast |
| 55:00 - 60:00 | AI Recap | Summary of the interview + "Coming Up" teaser |

---

#### Template B: "The Monolith" (Deep Work)

**Used in:** FOCUS, STORY

| Time | Segment | Description |
|------|---------|-------------|
| 00:00 - 01:00 | AI Billboard | Minimal intro setting the stage for the deep dive |
| 01:00 - 06:00 | Hard News Block | Mandatory top-of-hour update |
| 06:00 - 55:00 | The Deep Dive | A single long-form episode (FinTech, History, or Strategy) |
| 55:00 - 60:00 | AI Synthesis | 3 key takeaways from the episode |

> **Logic:** If episode > 49 mins, split at natural silence points or allow run-over logic (carry to next hour).

---

#### Template C: "The Synthesis" (Wind Down)

**Used in:** WRAP, DRIFT

| Time | Segment | Description |
|------|---------|-------------|
| 00:00 - 10:00 | The Daily Wrap (AI) | Synthesized summary of the day's market/tech movements |
| 10:00 - 45:00 | Roundtable/Banter | Opinion-heavy content or "Best Of" archives |
| 45:00 - 55:00 | Evergreen Clip | Random selection from highly-rated historical episodes |
| 55:00 - 60:00 | Sign-off | Ambient fade-out to music bed |

---

## 3. Technical Specifications

### 3.1. Data & Content Layer (`/data`)

**RSS Harvester:** A robust Python module to fetch enclosures from a `feeds.json` configuration file.

- **Constraint:** Must handle `User-Agent` headers to avoid 403 blocks.
- **Constraint:** Must support both "News" (frequent updates) and "Show" (long-form) feed types.

**Database (`radio.db`):** SQLite database to track:

| Field | Description |
|-------|-------------|
| `episode_id` | Unique GUID/URL hash |
| `source_feed` | Feed name |
| `duration_seconds` | Episode length |
| `last_played_at` | Timestamp |

> **Logic:** Enforce a 48-hour "No Repeat" rule for long-form content.

### 3.2. Audio Engine Layer (`/engine`)

**Stitcher:** Uses `ffmpeg-python` or `pydub`.

**Normalization:** All assets must be normalized to **-14 LUFS** (Standard Broadcast Loudness) to prevent volume jumps between AI and Podcasts.

**Smart Trimming:**
- **Ad Detection:** Scan first/last 60s of files. If silence > 0.8s is detected, consider it a potential ad-break point.
- **Chapter Parsing:** If ID3 tags contain "Chapter" data, identify and skip chapters labeled "Sponsor" or "Ad".

**Gapless Playback:** Crossfade (1.5s) between all segments.

### 3.3. AI & Persona Layer (`/persona`)

**Context Injection:** The script generator must accept:
- `Current_Time`
- `Weather_Data` (via generic API interface)
- `Next_Track_Title`

**Dynamic Tone:**
- **Sprinter Prompt:** "You are energetic, concise. Use short sentences. Focus on utility."
- **Drift Prompt:** "You are calm, speaking in a lower register. Use pauses. Focus on relaxation."

---

## 4. Implementation Roadmap

### Phase 1: The Foundation (Broadcast Package Generation)

**Objective:** Move beyond simple audio stitching. Build the "Broadcast Package" logic that powers the dashboard UI (Timeline, Now Playing, Logs) alongside audio generation.

#### 1.1 Configuration & State Management (`/config`)

| File | Purpose |
|------|---------|
| `feeds.json` | JSON array of RSS feeds with type tags ("news", "feature", "market") |
| `dayparts.json` | Time definitions and prompt templates for each daypart |
| `system_state.json` | Persist current state across restarts |

**`system_state.json` Structure:**
```json
{
  "current_broadcast": "broadcast_test.mp3",
  "generated_at": "2026-02-05T23:05:49",
  "daypart_override": null,
  "playback_position": 142.5
}
```

**Daypart Overrides:** Accept `force_daypart` argument via CLI or API to support UI dropdown testing.

#### 1.2 Enhanced Harvester (`harvester.py`)

**Metadata Extraction:** In addition to downloading MP3s, extract and return:
- `title` - For "Now Playing" display
- `author` - Host/creator name
- `image_url` - Album art for UI
- `duration` - Precise seconds for timeline calculation
- `description` - Episode summary for tooltips

**Validation:** Verify downloaded files:
- Size > 1MB
- Valid MP3 (ffprobe check)
- Duration > 0

Log failures to `system.log`.

#### 1.3 The "Timeline" Logic Core (`audio_engine.py`)

**Manifest Generator:** Before stitching, calculate exact start/end times of every segment.

**Output:** Generate `broadcast_manifest.json` that the frontend reads for the "Broadcast Timeline" bar.

```json
{
  "generated_at": "2026-02-05T23:05:49",
  "template": "sprinter",
  "daypart": "DAWN",
  "total_duration": 1642.2,
  "segments": [
    {
      "index": 0,
      "name": "Hard News Block",
      "segment_type": "news",
      "title": "NPR News: 02-06-2026 1AM EST",
      "source_feed": "NPR News Now",
      "image_url": "https://...",
      "start_sec": 0.0,
      "end_sec": 323.7,
      "expected_duration": 300,
      "actual_duration": 323.7,
      "status": "ready"
    }
  ]
}
```

#### 1.4 The Audio Engine (`audio_engine.py`)

| Feature | Implementation |
|---------|----------------|
| Stitching | Concatenate segments based on manifest |
| Crossfade | 1.5s crossfade between all segments |
| Normalization | -14 LUFS broadcast standard |
| Segment Caching | Keep normalized segments cached to speed up regeneration |

#### 1.5 Output Deliverables

| File | Purpose |
|------|---------|
| `current_broadcast.mp3` | The playable audio file |
| `broadcast_manifest.json` | Metadata for UI timeline |
| `system_state.json` | Persisted state for resume |
| `system.log` | Text log for UI console + debugging |

#### 1.6 Additional Features

| Feature | Description |
|---------|-------------|
| **Feed Health Check** | `/api/health` endpoint showing which feeds are reachable |
| **Fallback Content** | If feed fails, use cached content or placeholder |
| **Expected vs Actual** | Show template target duration vs actual content duration |
| **Playback Sync** | Save position to `system_state.json` every 10s so refresh resumes |

#### 1.7 Dashboard UI (`server.py`)

- **Now Playing:** Track title, source, type badge, album art, progress bar
- **Broadcast Timeline:** Visual segment breakdown with progress indicators
- **System Log:** Color-coded real-time log display
- **Controls:** Play/Pause, Skip Segment, Generate, Force Daypart

### Phase 2: The Logic Core (Enhanced)

**Objective:** Transform the static generator into a dynamic scheduler with intelligent splitting, history tracking, gap filling, and resilience.

**Status:** In Progress

#### 2.1 Database Architecture (`database.py`)

**Normalized schema:**

```sql
-- Episodes: Master content catalog
CREATE TABLE episodes (
    episode_id TEXT PRIMARY KEY,
    source_feed TEXT NOT NULL,
    title TEXT NOT NULL,
    feed_type TEXT NOT NULL,           -- news/show/business
    duration_seconds INTEGER,
    filepath TEXT,
    image_url TEXT,
    energy_level TEXT,                 -- low/medium/high
    topics TEXT,                       -- JSON array
    freshness_hours INTEGER DEFAULT 168, -- Hours until stale (default 1 week)
    downloaded_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Play History: Track every play for analytics
CREATE TABLE play_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT NOT NULL,
    daypart_id TEXT,
    template_id TEXT,
    segment_name TEXT,
    played_at TIMESTAMP NOT NULL,
    FOREIGN KEY (episode_id) REFERENCES episodes(episode_id)
);

-- Queue: Pending segments (Part 2, etc.)
CREATE TABLE queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT NOT NULL,
    segment_name TEXT NOT NULL,
    segment_number INTEGER NOT NULL,
    start_sec REAL NOT NULL,           -- Virtual timecode (non-destructive)
    end_sec REAL NOT NULL,
    priority INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    played_at TIMESTAMP
);

-- Segment Cache: Normalized audio cache
CREATE TABLE segment_cache (
    cache_key TEXT PRIMARY KEY,        -- Hash of source + params
    source_path TEXT NOT NULL,
    output_path TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Decision Log: Why content was selected/rejected
CREATE TABLE decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    broadcast_id TEXT,
    slot_name TEXT,
    episode_id TEXT,
    action TEXT,                       -- selected/rejected/fallback
    reason TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Eligibility Logic:**
- `check_eligibility(episode_id)` - Query play_history, enforce 48-hour rule
- `get_freshness_score(episode)` - Score based on age vs freshness_hours
- `get_energy_match(episode, daypart)` - Score energy compatibility

#### 2.2 Master Scheduler (`scheduler.py`)

**Daypart Selector:**
- Read `dayparts.json`, return Template ID based on `datetime.now()`
- Support `force_daypart` override from CLI/API

**Template Resolver:**
```python
def resolve_template(template_id: str) -> list[SlotSpec]:
    """
    Input: "sprinter"
    Output: [
        SlotSpec(name="News", type="news", target_duration=300, required=True),
        SlotSpec(name="Business", type="business", target_duration=600),
        SlotSpec(name="Host_Bit", type="ai_host", target_duration=180),
        SlotSpec(name="Feature_Part1", type="show", target_duration=1320),
        ...
    ]
    """
```

**Slot Filling Algorithm:**
1. For each slot in template order
2. Query eligible content (not played in 48hrs, matches type)
3. Score by freshness + energy match
4. Select highest score, log decision
5. If none available, trigger fallback chain

#### 2.3 Intelligent Audio Splitter (`splitter.py`)

**Silence Detection Algorithm:**
```python
def find_split_point(audio_path: str, target_sec: float, window_sec: float = 60) -> float:
    """
    1. Target: Split at target_sec (e.g., 22:00 = 1320s)
    2. Search: Scan [target - window, target + window] for silence
       - Silence = amplitude < -50dB for > 0.5s
    3. Return: Best split point (center of longest silence in window)
    4. Fallback: If no silence found, return target_sec (will apply fade)
    """
```

**Virtual Output (Non-Destructive):**
- Don't create physical part1.mp3/part2.mp3
- Return timecodes: `{"part": 1, "start": 0, "end": 1305.5}`
- Stitcher uses timecodes with ffmpeg `-ss` and `-t` flags

#### 2.4 Gap Fill Logic (`assembler.py`)

**Back-timing Calculation:**
```python
target_duration = 60 * 60  # 3600 seconds
actual_duration = sum(segment.duration for segment in segments)
gap = target_duration - actual_duration

if gap > 120:  # > 2 minutes
    filler = select_filler(gap, daypart.vibe)  # From /assets
    segments.append(filler)
elif gap > 0:  # < 2 minutes
    extend_outro_bed(gap)  # Stretch ambient music
```

**Filler Selection:**
- `/assets/evergreen/` - Timeless clips
- `/assets/music_beds/` - Ambient backgrounds
- Match energy level to current daypart

#### 2.5 Resilience & Fallbacks

**Fallback Chain:**
```python
FALLBACK_CHAIN = [
    "primary_feed",      # Try configured feed
    "backup_feed",       # Try alternate feed
    "cached_recent",     # Use cached content < 24hrs old
    "best_of_archive",   # Use highly-rated historical content
    "emergency_broadcast" # Pre-recorded fallback
]
```

**Health Monitoring:**
- Feed staleness alerts (no new episodes in X days)
- Audio quality validation (bitrate, duration > 0)
- Disk space checks before download

#### 2.6 Segment Caching

**Cache Strategy:**
```python
def get_normalized_segment(source_path: str, start: float, end: float) -> Path:
    cache_key = hash(f"{source_path}:{start}:{end}:{LUFS_TARGET}")

    cached = lookup_cache(cache_key)
    if cached and cached.exists():
        return cached  # Skip normalization

    output = normalize_and_trim(source_path, start, end)
    store_cache(cache_key, output)
    return output
```

#### 2.7 Dry Run Mode

```bash
python3 src/main.py --dry-run
```

- Generates manifest without creating audio
- Shows what *would* play
- Logs all decisions
- Useful for testing schedule changes

#### 2.8 Enhanced Manifest

```json
{
  "broadcast_id": "b_20260206_0800",
  "generated_at": "2026-02-06T08:00:00",
  "daypart": "DAWN",
  "template": "sprinter",
  "total_duration": 3600,
  "segments": [
    {
      "index": 0,
      "slot": "News",
      "name": "Hard News Block",
      "title": "NPR News: 02-06-2026 8AM EST",
      "start_sec": 0,
      "end_sec": 300,
      "source": {"episode_id": "abc123", "feed": "NPR News Now"}
    }
  ],
  "decisions": [
    {"slot": "Feature", "selected": "def456", "reason": "highest freshness (2hrs old)"},
    {"slot": "Feature", "rejected": "ghi789", "reason": "played 18 hours ago"}
  ],
  "gaps_filled": [
    {"start": 3420, "end": 3600, "filler": "ambient_dawn_01.mp3", "reason": "3min gap"}
  ],
  "warnings": [
    "Bloomberg feed returned 404, used cached content"
  ]
}
```

#### 2.9 Output Deliverables

| File | Description |
|------|-------------|
| `radio.db` | SQLite with episodes, play_history, queue, cache, decisions |
| `broadcast_manifest.json` | Full manifest with decisions and warnings |
| `system.log` | Detailed logs with decision reasoning |
| `current_broadcast.mp3` | The playable audio file |

### Phase 3: The Persona (AI)

**Objective:** Give it a voice.

1. **LLM Connector:** Setup interface for Script Generation (Gemini/Claude API).
2. **TTS Connector:** Setup interface for Audio Generation (ElevenLabs/OpenAI).
3. **Context Integration:** Fetch weather/time data and inject into prompts.

### Phase 4: Production (Streaming)

**Objective:** 24/7 autonomous operation.

1. **Looping:** Wrap the engine in a continuous loop that prepares the next hour while the current one plays.
2. **Stream Output:** (Optional) Pipe output to Icecast/Liquidsoap for remote listening.

---

## 5. Directory Structure

```
/radio
├── /config
│   ├── feeds.json          # URLs for News and Podcasts
│   ├── dayparts.json       # Time definitions and Prompt Templates
│   └── api_keys.env        # API Keys (LLM, TTS, Weather)
├── /data
│   ├── radio.db            # SQLite History
│   └── /temp_audio         # Raw downloads
├── /src
│   ├── harvester.py        # RSS Fetching logic
│   ├── scheduler.py        # Clock & Template logic
│   ├── audio_engine.py     # FFmpeg stitching & normalization
│   ├── ai_host.py          # LLM & TTS generation
│   └── main.py             # Orchestrator
└── PROJECT_SPEC.md         # This file
```
