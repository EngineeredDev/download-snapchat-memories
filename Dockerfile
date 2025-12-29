FROM python:3.12-slim

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    exiftool \
    ffmpeg \
    imagemagick \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Install Python dependencies
RUN pip install --no-cache-dir \
    requests \
    tqdm \
    python-dateutil

# Copy the script
COPY download_snapchat_memories.py .

# Create data directory
RUN mkdir -p /app/data

# Set default command
ENTRYPOINT ["python", "download_snapchat_memories.py"]
CMD ["--help"]
