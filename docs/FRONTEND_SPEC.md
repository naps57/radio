# Frontend Specification: Radio Engine Dashboard

**Version:** 2.0
**Status:** Implemented (Phase 3)
**Purpose:** Debug UI for testing and monitoring the Personal Radio Engine

---

## Implementation Status

| Feature | Status | Notes |
|---------|--------|-------|
| Now Playing card | DONE | Title, source, progress bar, album art |
| Clickable Timeline | DONE | Click to jump to segment |
| Segment Type Badges | DONE | Color-coded by type (news/show/ai) |
| Queue Panel | DONE | Shows pending multi-part segments |
| History Panel | DONE | Shows recently played + BLOCKED status |
| System Log | DONE | Auto-scroll, clear button |
| Generate Button | DONE | Triggers new broadcast |
| Skip Segment | DONE | Jumps to next segment |
| Force Daypart | DONE | Dropdown selector |
| Playback Position Save | DONE | Persists across page refresh |
| WebSocket Updates | NOT DONE | Using polling instead |

---

## 1. Overview

The dashboard provides real-time visibility into what the radio engine is doing. It answers three core questions:

1. **What is playing RIGHT NOW?** (segment name, source, elapsed time)
2. **What is the current hour's full schedule?** (timeline of all segments)
3. **What is the system doing?** (logs, fetch status, errors)

---

## 2. Layout

```
┌─────────────────────────────────────────────────────────────────┐
│  🎙️ Personal Radio Engine                    [DRIFT] 22:47:33  │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  NOW PLAYING                                                    │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  ▶  NPR News: 02-06-2026 1AM EST                        │   │
│  │     Source: NPR News Now (news)                         │   │
│  │     ━━━━━━━━━━━━━━━━━━━━━━━●━━━━━━━━━  3:42 / 5:24     │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  THIS HOUR: The Sprinter Template                              │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ [■■■■■] News        00:00-05:00  ← NOW                  │   │
│  │ [░░░░░] Business    05:00-15:00                         │   │
│  │ [░░░░░] AI Host     15:00-18:00                         │   │
│  │ [░░░░░] Newsletter  18:00-30:00                         │   │
│  │ [░░░░░] Headlines   30:00-33:00                         │   │
│  │ [░░░░░] Interview   33:00-55:00                         │   │
│  │ [░░░░░] AI Recap    55:00-60:00                         │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  QUEUE (Next Up)                                                │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  1. Bloomberg Daybreak - Market Open (10:00)            │   │
│  │  2. AI Host Bit - Weather & Intro                       │   │
│  │  3. Acquired #490 - State of AI (Part 1)                │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
├─────────────────────────────────────────────────────────────────┤
│  SYSTEM LOG                                           [Clear]   │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ 22:47:01 [FETCH] NPR News Now - 200 OK                  │   │
│  │ 22:47:03 [DOWNLOAD] NPR News: 02-06-2026 1AM EST        │   │
│  │ 22:47:05 [NORMALIZE] -14 LUFS applied                   │   │
│  │ 22:47:08 [STITCH] Segment 1/7 added                     │   │
│  │ 22:45:00 [DAYPART] Switched to DRIFT                    │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  [▶ Play] [⏸ Pause] [⏭ Skip Segment] [🔄 Regenerate Hour]      │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## 3. Components

### 3.1 Header Bar
| Element | Description |
|---------|-------------|
| Title | "Personal Radio Engine" |
| Daypart Badge | Current daypart name with color coding |
| Clock | Real-time HH:MM:SS, updates every second |

**Daypart Colors:**
- DAWN: Orange `#ff9500`
- FOCUS: Blue `#007aff`
- PULSE: Green `#34c759`
- STORY: Purple `#af52de`
- WRAP: Red `#ff3b30`
- DRIFT: Indigo `#5856d6`

### 3.2 Now Playing Card
| Field | Source |
|-------|--------|
| Track Title | Episode title from RSS |
| Source | Feed name + type badge (news/show/business) |
| Progress Bar | Current position / total duration |
| Elapsed/Remaining | MM:SS format |

**Interactions:**
- Click progress bar to seek
- Play/Pause button
- Volume slider

### 3.3 Hour Timeline
Visual representation of the current hour's template schedule.

| Field | Description |
|-------|-------------|
| Segment Name | From template definition |
| Time Range | Start-End within the hour (MM:SS) |
| Status | `playing` / `upcoming` / `completed` |
| Progress | Fill percentage for current segment |

**Visual States:**
- Completed: Solid filled, muted color
- Playing: Solid filled, bright color + pulse animation
- Upcoming: Outline only

### 3.4 Queue Panel
Shows the next 3-5 content items that will play.

| Field | Description |
|-------|-------------|
| Position | 1, 2, 3... |
| Title | Episode/segment title |
| Type | Icon: 📰 News, 🎙️ Interview, 🤖 AI Host, 📊 Business |
| Duration | Estimated length |

### 3.5 System Log
Scrolling log of system events for debugging.

**Log Levels:**
- `[FETCH]` - RSS feed requests
- `[DOWNLOAD]` - Audio file downloads
- `[NORMALIZE]` - LUFS processing
- `[STITCH]` - Audio concatenation
- `[DAYPART]` - Schedule transitions
- `[ERROR]` - Failures (red highlight)
- `[SKIP]` - Cache hits

