# Personal Radio Engine - Docker Image
FROM python:3.11-slim

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Copy requirements first (better layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY src/ ./src/
COPY config/ ./config/

# Create data directories
RUN mkdir -p data/downloads data/temp_audio data/tts_cache output stream

# Expose ports
# 5050 = Dashboard
# 8080 = HLS Stream
EXPOSE 5050 8080

# Default command: run the streamer daemon
CMD ["python3", "src/streamer.py", "--port", "8080"]
