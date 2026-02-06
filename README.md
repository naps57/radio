# Personal Radio Engine

A 24/7 autonomous radio station that stitches together news, podcasts, and AI-generated host segments based on time of day.

## Quick Start

```bash
cd src

# Generate a broadcast (uses current time to pick daypart)
python3 main.py

# Force a specific daypart
python3 main.py --daypart DAWN

# Test without AI API calls
python3 main.py --dry-run

# Skip AI segments entirely
python3 main.py --skip-ai

# Check system status
python3 main.py --status

# Launch dashboard
python3 server.py
# Open http://localhost:5050
```

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│                        MAIN.PY                              │
│                   (Orchestrator)                            │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐ │
│  │ SCHEDULER   │  │ TEMPLATES   │  │ DATABASE            │ │
│  │             │  │             │  │                     │ │
│  │ • Dayparts  │  │ • Sprinter  │  │ • Episode history   │ │
│  │ • Time logic│  │ • Monolith  │  │ • Queue management  │ │
│  │             │  │ • Synthesis │  │ • 48-hour no-repeat │ │
│  └─────────────┘  └─────────────┘  └─────────────────────┘ │
│                                                             │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐ │
│  │ HARVESTER   │  │ AI_HOST     │  │ AUDIO_ENGINE        │ │
│  │             │  │             │  │                     │ │
│  │ • RSS feeds │  │ • Gemini    │  │ • FFmpeg normalize  │ │
│  │ • Download  │  │ • edge-tts  │  │ • Crossfade stitch  │ │
│  │ • Validate  │  │ • Context   │  │ • Silence split     │ │
│  └─────────────┘  └─────────────┘  └─────────────────────┘ │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

---

## Modules

### `main.py` - Orchestrator
The main entry point. Coordinates all other modules.

**Key functions:**
- `generate_broadcast()` - Creates a complete broadcast
- `process_slot()` - Fills a template slot with content
- `process_news_segment()` - Fetches news from RSS
- `process_show_segment()` - Fetches/splits podcasts

**CLI flags:**
| Flag | Description |
|------|-------------|
| `--daypart DAWN` | Force a specific daypart |
| `--dry-run` | Use fallback scripts (no LLM API) |
| `--skip-ai` | Skip AI segments entirely |
| `--status` | Show system status |

---

### `scheduler.py` - Time Logic
Determines which daypart and template to use based on current time.

**6 Dayparts:**
| Daypart | Hours | Template | Vibe |
|---------|-------|----------|------|
| DAWN | 06-09 | Sprinter | Urgent, high-energy |
| FOCUS | 09-12 | Monolith | Deep work, minimal |
| PULSE | 12-14 | Sprinter | Casual, discovery |
| STORY | 14-18 | Monolith | Narrative, sophisticated |
| WRAP | 18-22 | Synthesis | Analytical, opinionated |
| DRIFT | 22-06 | Synthesis | Ambient, slow, calming |

---

### `templates.py` - Broadcast Templates
Defines segment slots for each template type.

**Template: Sprinter (7 slots)**
```
[00-05] Hard News Block          (news)
[05-15] Business Short           (business)
[15-18] AI Host Bit              (ai_host)
[18-30] Newsletter Audio         (newsletter) - SKIP
[30-33] Headlines Refresh        (news)
[33-55] Feature Interview Part 1 (show_segment)
[55-60] AI Recap                 (ai_recap)
```

**Template: Monolith (4 slots)**
```
[00-01] AI Billboard             (ai_billboard)
[01-06] Hard News Block          (news)
[06-55] The Deep Dive            (deep_dive)
[55-60] AI Synthesis             (ai_synthesis)
```

**Template: Synthesis (4 slots)**
```
[00-10] The Daily Wrap           (ai_wrap)
[10-45] Roundtable/Banter        (roundtable)
[45-55] Evergreen Clip           (evergreen) - SKIP
[55-60] Sign-off                 (signoff)
```

---

### `harvester.py` - Content Fetcher
Downloads audio from RSS feeds.

**Configured feeds** (in `config/feeds.json`):
- **News:** NPR News Now, BBC World Service
- **Business:** Bloomberg Daybreak
- **Shows:** Lex Fridman, Acquired, All-In Podcast