**Features:**
- Auto-scroll to bottom
- Clear button
- Filter by log level
- Timestamp for each entry

### 3.6 Control Bar
| Button | Action |
|--------|--------|
| Play/Pause | Toggle playback |
| Skip Segment | Jump to next segment in timeline |
| Regenerate Hour | Re-fetch content and rebuild current hour |
| Force Daypart | Dropdown to manually switch daypart (debug) |

---

## 4. Data Requirements

### 4.1 Backend API Endpoints

```
GET  /api/status
Returns current playback state, position, and active segment.

{
  "playing": true,
  "current_segment": {
    "index": 0,
    "name": "Hard News Block",
    "type": "news",
    "title": "NPR News: 02-06-2026 1AM EST",
    "source_feed": "NPR News Now",
    "start_time": 0,
    "end_time": 324,
    "position": 222
  },
  "daypart": {
    "id": "06",
    "name": "DRIFT",
    "template": "synthesis"
  },
  "hour_progress": 0.12
}

GET  /api/schedule
Returns the full hour schedule with all segments.

{
  "template": "sprinter",
  "segments": [
    {
      "index": 0,
      "name": "Hard News Block",
      "type": "news",
      "start_min": 0,
      "end_min": 5,
      "status": "playing",
      "content": {
        "title": "NPR News...",
        "duration": 324
      }
    },
    ...
  ]
}

GET  /api/queue
Returns upcoming content items.

{
  "items": [
    { "title": "Bloomberg Daybreak", "type": "business", "duration": 600 },
    { "title": "AI Host Bit", "type": "ai_host", "duration": 180 },
    ...
  ]
}

GET  /api/logs?limit=50
Returns recent system log entries.

{
  "logs": [
    { "timestamp": "22:47:01", "level": "FETCH", "message": "NPR News Now - 200 OK" },
    ...
  ]
}

POST /api/control/play
POST /api/control/pause
POST /api/control/skip
POST /api/regenerate
POST /api/daypart/force  { "daypart": "DAWN" }
```

### 4.2 WebSocket (Optional Enhancement)
For real-time updates without polling:

```
WS /ws/status
Pushes updates for:
- Playback position (every 1s)
- Segment transitions
- Log entries
- Daypart changes
```

---

## 5. Broadcast Manifest

To enable segment-level tracking, the audio engine should output a **manifest file** alongside each broadcast:

```json
// output/broadcast_manifest.json
{
  "generated_at": "2026-02-06T22:47:00Z",
  "template": "sprinter",
  "daypart": "DRIFT",
  "total_duration": 1642.2,
  "segments": [
    {
      "index": 0,
      "name": "Hard News Block",
      "type": "news",
      "source": {
        "feed": "NPR News Now",
        "title": "NPR News: 02-06-2026 1AM EST",
        "guid": "10c565673adb"
      },
      "start_sec": 0,
      "end_sec": 323.7,
      "normalized": true
    },
    {
      "index": 1,
      "name": "Feature Interview Part 1",
      "type": "show_segment",
      "source": {
        "feed": "Acquired",
        "title": "#490 – State of AI in 2026",
        "guid": "5defa60fb734"
      },
      "start_sec": 322.2,
      "end_sec": 1642.2,
      "normalized": true
    }
  ]
}
```

The frontend reads this manifest to display segment boundaries on the timeline.

---

## 6. Implementation Priority

### Phase 1 (MVP Debug UI)
1. Now Playing card with title + progress
2. Hour timeline visualization
3. Basic system log
4. Play/Pause/Regenerate controls
5. Manifest generation in audio engine

### Phase 2 (Enhanced)
1. Queue panel
2. Skip segment functionality
3. Force daypart selector
4. Log filtering
5. WebSocket for real-time updates

### Phase 3 (Polish)
1. Daypart color theming
2. Segment transition animations
3. Mobile responsive layout
4. Keyboard shortcuts (space=play/pause, n=next)
5. Audio visualizer waveform

---

## 7. Tech Stack

| Layer | Choice | Rationale |
|-------|--------|-----------|
| Backend | Flask (existing) | Already in place |
| Frontend | Vanilla JS + CSS | No build step, fast iteration |
| Real-time | Polling (1s) → WebSocket | Start simple, upgrade later |
| State | Server-side | Single source of truth |

---

## 8. Open Questions

1. **Streaming vs File Playback**: Currently generates a single MP3. Should we switch to streaming segments individually for better segment tracking?

2. **Persistence**: Should logs persist across restarts? (SQLite `logs` table?)

3. **Multi-listener**: Is this single-user only, or should it support multiple browser tabs/devices?

---

## Appendix: Mockup Colors

```css
:root {
  --bg-primary: #1a1a2e;
  --bg-secondary: #16213e;
  --bg-card: rgba(255,255,255,0.05);
  --border: rgba(255,255,255,0.1);
  --text-primary: #eee;
  --text-secondary: #888;
  --accent: #00d4ff;

  --dawn: #ff9500;
  --focus: #007aff;
  --pulse: #34c759;
  --story: #af52de;
  --wrap: #ff3b30;
  --drift: #5856d6;
}
```
