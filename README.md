# Snapchat Memories Downloader

With Snapchat looking to charge for stored memories, backing up snapchat memories is as important as ever. They offer a way to export, however what the export provides out of the box leaves a lot to be desired. This script aims to help bridge the gap.

This script downloads and processes your Snapchat memories from a data export. It downloads all media files, combines overlays with images/videos, and preserves original timestamps and GPS metadata.

## What It Does

1. **Downloads media** from Snapchat's export URLs with parallel downloads and retry logic
2. **Processes zip files** containing overlays (stickers, text, filters) by combining them with the base image/video
3. **Sets file timestamps** to match when the memory was originally created
4. **Embeds GPS coordinates** into media files when location data is available

## Prerequisites

- Python 3.9+
- [ImageMagick](https://imagemagick.org/) - for combining image overlays
- [FFmpeg](https://ffmpeg.org/) - for combining video overlays
- [ExifTool](https://exiftool.org/) - for setting GPS metadata

### Install dependencies (macOS)

```bash
brew install imagemagick ffmpeg exiftool
```

### Install dependencies (Ubuntu/Debian)

```bash
sudo apt install imagemagick ffmpeg libimage-exiftool-perl
```

### Using Docker (no local dependencies required)

If you prefer not to install the dependencies locally, you can use Docker:

```bash
# Pull the pre-built image (recommended)
docker pull ghcr.io/engineereddev/download-snapchat-memories:latest

# Run the downloader (mount your data directory)
docker run -v $(pwd)/memories_history.json:/app/memories_history.json \
           -v $(pwd)/data:/app/data \
           ghcr.io/engineereddev/download-snapchat-memories:latest

# Or with custom options
docker run -v $(pwd)/memories_history.json:/app/memories_history.json \
           -v $(pwd)/data:/app/data \
           ghcr.io/engineereddev/download-snapchat-memories:latest --workers 5 --limit 10
```

Alternatively, build the image locally:

```bash
docker build -t snapchat-memories .
docker run -v $(pwd)/memories_history.json:/app/memories_history.json \
           -v $(pwd)/data:/app/data \
           snapchat-memories
```

## Getting Your Snapchat Data

1. Go to [accounts.snapchat.com](https://accounts.snapchat.com)
2. Click **My Data**
3. Check **Export your Memories** and **Export JSON files** to download your data
4. Wait for Snapchat to email you (can take up to 24 hours)
5. Download and extract the zip file
6. Find `memories_history.json` in the extracted `json` folder

## Usage

Place `memories_history.json` in the same directory as the script, then run:

```bash
# Using uv (recommended - handles dependencies automatically)
uv run download_snapchat_memories.py

# Alternatively provide the path to the `memories_history.json` instead of copying it to the script directory
uv run download_snapchat_memories.py --json ./path-to-memories-history-json

# Or with pip
pip install requests tqdm python-dateutil
python3 download_snapchat_memories.py
```

### Options

| Option | Description |
|--------|-------------|
| `--json PATH` | Path to memories_history.json (default: `./memories_history.json`) |
| `--output DIR` | Output directory (default: `./data`) |
| `--workers N` | Number of parallel downloads (default: 10) |
| `--limit N` | Only download first N files (for testing) |
| `--ids-file PATH` | CSV file with specific media IDs to download |
| `--skip-download` | Skip the download step |
| `--skip-zip` | Skip zip processing step |
| `--skip-timestamps` | Skip setting timestamps/GPS metadata |
| `--preserve` | Keep temp folder after processing |

### Examples

```bash
# Download with custom output directory
uv run download_snapchat_memories.py --output ~/Pictures/Snapchat

# Test with first 5 files
uv run download_snapchat_memories.py --limit 5

# Re-process zips without re-downloading
uv run download_snapchat_memories.py --skip-download

# Download specific memories by ID
uv run download_snapchat_memories.py --ids-file my_ids.csv
```

## Output

Files are saved to `./data/downloaded/` (or your specified output directory) with:
- Original creation timestamps preserved
- GPS coordinates embedded (when available)
- Overlays merged with base images/videos

A log file (`snapchat_downloader.log`) contains detailed progress and any errors.

## Notes

- Download URLs in Snapchat exports expire, so process your data soon after receiving it
- The script handles both images and videos with overlays
- Files without overlays are downloaded directly without additional processing

## License

MIT