**Features:**
- User-Agent headers for reliable fetching
- File validation (size > 1MB, ffprobe check)
- Caching to avoid re-downloads

---

### `splitter.py` - Intelligent Audio Splitting
Finds natural break points in long podcasts using silence detection.

**How it works:**
1. FFmpeg `silencedetect` filter finds silent moments
2. Searches ±60 seconds around target split point
3. Picks silence closest to target, preferring longer silences
4. Falls back to fixed split with fade-out if no silence found

**Example:**
```
280-minute podcast, target 22 minutes:
→ Finds silence at 22:16 (0.69s silence)
→ Splits there, queues remaining 257 minutes as Parts 2-13
```

---

### `audio_engine.py` - Audio Processing
Handles normalization, crossfades, and stitching.

**Features:**
- LUFS normalization to -14 (broadcast standard)
- 1.5-second crossfade transitions
- Duration-based timeouts for long files
- Manifest generation with segment metadata

---

### `ai_host.py` - AI Segment Generator
Creates AI host segments (scripts + voice).

**Pipeline:**
```
Context → Gemini Flash → Script → edge-tts → Audio
```

**Context includes:**
- Current time, day of week
- Weather (from Open-Meteo API)
- Previous/next segment titles
- Daypart vibe

**Voice selection by daypart:**
| Daypart | Voice | Rate |
|---------|-------|------|
| DAWN | EricNeural | +10% faster |
| FOCUS | GuyNeural | normal |
| DRIFT | AriaNeural | -10% slower |

---

### `context_manager.py` - Environmental Context
Gathers context for AI script generation.

**Data sources:**
- **Time:** Hour, day of week, greeting ("Good morning" vs "Still burning the midnight oil")
- **Weather:** Open-Meteo API (free, no key needed)
- **Location:** Configurable (default: Stanford)

---

### `script_generator.py` - LLM Integration
Generates radio scripts using Gemini Flash.

**6 distinct prompts by daypart:**
- DAWN: "Energetic, concise, punchy"
- FOCUS: "Calm, measured, authority"
- DRIFT: "Lower register, pauses, contemplative"

**Segment types:**
- `billboard` - Show opener
- `bridge` - Transition between segments
- `outro` - Show closer
- `recap` - Segment summary

---

### `tts_engine.py` - Text-to-Speech
Converts scripts to audio using edge-tts (free Microsoft Neural Voices).

**Features:**
- Voice selection by segment type and daypart
- Rate adjustment (faster for morning, slower for night)
- Caching to avoid regenerating identical scripts
- SSML support for pauses/emphasis

---

### `database.py` - State Management
SQLite database for tracking history and queue.

**Tables:**
- `episodes` - Play history with timestamps
- `queue` - Pending podcast segments
- `segment_cache` - Cached split segments
- `decisions` - Scheduling decision log

**Key rules:**
- 48-hour no-repeat for shows (news exempt)
- Queue priority for multi-part continuations
- Automatic cleanup of old queue items

---

### `server.py` - Dashboard
Flask web server for monitoring and control.

**URL:** http://localhost:5050

**Features:**
- Now Playing with album art
- Clickable timeline (jump to segment)
- Queue panel (pending segments)
- History panel (with BLOCKED indicator)
- System logs
- Generate/Skip/Force Daypart controls

**API Endpoints:**
| Endpoint | Description |
|----------|-------------|
| `/api/manifest` | Current broadcast info |
| `/api/daypart` | Current daypart |
| `/api/queue` | Pending queue items |
| `/api/history` | Recent play history |
| `/api/health` | Feed status check |
| `/api/stats` | Database statistics |
| `/api/stream/status` | Live stream status |
| `/api/stream/push` | Push broadcast to stream |
| `/generate` | Trigger new broadcast |

---

## Live Streaming

The radio engine includes HLS streaming support for listeners.

### Quick Start

```bash
cd src

# Start the dashboard (port 5050)
python3 server.py &

# Start the streaming daemon (port 8080)
python3 streamer.py --port 8080 &

# Open dashboard
open http://localhost:5050

# Listen to stream
open http://localhost:8080/stream.m3u8
```

### Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                      STREAMING SYSTEM                           │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   DASHBOARD (5050)              STREAM (8080)                   │
│   ┌─────────────────┐           ┌─────────────────┐            │
│   │ • Control panel │           │ • HLS segments  │            │
│   │ • Generate      │           │ • For listeners │            │
│   │ • Push to Stream│──────────▶│ • VLC/Safari    │            │
│   │ • Preview       │           │                 │            │
│   └─────────────────┘           └─────────────────┘            │
│            │                             ▲                      │
│            ▼                             │                      │
│   ┌─────────────────────────────────────────────────┐          │
│   │              OUTPUT FILES                        │          │
│   │  output/broadcast_test.mp3  ← Generated audio   │          │
│   │  output/manifest.json       ← Segment metadata  │          │
│   │  stream/stream.m3u8         ← HLS playlist      │          │
│   │  stream/segment_*.ts        ← HLS segments      │          │
│   └─────────────────────────────────────────────────┘          │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Workflow

1. **Generate** - Click "Generate Broadcast" in dashboard
2. **Preview** - Use dashboard player to review content
3. **Push** - Click "Push to Stream" to make it live
4. **Listen** - Stream available at `http://localhost:8080/stream.m3u8`

### `streamer.py` - Streaming Daemon

Manages continuous HLS streaming with automatic content rotation.

**Features:**
- HTTP server for HLS segment delivery
- Converts MP3 broadcasts to HLS format
- Auto-generates new broadcasts when current one ends
- Runs continuously in background

**CLI flags:**
| Flag | Description |
|------|-------------|
| `--port 8080` | HTTP server port (default: 8080) |
| `--generate-first` | Generate new broadcast before starting |

**How it works:**
```
┌─────────────────────────────────┐
│  1. Start HTTP server           │
│           ↓                     │
│  2. Convert broadcast to HLS    │
│           ↓                     │
│  3. Wait for broadcast duration │
│           ↓                     │
│  4. Generate new broadcast      │
│           ↓                     │
│  5. Loop back to step 2         │
└─────────────────────────────────┘
```

### Dashboard Controls

| Button | Action |
|--------|--------|
| 🔄 Generate Broadcast | Creates new content based on current daypart |
| 📡 Push to Stream | Converts current broadcast to HLS and updates live stream |
| ⏭ Skip Segment | Jumps to next segment in dashboard player |
| Force Daypart | Generates broadcast for specific daypart |

### Listening to the Stream

**Safari (native HLS support):**
```bash
open http://localhost:8080/stream.m3u8
```

**VLC:**
```bash
open -a VLC http://localhost:8080/stream.m3u8
```

**Command line:**
```bash
ffplay http://localhost:8080/stream.m3u8
```

### Stream Status API

```bash
curl http://localhost:5050/api/stream/status
```

Response:
```json
{
  "streaming": true,
  "stream_available": true,
  "stream_url": "http://localhost:8080/stream.m3u8",
  "http_server": true,
  "ffmpeg_active": false,
  "stream_age_sec": 45
}
```

---

## Configuration

### `config/feeds.json`
RSS feed URLs for news, business, and shows.

### `config/dayparts.json`
Daypart definitions with time ranges, templates, and AI persona prompts.

### `config/ai_config.json`
```json
{
  "llm": {
    "provider": "gemini",
    "model": "gemini-2.5-flash"
  },
  "tts": {
    "voices": {
      "news": "en-US-ChristopherNeural",
      "host": "en-US-EricNeural",
      "night": "en-US-AriaNeural"
    }
  },
  "location": {
    "lat": 37.4241,
    "lon": -122.1661,
    "name": "Stanford"
  }
}
```

### `config/api_keys.env`
```
GEMINI_API_KEY=your_key_here
```

---

## Output Files

| Path | Description |
|------|-------------|
| `output/broadcast_test.mp3` | Generated broadcast audio |
| `output/broadcast_manifest.json` | Segment metadata |
| `stream/stream.m3u8` | HLS playlist for live streaming |
| `stream/segment_*.ts` | HLS audio segments |
| `data/radio.db` | SQLite database |
| `data/downloads/` | Downloaded podcast files |
| `data/temp_audio/` | Split segments |
| `data/tts_cache/` | Cached TTS audio |
| `data/system.log` | Persistent log file |

