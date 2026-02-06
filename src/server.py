#!/usr/bin/env python3
"""
Personal Radio Engine - Dashboard Server
Full debug UI for testing and monitoring.
"""

import sys
import json
import threading
import functools
from pathlib import Path
from datetime import datetime, timedelta
from flask import Flask, render_template_string, send_file, jsonify, request, Response

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from harvester import get_latest_news, get_latest_show, download_episode, load_feeds, fetch_feed
from audio_engine import stitch_broadcast, get_duration_seconds, load_manifest
from logger import logger
from state import load_state, save_state, set_broadcast, set_playback_position, set_daypart_override
from database import init_database, get_stats, get_recent_episodes, get_queue_length, get_pending_queue
from scheduler import get_schedule_context, format_schedule_status
from main import generate_broadcast as main_generate_broadcast
from config import get_config
from health import get_health_status, health_to_dict

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
OUTPUT_DIR = PROJECT_ROOT / "output"

app = Flask(__name__)

# Generation lock to prevent concurrent builds
generation_lock = threading.Lock()
is_generating = False


def check_auth(username: str, password: str) -> bool:
    """Check if username/password combination is valid."""
    config = get_config()
    return username == config.dashboard_username and password == config.dashboard_password


def requires_auth(f):
    """Decorator that requires HTTP Basic Auth if configured."""
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        config = get_config()
        # Skip auth if not configured
        if not config.has_auth:
            return f(*args, **kwargs)

        auth = request.authorization
        if not auth or not check_auth(auth.username, auth.password):
            return Response(
                'Authentication required',
                401,
                {'WWW-Authenticate': 'Basic realm="Radio Dashboard"'}
            )
        return f(*args, **kwargs)
    return decorated


def load_dayparts():
    with open(CONFIG_DIR / "dayparts.json") as f:
        return json.load(f)


def get_current_daypart():
    config = load_dayparts()
    now = datetime.now()
    current_time = now.strftime("%H:%M")

    for dp in config["dayparts"]:
        start = dp["start"]
        end = dp["end"]
        if start > end:
            if current_time >= start or current_time < end:
                return dp
        else:
            if start <= current_time < end:
                return dp
    return config["dayparts"][0]


def get_daypart_by_name(name: str):
    config = load_dayparts()
    for dp in config["dayparts"]:
        if dp["name"] == name:
            return dp
    return None


DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Radio Engine Dashboard</title>
    <style>
        :root {
            --bg-primary: #0f0f1a;
            --bg-secondary: #1a1a2e;
            --bg-card: rgba(255,255,255,0.03);
            --border: rgba(255,255,255,0.08);
            --text-primary: #eee;
            --text-secondary: #888;
            --text-muted: #555;
            --accent: #00d4ff;
            --dawn: #ff9500;
            --focus: #007aff;
            --pulse: #34c759;
            --story: #af52de;
            --wrap: #ff3b30;
            --drift: #5856d6;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Text', sans-serif;
            background: var(--bg-primary);
            color: var(--text-primary);
            min-height: 100vh;
            line-height: 1.5;
        }
        .container {
            max-width: 900px;
            margin: 0 auto;
            padding: 24px;
        }

        /* Header */
        .header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 24px;
            padding-bottom: 16px;
            border-bottom: 1px solid var(--border);
        }
        .header h1 {
            font-size: 1.5rem;
            font-weight: 600;
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .header-right {
            display: flex;
            align-items: center;
            gap: 16px;
        }
        .daypart-badge {
            padding: 6px 14px;
            border-radius: 20px;
            font-weight: 600;
            font-size: 0.85rem;
        }
        .daypart-DAWN { background: var(--dawn); color: #000; }
        .daypart-FOCUS { background: var(--focus); color: #fff; }
        .daypart-PULSE { background: var(--pulse); color: #000; }
        .daypart-STORY { background: var(--story); color: #fff; }
        .daypart-WRAP { background: var(--wrap); color: #fff; }
        .daypart-DRIFT { background: var(--drift); color: #fff; }
        .clock {
            font-size: 1.5rem;
            font-weight: 300;
            font-variant-numeric: tabular-nums;
            color: var(--text-secondary);
        }

        /* Cards */
        .card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 16px;
        }
        .card-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 16px;
        }
        .card-title {
            font-size: 0.75rem;
            text-transform: uppercase;
            letter-spacing: 0.1em;
            color: var(--text-secondary);
        }

        /* Now Playing */
        .now-playing {
            display: flex;
            align-items: center;
            gap: 16px;
        }
        .play-btn {
            width: 56px;
            height: 56px;
            border-radius: 50%;
            background: var(--accent);
            border: none;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: transform 0.2s;
        }
        .play-btn:hover { transform: scale(1.05); }
        .play-btn svg { fill: #000; width: 24px; height: 24px; }
        .track-info { flex: 1; }
        .track-title {
            font-size: 1.1rem;
            font-weight: 600;
            margin-bottom: 4px;
        }
        .track-source {
            font-size: 0.85rem;
            color: var(--text-secondary);
        }
        .type-badge {
            display: inline-block;
            padding: 2px 8px;
            border-radius: 4px;
            font-size: 0.7rem;
            text-transform: uppercase;
            margin-left: 8px;
        }
        .type-news { background: rgba(255,59,48,0.2); color: #ff6b6b; }
        .type-show, .type-show_segment { background: rgba(0,212,255,0.2); color: var(--accent); }
        .type-business { background: rgba(52,199,89,0.2); color: #34c759; }
        .type-ai_host { background: rgba(175,82,222,0.2); color: #af52de; }

        /* Progress */
        .progress-container {
            margin-top: 16px;
        }
        .progress-bar {
            height: 6px;
            background: var(--border);
            border-radius: 3px;
            overflow: hidden;
            cursor: pointer;
        }
        .progress-fill {
            height: 100%;
            background: var(--accent);
            border-radius: 3px;
            transition: width 0.3s;
        }
        .progress-times {
            display: flex;
            justify-content: space-between;
            margin-top: 8px;
            font-size: 0.8rem;
            color: var(--text-secondary);
            font-variant-numeric: tabular-nums;
        }

        /* Timeline */
        .timeline {
            display: flex;
            flex-direction: column;
            gap: 4px;
        }
        .timeline-segment {
            display: flex;
            align-items: center;
            padding: 10px 12px;
            border-radius: 8px;
            background: var(--bg-secondary);
            transition: background 0.2s;
            cursor: pointer;
        }
        .timeline-segment:hover {
            background: rgba(255, 255, 255, 0.08);
        }
        .timeline-segment.active {
            background: rgba(0, 212, 255, 0.1);
            border-left: 3px solid var(--accent);
        }
        .timeline-segment.active:hover {
            background: rgba(0, 212, 255, 0.15);
        }
        .timeline-segment.completed {
            opacity: 0.5;
        }
        .timeline-segment.completed:hover {
            opacity: 0.7;
        }
        /* Segment type colors */
        .timeline-segment.type-news {
            border-left: 3px solid var(--focus);
        }
        .timeline-segment.type-show, .timeline-segment.type-show_segment {
            border-left: 3px solid var(--story);
        }
        .timeline-segment.type-business {
            border-left: 3px solid var(--pulse);
        }
        .timeline-segment.type-gap_filler {
            border-left: 3px solid var(--dawn);
            background: rgba(255, 149, 0, 0.1);
        }
        .timeline-segment.type-ai_host {
            border-left: 3px solid var(--accent);
            background: rgba(0, 212, 255, 0.05);
        }
        .segment-type-badge {
            font-size: 0.65rem;
            padding: 2px 6px;
            border-radius: 4px;
            margin-right: 8px;
            text-transform: uppercase;
            font-weight: 600;
        }
        .badge-news { background: var(--focus); color: #fff; }
        .badge-show { background: var(--story); color: #fff; }
        .badge-show_segment { background: var(--story); color: #fff; }
        .badge-business { background: var(--pulse); color: #000; }
        .badge-gap_filler { background: var(--dawn); color: #000; }
        .badge-ai_host { background: var(--accent); color: #000; }
        .segment-progress {
            width: 40px;
            height: 4px;
            background: var(--border);
            border-radius: 2px;
            margin-right: 12px;
            overflow: hidden;
        }
        .segment-progress-fill {
            height: 100%;
            background: var(--accent);
        }
        .segment-name {
            flex: 1;
            font-size: 0.9rem;
        }
        .segment-time {
            font-size: 0.8rem;
            color: var(--text-muted);
            font-variant-numeric: tabular-nums;
        }
        .segment-indicator {
            margin-left: 8px;
            font-size: 0.7rem;
            color: var(--accent);
        }

        /* Logs */
        .log-container {
            max-height: 200px;
            overflow-y: auto;
            font-family: 'SF Mono', Monaco, monospace;
            font-size: 0.8rem;
        }
        .log-entry {
            display: flex;
            gap: 8px;
            padding: 4px 0;
            border-bottom: 1px solid var(--border);
        }
        .log-time { color: var(--text-muted); min-width: 65px; }
        .log-level {
            min-width: 80px;
            font-weight: 600;
        }
        .log-level.FETCH { color: #007aff; }
        .log-level.DOWNLOAD { color: #34c759; }
        .log-level.NORMALIZE { color: #ff9500; }
        .log-level.STITCH { color: #af52de; }
        .log-level.DAYPART { color: #00d4ff; }
        .log-level.ERROR { color: #ff3b30; }
        .log-level.INFO { color: var(--text-secondary); }
        .log-level.PLAY { color: #34c759; }
        .log-level.SKIP { color: #ff9500; }
        .log-message { color: var(--text-primary); }

        /* Controls */
        .controls {
            display: flex;
            gap: 12px;
            flex-wrap: wrap;
        }
        .btn {
            padding: 10px 20px;
            border-radius: 8px;
            border: none;
            font-size: 0.9rem;
            font-weight: 500;
            cursor: pointer;
            transition: all 0.2s;
            display: flex;
            align-items: center;
            gap: 6px;
        }
        .btn-primary {
            background: var(--accent);
            color: #000;
        }
        .btn-primary:hover { filter: brightness(1.1); }
        .btn-secondary {
            background: var(--bg-secondary);
            color: var(--text-primary);
            border: 1px solid var(--border);
        }
        .btn-secondary:hover { background: rgba(255,255,255,0.1); }
        .btn:disabled {
            opacity: 0.5;
            cursor: not-allowed;
        }
        select {
            padding: 10px 16px;
            border-radius: 8px;
            border: 1px solid var(--border);
            background: var(--bg-secondary);
            color: var(--text-primary);
            font-size: 0.9rem;
            cursor: pointer;
        }

        /* Status */
        .status-bar {
            padding: 12px 16px;
            border-radius: 8px;
            margin-bottom: 16px;
            font-size: 0.9rem;
            display: none;
        }
        .status-bar.visible { display: block; }
        .status-bar.loading {
            background: rgba(255, 200, 0, 0.1);
            border: 1px solid rgba(255, 200, 0, 0.3);
            color: #ffc800;
        }
        .status-bar.success {
            background: rgba(52, 199, 89, 0.1);
            border: 1px solid rgba(52, 199, 89, 0.3);
            color: #34c759;
        }
        .status-bar.error {
            background: rgba(255, 59, 48, 0.1);
            border: 1px solid rgba(255, 59, 48, 0.3);
            color: #ff3b30;
        }

        /* Audio element (hidden, we use custom controls) */
        audio { display: none; }

        /* Streaming status */
        .stream-status {
            display: flex;
            align-items: center;
            gap: 8px;
            padding: 6px 12px;
            border-radius: 20px;
            font-size: 0.8rem;
            font-weight: 500;
            background: var(--bg-secondary);
            border: 1px solid var(--border);
        }
        .stream-status.live {
            background: rgba(255, 59, 48, 0.15);
            border-color: rgba(255, 59, 48, 0.4);
            color: #ff6b6b;
        }
        .stream-status.live .stream-dot {
            background: #ff3b30;
            animation: pulse 1.5s infinite;
        }
        .stream-status.offline {
            color: var(--text-muted);
        }
        .stream-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: var(--text-muted);
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.6; transform: scale(1.2); }
        }
        .stream-url {
            font-family: 'SF Mono', Monaco, monospace;
            font-size: 0.75rem;
            color: var(--text-secondary);
            cursor: pointer;
            padding: 4px 8px;
            background: var(--bg-secondary);
            border-radius: 4px;
            border: 1px solid var(--border);
        }
        .stream-url:hover {
            background: rgba(255,255,255,0.1);
        }

        /* Empty state */
        .empty-state {
            text-align: center;
            padding: 40px;
            color: var(--text-secondary);
        }
        .empty-state .icon { font-size: 3rem; margin-bottom: 16px; }
    </style>
</head>
<body>
    <div class="container">
        <!-- Header -->
        <div class="header">
            <h1>🎙️ Radio Engine</h1>
            <div class="header-right">
                <div class="stream-status offline" id="stream-status">
                    <span class="stream-dot"></span>
                    <span id="stream-label">Offline</span>
                </div>
                <span class="daypart-badge daypart-{{ daypart.name }}" id="daypart-badge">{{ daypart.name }}</span>
                <span class="clock" id="clock">--:--:--</span>
            </div>
        </div>

        <!-- Status Bar -->
        <div class="status-bar" id="status-bar"></div>

        <!-- Now Playing -->
        <div class="card">
            <div class="card-header">
                <span class="card-title">Now Playing</span>
                <span id="template-name" style="font-size: 0.85rem; color: var(--text-secondary);">
                    {% if manifest %}{{ manifest.template | title }} Template{% endif %}
                </span>
            </div>

            {% if manifest and manifest.segments %}
            <div class="now-playing">
                <div class="album-art" id="album-art" style="width: 64px; height: 64px; border-radius: 8px; background: var(--bg-secondary); overflow: hidden; flex-shrink: 0;">
                    {% if manifest.segments[0].image_url %}
                    <img src="{{ manifest.segments[0].image_url }}" style="width: 100%; height: 100%; object-fit: cover;" alt="">
                    {% else %}
                    <div style="width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; font-size: 1.5rem;">🎙️</div>
                    {% endif %}
                </div>
                <button class="play-btn" id="play-btn" onclick="togglePlay()">
                    <svg id="play-icon" viewBox="0 0 24 24"><polygon points="5,3 19,12 5,21"/></svg>
                    <svg id="pause-icon" style="display:none" viewBox="0 0 24 24">
                        <rect x="6" y="4" width="4" height="16"/>
                        <rect x="14" y="4" width="4" height="16"/>
                    </svg>
                </button>
                <div class="track-info">
                    <div class="track-title" id="track-title">{{ manifest.segments[0].title[:60] }}</div>
                    <div class="track-source">
                        <span id="track-source">{{ manifest.segments[0].source_feed }}</span>
                        <span class="type-badge type-{{ manifest.segments[0].segment_type }}" id="track-type">
                            {{ manifest.segments[0].segment_type }}
                        </span>
                    </div>
                </div>
            </div>
            <div class="progress-container">
                <div class="progress-bar" id="progress-bar" onclick="seek(event)">
                    <div class="progress-fill" id="progress-fill" style="width: 0%"></div>
                </div>
                <div class="progress-times">
                    <span id="current-time">0:00</span>
                    <span id="total-time">{{ (manifest.total_duration / 60) | round(1) }} min</span>
                </div>
            </div>
            {% else %}
            <div class="empty-state">
                <div class="icon">📻</div>
                <p>No broadcast generated yet</p>
                <p style="font-size: 0.85rem; margin-top: 8px;">Click "Generate Broadcast" to create one</p>
            </div>
            {% endif %}
        </div>

        <!-- Live Stream Panel -->
        <div class="card" id="stream-panel" style="display: none;">
            <div class="card-header">
                <span class="card-title">Live Stream</span>
                <span class="stream-status live" style="font-size: 0.75rem;">
                    <span class="stream-dot"></span>
                    STREAMING
                </span>
            </div>
            <div style="display: flex; align-items: center; gap: 16px; flex-wrap: wrap;">
                <div style="flex: 1; min-width: 200px;">
                    <div style="font-family: 'SF Mono', Monaco, monospace; font-size: 0.85rem; color: var(--accent); margin-bottom: 4px;">
                        http://localhost:8080/stream.m3u8
                    </div>
                    <div style="font-size: 0.75rem; color: var(--text-muted);">
                        HLS stream - works in VLC, Safari, or any HLS player
                    </div>
                </div>
                <div style="display: flex; gap: 8px;">
                    <button class="btn btn-primary" onclick="window.open('http://localhost:8080/stream.m3u8', '_blank')" style="padding: 8px 16px; font-size: 0.85rem;">
                        ▶ Open Stream
                    </button>
                    <button class="btn btn-secondary" onclick="copyStreamUrl(event)" style="padding: 8px 16px; font-size: 0.85rem;">
                        📋 Copy URL
                    </button>
                </div>
            </div>
        </div>

        <!-- Timeline -->
        <div class="card">
            <div class="card-header">
                <span class="card-title">Broadcast Timeline</span>
                <span style="font-size: 0.8rem; color: var(--text-muted);" id="segment-count">
                    {% if manifest %}{{ manifest.segments | length }} segments{% endif %}
                </span>
            </div>
            <div class="timeline" id="timeline">
                {% if manifest and manifest.segments %}
                    {% for seg in manifest.segments %}
                    <div class="timeline-segment type-{{ seg.segment_type }}" data-start="{{ seg.start_sec }}" data-end="{{ seg.end_sec }}" data-index="{{ loop.index0 }}" data-type="{{ seg.segment_type }}" onclick="jumpToSegment({{ seg.start_sec }})" title="Click to jump to this segment">
                        <div class="segment-progress">
                            <div class="segment-progress-fill" style="width: 0%"></div>
                        </div>
                        <span class="segment-type-badge badge-{{ seg.segment_type }}">{{ seg.segment_type }}</span>
                        <span class="segment-name">{{ seg.name }}</span>
                        <span class="segment-time">
                            {{ '%d:%02d' | format((seg.start_sec // 60) | int, (seg.start_sec % 60) | int) }} -
                            {{ '%d:%02d' | format((seg.end_sec // 60) | int, (seg.end_sec % 60) | int) }}
                        </span>
                        <span class="segment-indicator"></span>
                    </div>
                    {% endfor %}
                {% else %}
                    <div class="empty-state" style="padding: 20px;">
                        <p>No segments loaded</p>
                    </div>
                {% endif %}
            </div>
        </div>

        <!-- Controls -->
        <div class="card">
            <div class="card-header">
                <span class="card-title">Controls</span>
            </div>
            <div class="controls">
                <button class="btn btn-primary" id="generate-btn" onclick="generateBroadcast()">
                    🔄 Generate Broadcast
                </button>
                <button class="btn btn-primary" id="push-stream-btn" onclick="pushToStream()" style="background: #ff3b30;">
                    📡 Push to Stream
                </button>
                <button class="btn btn-secondary" onclick="skipSegment()">
                    ⏭ Skip Segment
                </button>
                <select id="daypart-select" onchange="forceDaypart(this.value)">
                    <option value="">Force Daypart...</option>
                    <option value="DAWN">DAWN (06-09)</option>
                    <option value="FOCUS">FOCUS (09-12)</option>
                    <option value="PULSE">PULSE (12-14)</option>
                    <option value="STORY">STORY (14-18)</option>
                    <option value="WRAP">WRAP (18-22)</option>
                    <option value="DRIFT">DRIFT (22-06)</option>
                </select>
            </div>
        </div>

        <!-- Queue & History Row -->
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px;">
            <!-- Queue Panel -->
            <div class="card">
                <div class="card-header">
                    <span class="card-title">Queue</span>
                    <span id="queue-count" style="font-size: 0.8rem; color: var(--text-muted);">
                        {{ queue | length if queue else 0 }} pending
                    </span>
                </div>
                <div id="queue-list" style="max-height: 200px; overflow-y: auto;">
                    {% if queue and queue | length > 0 %}
                        {% for item in queue %}
                        <div style="padding: 8px 12px; border-bottom: 1px solid var(--border); font-size: 0.85rem;">
                            <div style="font-weight: 500;">{{ item.segment_name }}</div>
                            <div style="color: var(--text-secondary); font-size: 0.75rem;">
                                {{ item.title[:40] }}{% if item.title | length > 40 %}...{% endif %}
                                <span style="margin-left: 8px;">{{ (item.duration_seconds / 60) | round(1) }} min</span>
                            </div>
                        </div>
                        {% endfor %}
                    {% else %}
                        <div class="empty-state" style="padding: 20px; text-align: center; color: var(--text-muted);">
                            <p>No segments queued</p>
                        </div>
                    {% endif %}
                </div>
            </div>

            <!-- History Panel -->
            <div class="card">
                <div class="card-header">
                    <span class="card-title">Recent History</span>
                    <span style="font-size: 0.75rem; color: var(--text-muted);">48h no-repeat</span>
                </div>
                <div id="history-list" style="max-height: 200px; overflow-y: auto;">
                    {% if history and history | length > 0 %}
                        {% for ep in history %}
                        <div style="padding: 8px 12px; border-bottom: 1px solid var(--border); font-size: 0.85rem;">
                            <div style="display: flex; align-items: center; gap: 6px;">
                                <span class="segment-type-badge badge-{{ ep.feed_type }}" style="font-size: 0.6rem;">{{ ep.feed_type }}</span>
                                <span style="font-weight: 500;">{{ ep.title[:35] }}{% if ep.title | length > 35 %}...{% endif %}</span>
                            </div>
                            <div style="color: var(--text-secondary); font-size: 0.7rem; margin-top: 2px;">
                                {{ ep.source_feed }} · {{ ep.last_played_at.strftime('%m/%d %H:%M') if ep.last_played_at else 'Unknown' }}
                                {% if ep.is_blocked %}<span style="color: var(--wrap); margin-left: 6px;">BLOCKED</span>{% endif %}
                            </div>
                        </div>
                        {% endfor %}
                    {% else %}
                        <div class="empty-state" style="padding: 20px; text-align: center; color: var(--text-muted);">
                            <p>No history yet</p>
                        </div>
                    {% endif %}
                </div>
            </div>
        </div>

        <!-- Logs -->
        <div class="card">
            <div class="card-header">
                <span class="card-title">System Log</span>
                <button class="btn btn-secondary" style="padding: 4px 12px; font-size: 0.8rem;" onclick="clearLogs()">
                    Clear
                </button>
            </div>
            <div class="log-container" id="log-container">
                {% for log in logs %}
                <div class="log-entry">
                    <span class="log-time">{{ log.timestamp }}</span>
                    <span class="log-level {{ log.level }}">[{{ log.level }}]</span>
                    <span class="log-message">{{ log.message }}</span>
                </div>
                {% endfor %}
            </div>
        </div>
    </div>

    <audio id="audio" preload="metadata">
        {% if manifest %}
        <source src="/audio/{{ manifest.audio_file }}?t={{ cache_bust }}" type="audio/mpeg">
        {% endif %}
    </audio>

    <script>
        const audio = document.getElementById('audio');
        const playBtn = document.getElementById('play-btn');
        const playIcon = document.getElementById('play-icon');
        const pauseIcon = document.getElementById('pause-icon');
        const progressBar = document.getElementById('progress-bar');
        const progressFill = document.getElementById('progress-fill');
        const currentTimeEl = document.getElementById('current-time');
        const trackTitle = document.getElementById('track-title');
        const trackSource = document.getElementById('track-source');
        const trackType = document.getElementById('track-type');
        const statusBar = document.getElementById('status-bar');
        const timeline = document.getElementById('timeline');

        let manifest = {{ manifest | tojson if manifest else 'null' }};
        let segments = manifest ? manifest.segments : [];
        let savedPosition = {{ state.playback_position if state else 0 }};

        // Restore playback position when audio is ready
        audio.addEventListener('loadedmetadata', () => {
            if (savedPosition > 0 && savedPosition < audio.duration) {
                audio.currentTime = savedPosition;
                console.log('Restored position:', savedPosition);
            }
        });

        // Save playback position every 10 seconds
        setInterval(() => {
            if (!audio.paused && audio.currentTime > 0) {
                fetch('/api/state/position', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({position: audio.currentTime})
                });
            }
        }, 10000);

        // Clock
        function updateClock() {
            document.getElementById('clock').textContent =
                new Date().toLocaleTimeString('en-US', { hour12: false });
        }
        updateClock();
        setInterval(updateClock, 1000);

        // Format time
        function formatTime(seconds) {
            const m = Math.floor(seconds / 60);
            const s = Math.floor(seconds % 60);
            return m + ':' + s.toString().padStart(2, '0');
        }

        // Play/Pause
        function togglePlay() {
            if (!manifest) {
                console.log('No manifest loaded');
                return;
            }
            if (audio.paused) {
                audio.play().then(() => {
                    playIcon.style.display = 'none';
                    pauseIcon.style.display = 'block';
                }).catch(err => {
                    console.error('Play failed:', err);
                    showStatus('Playback failed: ' + err.message, 'error');
                });
            } else {
                audio.pause();
                playIcon.style.display = 'block';
                pauseIcon.style.display = 'none';
            }
        }

        // Also handle play/pause state from audio events
        audio.addEventListener('play', () => {
            playIcon.style.display = 'none';
            pauseIcon.style.display = 'block';
        });
        audio.addEventListener('pause', () => {
            playIcon.style.display = 'block';
            pauseIcon.style.display = 'none';
        });

        // Seek
        function seek(e) {
            if (!audio.duration) return;
            const rect = progressBar.getBoundingClientRect();
            const pct = (e.clientX - rect.left) / rect.width;
            audio.currentTime = pct * audio.duration;
        }

        // Find current segment
        function getCurrentSegment(time) {
            for (let i = 0; i < segments.length; i++) {
                if (time >= segments[i].start_sec && time < segments[i].end_sec) {
                    return i;
                }
            }
            return segments.length - 1;
        }

        // Update UI on time change
        audio.addEventListener('timeupdate', () => {
            const current = audio.currentTime;
            const duration = audio.duration || 1;

            // Progress bar
            progressFill.style.width = (current / duration * 100) + '%';
            currentTimeEl.textContent = formatTime(current);

            // Find and highlight current segment
            const segIndex = getCurrentSegment(current);
            const timelineSegments = timeline.querySelectorAll('.timeline-segment');

            timelineSegments.forEach((el, i) => {
                const seg = segments[i];
                el.classList.remove('active', 'completed');
                const progressEl = el.querySelector('.segment-progress-fill');
                const indicator = el.querySelector('.segment-indicator');

                if (i < segIndex) {
                    el.classList.add('completed');
                    progressEl.style.width = '100%';
                    indicator.textContent = '✓';
                } else if (i === segIndex) {
                    el.classList.add('active');
                    const segProgress = (current - seg.start_sec) / (seg.end_sec - seg.start_sec) * 100;
                    progressEl.style.width = Math.min(100, segProgress) + '%';
                    indicator.textContent = '◀ NOW';

                    // Update Now Playing
                    if (trackTitle) trackTitle.textContent = seg.title.substring(0, 60);
                    if (trackSource) trackSource.textContent = seg.source_feed;
                    if (trackType) {
                        trackType.textContent = seg.segment_type;
                        trackType.className = 'type-badge type-' + seg.segment_type;
                    }
                    // Update album art
                    const albumArt = document.getElementById('album-art');
                    if (albumArt && seg.image_url) {
                        albumArt.innerHTML = `<img src="${seg.image_url}" style="width: 100%; height: 100%; object-fit: cover;" alt="">`;
                    } else if (albumArt) {
                        albumArt.innerHTML = '<div style="width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; font-size: 1.5rem;">🎙️</div>';
                    }
                } else {
                    progressEl.style.width = '0%';
                    indicator.textContent = '';
                }
            });
        });

        audio.addEventListener('ended', () => {
            playIcon.style.display = 'block';
            pauseIcon.style.display = 'none';
        });

        // Status messages
        function showStatus(message, type) {
            statusBar.textContent = message;
            statusBar.className = 'status-bar visible ' + type;
        }
        function hideStatus() {
            statusBar.classList.remove('visible');
        }

        // Jump to specific segment
        function jumpToSegment(startSec) {
            if (!audio.duration) return;
            audio.currentTime = startSec;

            // Auto-play if paused
            if (audio.paused) {
                togglePlay();
            }

            // Log the jump
            const segIndex = getCurrentSegment(startSec);
            fetch('/api/log', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({level: 'PLAY', message: 'Jumped to segment ' + (segIndex + 1) + ': ' + (segments[segIndex]?.name || 'Unknown')})
            });
        }

        // Skip to next segment
        function skipSegment() {
            if (!audio.duration || segments.length === 0) return;
            const currentSeg = getCurrentSegment(audio.currentTime);
            if (currentSeg < segments.length - 1) {
                jumpToSegment(segments[currentSeg + 1].start_sec);
            }
        }

        // Generate broadcast
        async function generateBroadcast() {
            const btn = document.getElementById('generate-btn');
            btn.disabled = true;
            showStatus('Generating broadcast... This may take a few minutes.', 'loading');

            try {
                const response = await fetch('/generate', { method: 'POST' });
                const data = await response.json();

                if (data.success) {
                    showStatus('Broadcast generated! Reloading...', 'success');
                    setTimeout(() => location.reload(), 1000);
                } else {
                    showStatus('Error: ' + data.error, 'error');
                    btn.disabled = false;
                }
            } catch (err) {
                showStatus('Error: ' + err.message, 'error');
                btn.disabled = false;
            }
        }

        // Push current broadcast to live stream
        async function pushToStream() {
            const btn = document.getElementById('push-stream-btn');
            btn.disabled = true;
            showStatus('Pushing to live stream...', 'loading');

            try {
                const response = await fetch('/api/stream/push', { method: 'POST' });
                const data = await response.json();

                if (data.success) {
                    showStatus(`Live stream updated! ${data.segments} segments (${data.duration} min)`, 'success');
                    updateStreamStatus();  // Refresh stream status
                    btn.disabled = false;
                } else {
                    showStatus('Error: ' + data.error, 'error');
                    btn.disabled = false;
                }
            } catch (err) {
                showStatus('Error: ' + err.message, 'error');
                btn.disabled = false;
            }
        }

        // Force daypart
        async function forceDaypart(name) {
            if (!name) return;
            showStatus('Generating broadcast for ' + name + '...', 'loading');

            try {
                const response = await fetch('/generate?daypart=' + name, { method: 'POST' });
                const data = await response.json();

                if (data.success) {
                    showStatus('Broadcast generated! Reloading...', 'success');
                    setTimeout(() => location.reload(), 1000);
                } else {
                    showStatus('Error: ' + data.error, 'error');
                }
            } catch (err) {
                showStatus('Error: ' + err.message, 'error');
            }
            document.getElementById('daypart-select').value = '';
        }

        // Clear logs
        async function clearLogs() {
            await fetch('/api/logs/clear', { method: 'POST' });
            document.getElementById('log-container').innerHTML = '';
        }

        // Poll for log updates
        async function updateLogs() {
            try {
                const response = await fetch('/api/logs?limit=30');
                const logs = await response.json();
                const container = document.getElementById('log-container');

                container.innerHTML = logs.map(log => `
                    <div class="log-entry">
                        <span class="log-time">${log.timestamp}</span>
                        <span class="log-level ${log.level}">[${log.level}]</span>
                        <span class="log-message">${log.message}</span>
                    </div>
                `).join('');

                container.scrollTop = container.scrollHeight;
            } catch (e) {}
        }
        setInterval(updateLogs, 3000);

        // Check daypart changes
        async function checkDaypart() {
            try {
                const response = await fetch('/api/daypart');
                const dp = await response.json();
                const badge = document.getElementById('daypart-badge');
                badge.textContent = dp.name;
                badge.className = 'daypart-badge daypart-' + dp.name;
            } catch (e) {}
        }
        setInterval(checkDaypart, 60000);

        // Update queue panel
        async function updateQueue() {
            try {
                const response = await fetch('/api/queue');
                const queue = await response.json();
                const container = document.getElementById('queue-list');
                const countEl = document.getElementById('queue-count');

                countEl.textContent = queue.length + ' pending';

                if (queue.length === 0) {
                    container.innerHTML = '<div class="empty-state" style="padding: 20px; text-align: center; color: var(--text-muted);"><p>No segments queued</p></div>';
                } else {
                    container.innerHTML = queue.map(item => `
                        <div style="padding: 8px 12px; border-bottom: 1px solid var(--border); font-size: 0.85rem;">
                            <div style="font-weight: 500;">${item.segment_name}</div>
                            <div style="color: var(--text-secondary); font-size: 0.75rem;">
                                ${item.title.substring(0, 40)}${item.title.length > 40 ? '...' : ''}
                                <span style="margin-left: 8px;">${(item.duration_seconds / 60).toFixed(1)} min</span>
                            </div>
                        </div>
                    `).join('');
                }
            } catch (e) {}
        }

        // Update history panel
        async function updateHistory() {
            try {
                const response = await fetch('/api/history');
                const history = await response.json();
                const container = document.getElementById('history-list');

                if (history.length === 0) {
                    container.innerHTML = '<div class="empty-state" style="padding: 20px; text-align: center; color: var(--text-muted);"><p>No history yet</p></div>';
                } else {
                    const badgeClass = {news: 'badge-news', show: 'badge-show', business: 'badge-business'};
                    container.innerHTML = history.map(ep => {
                        const playedAt = new Date(ep.last_played_at);
                        const timeStr = playedAt.toLocaleDateString('en-US', {month: '2-digit', day: '2-digit'}) + ' ' +
                                       playedAt.toLocaleTimeString('en-US', {hour: '2-digit', minute: '2-digit', hour12: false});
                        return `
                            <div style="padding: 8px 12px; border-bottom: 1px solid var(--border); font-size: 0.85rem;">
                                <div style="display: flex; align-items: center; gap: 6px;">
                                    <span class="segment-type-badge ${badgeClass[ep.feed_type] || 'badge-show'}" style="font-size: 0.6rem;">${ep.feed_type}</span>
                                    <span style="font-weight: 500;">${ep.title.substring(0, 35)}${ep.title.length > 35 ? '...' : ''}</span>
                                </div>
                                <div style="color: var(--text-secondary); font-size: 0.7rem; margin-top: 2px;">
                                    ${ep.source_feed} · ${timeStr}
                                    ${ep.is_blocked ? '<span style="color: var(--wrap); margin-left: 6px;">BLOCKED</span>' : ''}
                                </div>
                            </div>
                        `;
                    }).join('');
                }
            } catch (e) {}
        }

        // Poll queue and history every 5 seconds
        setInterval(updateQueue, 5000);
        setInterval(updateHistory, 5000);

        // Update streaming status
        async function updateStreamStatus() {
            try {
                const response = await fetch('/api/stream/status');
                const status = await response.json();
                const container = document.getElementById('stream-status');
                const label = document.getElementById('stream-label');
                const panel = document.getElementById('stream-panel');

                if (status.streaming) {
                    container.className = 'stream-status live';
                    label.innerHTML = 'LIVE <span class="stream-url" onclick="copyStreamUrl(event)" title="Click to copy">' +
                                     (status.stream_url ? ':8080' : '') + '</span>';
                    panel.style.display = 'block';
                } else if (status.stream_available) {
                    container.className = 'stream-status offline';
                    label.textContent = 'Stream Ready';
                    panel.style.display = 'none';
                } else {
                    container.className = 'stream-status offline';
                    label.textContent = 'Offline';
                    panel.style.display = 'none';
                }
            } catch (e) {
                const container = document.getElementById('stream-status');
                container.className = 'stream-status offline';
                document.getElementById('stream-label').textContent = 'Offline';
                document.getElementById('stream-panel').style.display = 'none';
            }
        }

        function copyStreamUrl(event) {
            event.stopPropagation();
            navigator.clipboard.writeText('http://localhost:8080/stream.m3u8');
            const el = event.target;
            const orig = el.textContent;
            el.textContent = 'Copied!';
            setTimeout(() => el.textContent = orig, 1500);
        }

        // Initial load and poll every 3 seconds
        updateStreamStatus();
        setInterval(updateStreamStatus, 3000);
    </script>
</body>
</html>
"""


@app.route('/')
@requires_auth
def index():
    daypart = get_current_daypart()
    manifest = load_manifest()
    logs = logger.get_logs(limit=30)
    state = load_state()

    # Get queue and history for debug panels
    queue = get_pending_queue()
    history = get_recent_episodes(limit=10)

    # Mark episodes as blocked if within 48-hour window
    cutoff = datetime.now() - timedelta(hours=48)
    for ep in history:
        ep.is_blocked = ep.feed_type != 'news' and ep.last_played_at > cutoff

    return render_template_string(
        DASHBOARD_HTML,
        daypart=daypart,
        manifest=manifest,
        logs=logs,
        state=state,
        queue=queue,
        history=history,
        cache_bust=int(datetime.now().timestamp())
    )


@app.route('/audio/<filename>')
def serve_audio(filename):
    audio_path = OUTPUT_DIR / filename
    if audio_path.exists():
        return send_file(audio_path, mimetype='audio/mpeg')
    return "Not found", 404


@app.route('/api/daypart')
def api_daypart():
    return jsonify(get_current_daypart())


@app.route('/api/manifest')
def api_manifest():
    manifest = load_manifest()
    if manifest:
        return jsonify(manifest)
    return jsonify({"error": "No manifest"}), 404


@app.route('/api/logs')
def api_logs():
    limit = request.args.get('limit', 50, type=int)
    return jsonify(logger.get_logs(limit=limit))


@app.route('/api/logs/clear', methods=['POST'])
@requires_auth
def api_logs_clear():
    logger.clear()
    return jsonify({"success": True})


@app.route('/api/log', methods=['POST'])
def api_log():
    data = request.json
    level = data.get('level', 'INFO')
    message = data.get('message', '')
    getattr(logger, level.lower(), logger.info)(message)
    return jsonify({"success": True})


@app.route('/api/state')
def api_state():
    """Get current system state."""
    state = load_state()
    return jsonify({
        "current_broadcast": state.current_broadcast,
        "generated_at": state.generated_at,
        "daypart_override": state.daypart_override,
        "playback_position": state.playback_position
    })


@app.route('/api/state/position', methods=['POST'])
def api_save_position():
    """Save playback position for resume."""
    data = request.json
    position = data.get('position', 0)
    set_playback_position(position)
    return jsonify({"success": True})


@app.route('/health')
def health():
    """System health check endpoint (no auth required for monitoring)."""
    status = get_health_status()
    status_code = 200 if status.status == "healthy" else 503 if status.status == "unhealthy" else 200
    return jsonify(health_to_dict(status)), status_code


@app.route('/api/feeds/health')
@requires_auth
def api_feeds_health():
    """Check health of all configured feeds."""
    feeds_config = load_feeds()
    results = []

    # Check all feed types
    for feed_type in ['news', 'business', 'shows']:
        for feed in feeds_config.get(feed_type, []):
            status = "unknown"
            try:
                root = fetch_feed(feed["url"])
                if root is not None:
                    status = "ok"
                else:
                    status = "error"
            except Exception as e:
                status = f"error: {str(e)[:50]}"

            results.append({
                "name": feed["name"],
                "type": feed_type,
                "url": feed["url"][:60] + "..." if len(feed["url"]) > 60 else feed["url"],
                "status": status
            })

    return jsonify({"feeds": results})


@app.route('/api/stats')
def api_stats():
    """Get database and queue statistics."""
    try:
        init_database()
        stats = get_stats()
        recent = get_recent_episodes(limit=5)

        return jsonify({
            "total_episodes": stats["total_episodes"],
            "queue_length": stats["queue_length"],
            "total_hours_played": stats["total_hours_played"],
            "episodes_by_type": stats["episodes_by_type"],
            "recent_episodes": [
                {
                    "title": ep.title[:50],
                    "source": ep.source_feed,
                    "type": ep.feed_type,
                    "played_at": ep.last_played_at.isoformat()
                }
                for ep in recent
            ]
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/queue')
def api_queue():
    """Get pending queue items."""
    try:
        queue = get_pending_queue()
        return jsonify(queue)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/history')
def api_history():
    """Get recent play history with block status."""
    try:
        history = get_recent_episodes(limit=10)
        cutoff = datetime.now() - timedelta(hours=48)

        return jsonify([
            {
                "episode_id": ep.episode_id,
                "title": ep.title,
                "source_feed": ep.source_feed,
                "feed_type": ep.feed_type,
                "duration_seconds": ep.duration_seconds,
                "last_played_at": ep.last_played_at.isoformat(),
                "is_blocked": ep.feed_type != 'news' and ep.last_played_at > cutoff
            }
            for ep in history
        ])
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/schedule')
def api_schedule():
    """Get current schedule context."""
    ctx = get_schedule_context()
    return jsonify({
        "daypart": {
            "name": ctx.daypart.name,
            "vibe": ctx.daypart.vibe,
            "template": ctx.daypart.template
        },
        "template": {
            "name": ctx.template.name,
            "segments": ctx.template.segments
        },
        "current_time": ctx.current_time.isoformat(),
        "minutes_into_hour": ctx.minutes_into_hour
    })


@app.route('/api/stream/status')
def api_stream_status():
    """Check if streaming is active."""
    import subprocess
    import socket
    import time

    stream_dir = PROJECT_ROOT / "stream"
    m3u8_file = stream_dir / "stream.m3u8"

    try:
        # Check if HTTP server is running on port 8080
        http_running = False
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1)
            result = sock.connect_ex(('localhost', 8080))
            sock.close()
            http_running = (result == 0)
        except:
            pass

        # Check if FFmpeg HLS process is running
        ffmpeg_running = False
        try:
            result = subprocess.run(
                ["pgrep", "-f", "ffmpeg.*-f.*hls"],
                capture_output=True,
                text=True,
                timeout=2
            )
            ffmpeg_running = result.returncode == 0
        except:
            pass

        # Check if stream files exist and are recent (updated in last 30 seconds)
        stream_active = False
        has_stream = m3u8_file.exists()
        if has_stream:
            mtime = m3u8_file.stat().st_mtime
            age = time.time() - mtime
            stream_active = age < 30  # Updated within 30 seconds

        # Streaming if: HTTP server running AND stream file exists
        # (FFmpeg may have finished but stream is still playable)
        streaming = http_running and has_stream

        return jsonify({
            "streaming": streaming,
            "stream_available": has_stream,
            "stream_url": "http://localhost:8080/stream.m3u8" if has_stream else None,
            "http_server": http_running,
            "ffmpeg_active": ffmpeg_running,
            "stream_age_sec": int(time.time() - m3u8_file.stat().st_mtime) if has_stream else None
        })
    except Exception as e:
        return jsonify({"streaming": False, "error": str(e)})


@app.route('/api/stream/push', methods=['POST'])
@requires_auth
def api_stream_push():
    """Push the current broadcast to the live stream."""
    import subprocess

    broadcast_file = OUTPUT_DIR / "broadcast_test.mp3"
    stream_dir = PROJECT_ROOT / "stream"
    stream_dir.mkdir(exist_ok=True)

    if not broadcast_file.exists():
        return jsonify({"success": False, "error": "No broadcast file found. Generate one first."})

    try:
        logger.info("[STREAM] Pushing broadcast to live stream...")

        # Clean old segments
        for f in stream_dir.glob("segment_*.ts"):
            f.unlink()
        for f in stream_dir.glob("*.m3u8"):
            f.unlink()

        # Convert MP3 to HLS
        cmd = [
            "ffmpeg",
            "-i", str(broadcast_file),
            "-c:a", "aac",
            "-b:a", "128k",
            "-f", "hls",
            "-hls_time", "10",
            "-hls_list_size", "0",
            "-hls_playlist_type", "event",
            "-hls_segment_filename", str(stream_dir / "segment_%03d.ts"),
            str(stream_dir / "stream.m3u8"),
            "-y"
        ]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

        if result.returncode == 0:
            # Count segments created
            segments = list(stream_dir.glob("segment_*.ts"))
            manifest = load_manifest()
            duration = manifest.get("total_duration", 0) if manifest else 0

            logger.info(f"[STREAM] Pushed to stream: {len(segments)} segments, {duration/60:.1f} min")
            return jsonify({
                "success": True,
                "segments": len(segments),
                "duration": round(duration / 60, 1),
                "stream_url": "http://localhost:8080/stream.m3u8"
            })
        else:
            logger.error(f"[STREAM] Push failed: {result.stderr[:200]}")
            return jsonify({"success": False, "error": "FFmpeg conversion failed"})

    except subprocess.TimeoutExpired:
        return jsonify({"success": False, "error": "Conversion timed out"})
    except Exception as e:
        logger.error(f"[STREAM] Push error: {e}")
        return jsonify({"success": False, "error": str(e)})


@app.route('/generate', methods=['POST'])
@requires_auth
def generate():
    global is_generating

    if is_generating:
        return jsonify({"success": False, "error": "Generation already in progress"})

    with generation_lock:
        is_generating = True
        try:
            daypart_name = request.args.get('daypart')

            # Initialize database
            init_database()

            # Use the main module's generate function (includes DB tracking, queue, etc.)
            output_path = main_generate_broadcast(daypart_override=daypart_name)

            if output_path:
                manifest = load_manifest()
                # Save state
                set_broadcast("broadcast_test.mp3")
                if daypart_name:
                    set_daypart_override(daypart_name)

                logger.info(f"Broadcast complete: {manifest['total_duration']/60:.1f} min")
                return jsonify({
                    "success": True,
                    "duration": round(manifest['total_duration'] / 60, 1),
                    "queue_length": get_queue_length()
                })
            else:
                logger.error("Generation failed")
                return jsonify({"success": False, "error": "Generation failed"})

        except Exception as e:
            logger.error(str(e))
            return jsonify({"success": False, "error": str(e)})
        finally:
            is_generating = False


if __name__ == '__main__':
    config = get_config()
    print("\n🎙️  Personal Radio Engine - Dashboard")
    print(f"   Open http://localhost:{config.dashboard_port} in your browser")
    if config.has_auth:
        print(f"   Auth enabled (user: {config.dashboard_username})")
    print()
    app.run(debug=True, host=config.dashboard_host, port=config.dashboard_port, threaded=True)
