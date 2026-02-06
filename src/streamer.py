"""
Live Streaming Daemon
Continuously streams broadcasts via HLS, auto-generating new content.
"""

import os
import sys
import time
import json
import signal
import socket
import subprocess
import threading
from pathlib import Path
from datetime import datetime

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from logger import logger

PROJECT_ROOT = Path(__file__).parent.parent
OUTPUT_DIR = PROJECT_ROOT / "output"
STREAM_DIR = PROJECT_ROOT / "stream"
DATA_DIR = PROJECT_ROOT / "data"


class RadioStreamer:
    """
    Manages continuous HLS streaming with automatic broadcast generation.
    """

    def __init__(self, port: int = 8080):
        self.port = port
        self.running = False
        self.ffmpeg_process = None
        self.http_server_process = None
        self.current_broadcast = None
        self.generation_lock = threading.Lock()

        # Ensure directories exist
        STREAM_DIR.mkdir(exist_ok=True)
        OUTPUT_DIR.mkdir(exist_ok=True)

    def get_current_broadcast(self) -> Path | None:
        """Get the current broadcast file."""
        broadcast_file = OUTPUT_DIR / "broadcast_test.mp3"
        if broadcast_file.exists():
            return broadcast_file
        return None

    def get_manifest(self) -> dict | None:
        """Load the current broadcast manifest."""
        manifest_file = OUTPUT_DIR / "broadcast_manifest.json"
        if manifest_file.exists():
            with open(manifest_file) as f:
                return json.load(f)
        return None

    def generate_new_broadcast(self) -> bool:
        """Generate a new broadcast using main.py."""
        with self.generation_lock:
            logger.info("[STREAMER] Generating new broadcast...")

            try:
                result = subprocess.run(
                    [sys.executable, "main.py"],
                    cwd=str(PROJECT_ROOT / "src"),
                    capture_output=True,
                    text=True,
                    timeout=600  # 10 minute timeout
                )

                if result.returncode == 0:
                    logger.info("[STREAMER] New broadcast generated successfully")
                    return True
                else:
                    logger.error(f"[STREAMER] Generation failed: {result.stderr[:500]}")
                    return False

            except subprocess.TimeoutExpired:
                logger.error("[STREAMER] Broadcast generation timed out")
                return False
            except Exception as e:
                logger.error(f"[STREAMER] Generation error: {e}")
                return False

    def start_http_server(self):
        """Start the HTTP server for HLS streaming."""
        logger.info(f"[STREAMER] Starting HTTP server on port {self.port}")

        self.http_server_process = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(self.port)],
            cwd=str(STREAM_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

        # Give it a moment to start and verify it's running
        time.sleep(2)

        # Check if process is still running
        if self.http_server_process.poll() is not None:
            logger.error("[STREAMER] HTTP server process died")
            return False

        # Verify port is open
        import socket
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            result = sock.connect_ex(('localhost', self.port))
            sock.close()
            if result == 0:
                logger.info(f"[STREAMER] HTTP server running at http://localhost:{self.port}/stream.m3u8")
                return True
            else:
                logger.error(f"[STREAMER] Port {self.port} not responding")
                return False
        except Exception as e:
            logger.error(f"[STREAMER] Port check failed: {e}")
            return False

    def stream_broadcast(self, broadcast_path: Path) -> bool:
        """
        Stream a broadcast file using FFmpeg HLS output.
        Returns when the stream is complete.
        """
        manifest = self.get_manifest()
        duration = manifest.get("total_duration", 0) if manifest else 0
        daypart = manifest.get("daypart", "UNKNOWN") if manifest else "UNKNOWN"

        logger.info(f"[STREAMER] Starting stream: {daypart} ({duration:.0f}s)")

        # Clean old segments
        for f in STREAM_DIR.glob("segment_*.ts"):
            f.unlink()
        for f in STREAM_DIR.glob("*.m3u8"):
            f.unlink()

        # FFmpeg command for HLS streaming (event mode - playlist updates incrementally)
        # Event mode keeps all segments AND creates the m3u8 file immediately
        cmd = [
            "ffmpeg",
            "-i", str(broadcast_path),
            "-c:a", "aac",
            "-b:a", "128k",
            "-f", "hls",
            "-hls_time", "10",
            "-hls_list_size", "0",  # Keep all segments in playlist
            "-hls_playlist_type", "event",  # Event mode - playlist grows as segments are added
            "-hls_segment_filename", str(STREAM_DIR / "segment_%03d.ts"),
            str(STREAM_DIR / "stream.m3u8"),
            "-y"
        ]

        try:
            self.ffmpeg_process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE
            )

            # Wait for FFmpeg to finish creating segments
            self.ffmpeg_process.wait()

            # Stream is now available - wait for the broadcast duration before regenerating
            # This simulates "live" radio where the next show starts after current one ends
            if self.ffmpeg_process.returncode == 0 and duration > 0:
                logger.info(f"[STREAMER] Stream ready, waiting {duration:.0f}s for playback...")
                # Wait in small increments so we can check for shutdown
                wait_time = 0
                while wait_time < duration and self.running:
                    time.sleep(10)
                    wait_time += 10

            if self.ffmpeg_process.returncode == 0:
                logger.info("[STREAMER] Broadcast stream complete")
                return True
            else:
                stderr = self.ffmpeg_process.stderr.read().decode()[-500:]
                logger.error(f"[STREAMER] FFmpeg error: {stderr}")
                return False

        except Exception as e:
            logger.error(f"[STREAMER] Stream error: {e}")
            return False
        finally:
            self.ffmpeg_process = None

    def run_forever(self):
        """
        Main loop: continuously stream broadcasts.
        When one ends, generate a new one and continue.
        """
        self.running = True

        # Start HTTP server
        if not self.start_http_server():
            return

        logger.info("[STREAMER] Starting continuous streaming loop")
        print(f"\n{'='*60}")
        print(f"  RADIO STREAMER RUNNING")
        print(f"  Stream: http://localhost:{self.port}/stream.m3u8")
        print(f"  Press Ctrl+C to stop")
        print(f"{'='*60}\n")

        broadcast_count = 0

        while self.running:
            try:
                # Check for existing broadcast
                broadcast = self.get_current_broadcast()

                if not broadcast:
                    logger.info("[STREAMER] No broadcast found, generating...")
                    if not self.generate_new_broadcast():
                        logger.error("[STREAMER] Failed to generate, waiting 30s...")
                        time.sleep(30)
                        continue
                    broadcast = self.get_current_broadcast()

                if broadcast:
                    broadcast_count += 1
                    logger.info(f"[STREAMER] Starting broadcast #{broadcast_count}")

                    # Stream the broadcast (blocks until complete)
                    self.stream_broadcast(broadcast)

                    # When done, generate next broadcast
                    logger.info("[STREAMER] Broadcast finished, generating next...")
                    self.generate_new_broadcast()
                else:
                    logger.error("[STREAMER] No broadcast available")
                    time.sleep(10)

            except KeyboardInterrupt:
                logger.info("[STREAMER] Received shutdown signal")
                break
            except Exception as e:
                logger.error(f"[STREAMER] Loop error: {e}")
                time.sleep(10)

        self.shutdown()

    def shutdown(self):
        """Clean shutdown of all processes."""
        self.running = False
        logger.info("[STREAMER] Shutting down...")

        if self.ffmpeg_process:
            self.ffmpeg_process.terminate()
            self.ffmpeg_process.wait(timeout=5)

        if self.http_server_process:
            self.http_server_process.terminate()
            self.http_server_process.wait(timeout=5)

        logger.info("[STREAMER] Shutdown complete")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Radio Streaming Daemon")
    parser.add_argument("--port", type=int, default=8080, help="HTTP port (default: 8080)")
    parser.add_argument("--generate-first", action="store_true", help="Generate new broadcast before starting")
    args = parser.parse_args()

    streamer = RadioStreamer(port=args.port)

    # Handle signals
    def signal_handler(sig, frame):
        streamer.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # Optionally generate first
    if args.generate_first:
        print("Generating initial broadcast...")
        streamer.generate_new_broadcast()

    # Start streaming
    streamer.run_forever()


if __name__ == "__main__":
    main()