---

## Dependencies

```bash
pip install flask requests feedparser google-generativeai edge-tts
brew install ffmpeg
```

---

## Docker Deployment

Run the radio engine in Docker for production use.

### Quick Start

```bash
# Set your API key
export GEMINI_API_KEY=your_key_here

# Build and run
docker compose up --build

# Dashboard: http://localhost:5050
# Stream: http://localhost:8080/stream.m3u8
```

### With Icecast (Production)

For multiple listeners and robust streaming:

```bash
# Start with Icecast server
docker compose --profile production up --build

# Icecast admin: http://localhost:8000/admin
# Stream: http://localhost:8000/radio
```

### Docker Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    DOCKER COMPOSE                           │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌─────────────────────────────────────────────────────┐   │
│  │  radio (Python container)                           │   │
│  │  ├── server.py (Dashboard :5050)                    │   │
│  │  ├── streamer.py (HLS :8080)                        │   │
│  │  └── FFmpeg (audio processing)                      │   │
│  └─────────────────────────────────────────────────────┘   │
│                           │                                 │
│                           ▼                                 │
│  ┌─────────────────────────────────────────────────────┐   │
│  │  icecast (optional, --profile production)           │   │
│  │  └── Streaming server :8000                         │   │
│  └─────────────────────────────────────────────────────┘   │
│                                                             │
│  Volumes:                                                   │
│  ├── ./data     → /app/data     (downloads, cache, db)     │
│  ├── ./output   → /app/output   (broadcasts)               │
│  ├── ./stream   → /app/stream   (HLS segments)             │
│  └── ./config   → /app/config   (configuration)            │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### Docker Commands

```bash
# Build the image
docker compose build

# Run in foreground
docker compose up

# Run in background
docker compose up -d

# View logs
docker compose logs -f radio

# Stop
docker compose down

# Rebuild after code changes
docker compose up --build
```

### Environment Variables

| Variable | Description |
|----------|-------------|
| `GEMINI_API_KEY` | Google Gemini API key for AI host segments |

Create a `.env` file for convenience:
```bash
echo "GEMINI_API_KEY=your_key_here" > .env
```

---

## Testing Checklist

### Phase 1: Audio Pipeline
- [ ] `python3 harvester.py` - Fetches news/shows
- [ ] `python3 audio_engine.py` - Shows manifest info
- [ ] `python3 splitter.py <audio_file>` - Tests silence detection

### Phase 2: Scheduling
- [ ] `python3 scheduler.py` - Shows current daypart
- [ ] `python3 templates.py` - Shows template slots
- [ ] `python3 database.py` - Shows DB stats
- [ ] `python3 main.py --status` - Full system status

### Phase 3: AI Host
- [ ] `python3 context_manager.py` - Tests weather/time
- [ ] `python3 script_generator.py` - Tests script generation
- [ ] `python3 tts_engine.py` - Tests voice synthesis
- [ ] `python3 ai_host.py` - Tests full AI pipeline

### Frontend
- [ ] Dashboard loads at http://localhost:5050
- [ ] Timeline shows segments with type badges
- [ ] Clicking segments jumps playback
- [ ] Queue/History panels update
- [ ] Generate button works
- [ ] Force Daypart dropdown works

### Streaming
- [ ] `python3 streamer.py --port 8080` - Starts streaming daemon
- [ ] Stream accessible at http://localhost:8080/stream.m3u8
- [ ] Dashboard shows LIVE indicator when streaming
- [ ] "Push to Stream" button updates live stream
- [ ] Stream plays in Safari/VLC
- [ ] Auto-regeneration works (new broadcast after current ends)

### Docker
- [ ] `docker compose build` - Builds successfully
- [ ] `docker compose up` - Containers start
- [ ] Dashboard accessible at http://localhost:5050
- [ ] Stream accessible at http://localhost:8080/stream.m3u8
- [ ] `docker compose --profile production up` - Icecast starts
- [ ] Icecast stream at http://localhost:8000/radio
