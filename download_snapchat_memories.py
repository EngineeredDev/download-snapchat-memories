#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "requests",
#     "tqdm",
#     "python-dateutil",
# ]
# ///
"""
Snapchat Memories Downloader

Downloads media files from Snapchat JSON export, processes zip files,
and sets file timestamps to match original dates.

Usage:
    python3 download_snapchat_memories.py [options]
"""

import json
import logging
import os
import subprocess
import argparse
from pathlib import Path
from datetime import datetime
from urllib.parse import urlparse, parse_qs
from concurrent.futures import ThreadPoolExecutor, as_completed
import shutil
import zipfile
from typing import Optional, Dict, List
import time

import requests
from tqdm import tqdm
from dateutil import tz

# Configuration constants
JSON_PATH = "./memories_history.json"
OUTPUT_DIR = "./data"
LOG_FILE = "snapchat_downloader.log"
MAX_WORKERS = 10
RETRY_ATTEMPTS = 3
REQUEST_TIMEOUT = 30

CONTENT_TYPE_MAP = {
    'image/jpeg': '.jpg',
    'image/jpg': '.jpg',  # Non-standard but used by Snapchat
    'image/png': '.png',
    'image/gif': '.gif',
    'image/webp': '.webp',
    'video/mp4': '.mp4',
    'video/quicktime': '.mov',
    'application/zip': '.zip',
    'application/x-zip-compressed': '.zip',
    'application/octet-stream': '.bin'
}


# ============================================================================
# Helper Functions
# ============================================================================

def setup_logging(log_file: str):
    """Setup logging to file and console."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_file),
            logging.StreamHandler()
        ]
    )


def load_ids_from_csv(csv_path: str) -> set:
    """Load media IDs from CSV file."""
    ids = set()
    try:
        with open(csv_path, 'r') as f:
            content = f.read()
            # Handle both comma-separated and newline-separated formats
            # Split by both commas and newlines, then clean up
            for line in content.replace(',', '\n').split('\n'):
                media_id = line.strip()
                if media_id:  # Skip empty lines
                    ids.add(media_id)
        logging.info(f"Loaded {len(ids)} media IDs from {csv_path}")
        return ids
    except Exception as e:
        logging.error(f"Failed to load IDs from {csv_path}: {e}")
        raise


def extract_media_id(url: str) -> str:
    """Extract media ID (GUID) from download URL."""
    try:
        parsed = urlparse(url)
        params = parse_qs(parsed.query)
        mid = params.get('mid', [None])[0]
        if not mid:
            raise ValueError(f"No 'mid' parameter in URL: {url}")
        return mid
    except Exception as e:
        logging.error(f"Failed to extract media ID from URL: {url}, Error: {e}")
        raise


def get_file_extension(response) -> str:
    """Get file extension from HTTP Content-Type header."""
    content_type = response.headers.get('Content-Type', '').split(';')[0].strip()

    extension = CONTENT_TYPE_MAP.get(content_type)
    if not extension:
        logging.warning(f"Unknown Content-Type: {content_type}, defaulting to .bin")
        return '.bin'
    return extension


def download_file(entry: dict, output_dir: Path) -> Optional[Path]:
    """Download a single media file with retry logic."""
    url = entry['Media Download Url']

    try:
        media_id = extract_media_id(url)
    except Exception:
        return None

    for attempt in range(RETRY_ATTEMPTS):
        try:
            response = requests.get(url, timeout=REQUEST_TIMEOUT, stream=True)
            response.raise_for_status()

            extension = get_file_extension(response)
            filename = f"{media_id}{extension}"
            filepath = output_dir / filename

            # Stream download for large files
            with open(filepath, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)

            logging.info(f"Downloaded: {filename}")
            return filepath

        except Exception as e:
            logging.warning(f"Attempt {attempt+1}/{RETRY_ATTEMPTS} failed for {media_id}: {e}")
            if attempt < RETRY_ATTEMPTS - 1:
                # Exponential backoff
                time.sleep(2 ** attempt)
            else:
                logging.error(f"Failed to download {media_id} after {RETRY_ATTEMPTS} attempts")
                return None

    return None


def parse_utc_date(date_str: str) -> datetime:
    """Parse UTC date string to datetime object."""
    try:
        # Remove ' UTC' suffix and parse
        clean_date = date_str.replace(' UTC', '')
        dt = datetime.strptime(clean_date, '%Y-%m-%d %H:%M:%S')
        # Make it timezone-aware (UTC)
        dt = dt.replace(tzinfo=tz.UTC)
        return dt
    except Exception as e:
        logging.error(f"Failed to parse date: {date_str}, Error: {e}")
        raise


def parse_location(location_str: str) -> Optional[tuple]:
    """Parse location string to (latitude, longitude) tuple."""
    try:
        # Format: "Latitude, Longitude: 43.08034, -73.78502"
        if not location_str or location_str == "Latitude, Longitude: 0.0, 0.0":
            return None

        # Extract the coordinates part after the colon
        coords = location_str.split(':', 1)[1].strip()
        lat_str, lon_str = coords.split(',')

        latitude = float(lat_str.strip())
        longitude = float(lon_str.strip())

        # Ignore null island (0, 0)
        if latitude == 0.0 and longitude == 0.0:
            return None

        return (latitude, longitude)
    except Exception as e:
        logging.warning(f"Failed to parse location: {location_str}, Error: {e}")
        return None


def set_file_timestamps(filepath: Path, dt: datetime, location: Optional[tuple] = None):
    """Set file creation and modification timestamps, and GPS location if provided."""
    try:
        # Set GPS location metadata first (before timestamps, since exiftool modifies the file)
        if location:
            latitude, longitude = location

            # Determine GPS reference directions
            lat_ref = 'N' if latitude >= 0 else 'S'
            lon_ref = 'E' if longitude >= 0 else 'W'

            # Use absolute values for GPS coordinates
            lat_abs = abs(latitude)
            lon_abs = abs(longitude)

            # Set GPS metadata using exiftool
            exiftool_cmd = [
                'exiftool',
                '-overwrite_original',  # Don't create backup files
                f'-GPSLatitude={lat_abs}',
                f'-GPSLatitudeRef={lat_ref}',
                f'-GPSLongitude={lon_abs}',
                f'-GPSLongitudeRef={lon_ref}',
                str(filepath)
            ]

            result = subprocess.run(exiftool_cmd, capture_output=True, text=True)
            if result.returncode != 0:
                logging.warning(f"Failed to set GPS metadata for {filepath}: {result.stderr}")

        # Set timestamps after GPS (exiftool modifies the file, resetting timestamps)
        local_dt = dt.astimezone()
        timestamp = local_dt.timestamp()

        # Set both access and modification time
        os.utime(filepath, (timestamp, timestamp))

        # On macOS, also set birth time (creation time) using touch command
        date_format = local_dt.strftime('%Y%m%d%H%M.%S')
        subprocess.run(['touch', '-t', date_format, str(filepath)],
                      check=True, capture_output=True)

    except Exception as e:
        logging.warning(f"Failed to set timestamp/location for {filepath}: {e}")


def extract_and_combine_zip(zip_path: Path, output_dir: Path) -> Optional[Path]:
    """Extract zip file and combine overlay with main image/video."""
    media_id = zip_path.stem  # filename without extension
    extract_dir = zip_path.parent / f"{media_id}-folder"  # Keep in temp

    try:
        # Extract zip
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_dir)

        # Find overlay and main files
        files = list(extract_dir.iterdir())
        overlay_file = None
        main_file = None

        for f in files:
            if f.is_file():
                if 'overlay' in f.name.lower():
                    overlay_file = f
                elif 'main' in f.name.lower():
                    main_file = f

        if not overlay_file or not main_file:
            logging.error(f"Could not find overlay/main in {zip_path}. Files: {[f.name for f in files]}")
            return None

        # Determine if main file is video or image
        video_extensions = {'.mp4', '.mov', '.avi', '.mkv', '.webm'}
        is_video = main_file.suffix.lower() in video_extensions

        if is_video:
            # Use ffmpeg for video + overlay
            # First, convert overlay to proper PNG format (it might be WebP with .png extension)
            converted_overlay = extract_dir / f"{media_id}-overlay-converted.png"
            convert_cmd = ['convert', str(overlay_file), str(converted_overlay)]
            convert_result = subprocess.run(convert_cmd, capture_output=True, text=True)

            if convert_result.returncode != 0:
                logging.error(f"Failed to convert overlay for {zip_path}: {convert_result.stderr}")
                return None

            # Scale overlay to match video dimensions and composite
            output_path = output_dir / f"{media_id}.mp4"
            cmd = [
                'ffmpeg',
                '-i', str(main_file),
                '-i', str(converted_overlay),
                '-filter_complex', '[1:v]scale2ref[ovrl][base];[base][ovrl]overlay',
                '-c:a', 'copy',  # Copy audio stream without re-encoding
                '-y',  # Overwrite output file if exists
                str(output_path)
            ]

            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                logging.error(f"ffmpeg failed for {zip_path}: {result.stderr}")
                return None

            logging.info(f"Combined video zip: {output_path.name}")
        else:
            # Use ImageMagick for image + overlay
            # First, get dimensions of main image
            identify_cmd = ['identify', '-format', '%wx%h', str(main_file)]
            identify_result = subprocess.run(identify_cmd, capture_output=True, text=True)

            if identify_result.returncode != 0:
                logging.error(f"Failed to get dimensions for {main_file}: {identify_result.stderr}")
                return None

            dimensions = identify_result.stdout.strip()

            # Resize overlay to match main image dimensions, then composite
            output_path = output_dir / f"{media_id}.png"
            cmd = [
                'convert', str(main_file),
                '(', str(overlay_file), '-resize', f'{dimensions}!', ')',
                '-composite',
                str(output_path)
            ]

            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                logging.error(f"ImageMagick failed for {zip_path}: {result.stderr}")
                return None

            logging.info(f"Combined image zip: {output_path.name}")

        return output_path

    except zipfile.BadZipFile as e:
        logging.error(f"Corrupt zip file {zip_path}: {e}")
        return None
    except Exception as e:
        logging.error(f"Failed to process zip {zip_path}: {e}")
        return None


# ============================================================================
# Core Processing Functions
# ============================================================================

def download_all_media(json_data: dict, output_dir: Path, max_workers: int = MAX_WORKERS) -> List[Dict]:
    """Download all media files from JSON data."""
    output_dir.mkdir(parents=True, exist_ok=True)
    entries = json_data['Saved Media']

    downloaded_files = []
    failed_count = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # Submit all download tasks
        future_to_entry = {
            executor.submit(download_file, entry, output_dir): entry
            for entry in entries
        }

        # Process completed downloads with progress bar
        with tqdm(total=len(entries), desc="Downloading media", unit="file") as pbar:
            for future in as_completed(future_to_entry):
                entry = future_to_entry[future]
                try:
                    filepath = future.result()
                    if filepath:
                        downloaded_files.append({
                            'path': filepath,
                            'entry': entry
                        })
                    else:
                        failed_count += 1
                except Exception as e:
                    logging.error(f"Download task failed: {e}")
                    failed_count += 1
                finally:
                    pbar.update(1)

    logging.info(f"Download complete: {len(downloaded_files)} succeeded, {failed_count} failed")
    return downloaded_files


def process_zip_files(temp_dir: Path, output_dir: Path, filter_ids: Optional[set] = None) -> List[Path]:
    """Process all zip files in temp directory, output combined files to output directory."""
    zip_files = list(temp_dir.glob('*.zip'))

    # Filter by IDs if provided
    if filter_ids:
        filtered_zips = []
        for zip_path in zip_files:
            media_id = zip_path.stem
            if media_id in filter_ids:
                filtered_zips.append(zip_path)
        zip_files = filtered_zips
        logging.info(f"Filtered to {len(zip_files)} zip files based on ID list")

    if not zip_files:
        logging.info("No zip files found to process")
        return []

    combined_files = []
    failed_count = 0

    with tqdm(zip_files, desc="Processing zips", unit="zip") as pbar:
        for zip_path in pbar:
            pbar.set_postfix_str(zip_path.name[:30])
            combined_path = extract_and_combine_zip(zip_path, output_dir)
            if combined_path:
                combined_files.append(combined_path)
            else:
                failed_count += 1

    logging.info(f"Zip processing complete: {len(combined_files)} succeeded, {failed_count} failed")
    return combined_files


def move_non_zip_files(temp_dir: Path, output_dir: Path) -> int:
    """Move non-zip files from temp to output directory."""
    moved = 0
    for f in temp_dir.iterdir():
        if f.is_file() and f.suffix.lower() != '.zip':
            dest = output_dir / f.name
            shutil.move(str(f), str(dest))
            moved += 1
            logging.debug(f"Moved {f.name} to {output_dir}")
    logging.info(f"Moved {moved} non-zip files to {output_dir}")
    return moved


def set_all_timestamps(json_data: dict, output_dir: Path):
    """Set file timestamps and GPS location from JSON metadata."""
    entries = json_data['Saved Media']

    # Build a map of media_id -> (date, location)
    id_to_metadata = {}
    for entry in entries:
        try:
            media_id = extract_media_id(entry['Media Download Url'])
            date = parse_utc_date(entry['Date'])
            location = parse_location(entry.get('Location', ''))
            id_to_metadata[media_id] = (date, location)
        except Exception:
            continue

    # Process all files in output directory (excluding directories and hidden files)
    all_files = list(output_dir.glob('*'))
    files_to_process = [f for f in all_files if f.is_file() and not f.name.startswith('.')]

    processed_count = 0
    skipped_count = 0
    gps_count = 0

    with tqdm(files_to_process, desc="Setting metadata", unit="file") as pbar:
        for filepath in pbar:
            # Extract media_id from filename (handle both regular files and combined files)
            media_id = filepath.stem

            if media_id in id_to_metadata:
                try:
                    date, location = id_to_metadata[media_id]
                    set_file_timestamps(filepath, date, location)
                    processed_count += 1
                    if location:
                        gps_count += 1
                except Exception as e:
                    logging.warning(f"Failed to set metadata for {filepath.name}: {e}")
                    skipped_count += 1
            else:
                logging.warning(f"No metadata found for {filepath.name}")
                skipped_count += 1

    logging.info(f"Metadata setting complete: {processed_count} succeeded ({gps_count} with GPS), {skipped_count} skipped")


# ============================================================================
# Main Function
# ============================================================================

def main():
    """Main execution function."""
    parser = argparse.ArgumentParser(
        description='Download and process Snapchat memories from JSON export'
    )
    parser.add_argument('--json', default=JSON_PATH,
                       help='Path to memories_history.json (default: ./memories_history.json)')
    parser.add_argument('--output', default=OUTPUT_DIR,
                       help='Output directory (default: ./data)')
    parser.add_argument('--workers', type=int, default=MAX_WORKERS,
                       help=f'Parallel download workers (default: {MAX_WORKERS})')
    parser.add_argument('--skip-download', action='store_true',
                       help='Skip download step')
    parser.add_argument('--skip-zip', action='store_true',
                       help='Skip zip processing')
    parser.add_argument('--skip-timestamps', action='store_true',
                       help='Skip timestamp setting')
    parser.add_argument('--limit', type=int,
                       help='Limit number of files to download (for testing)')
    parser.add_argument('--ids-file', type=str,
                       help='Path to CSV file with media IDs to process (one ID per line or comma-separated)')
    parser.add_argument('--preserve', action='store_true',
                       help='Preserve temp folder after processing (default: delete)')

    args = parser.parse_args()

    # Setup logging
    setup_logging(LOG_FILE)
    logging.info("=" * 60)
    logging.info("Starting Snapchat Memories Download")
    logging.info("=" * 60)

    # Load JSON
    try:
        with open(args.json, 'r') as f:
            json_data = json.load(f)

        total_entries = len(json_data['Saved Media'])
        logging.info(f"Loaded {total_entries} entries from JSON")

        # Load specific IDs if CSV file provided
        filter_ids = None
        if args.ids_file:
            filter_ids = load_ids_from_csv(args.ids_file)
            # Filter entries to only those in the CSV
            filtered_entries = []
            for entry in json_data['Saved Media']:
                try:
                    media_id = extract_media_id(entry['Media Download Url'])
                    if media_id in filter_ids:
                        filtered_entries.append(entry)
                except Exception:
                    continue

            json_data['Saved Media'] = filtered_entries
            logging.info(f"Filtered to {len(filtered_entries)} entries from CSV")

        # Apply limit if specified (for testing)
        elif args.limit:
            json_data['Saved Media'] = json_data['Saved Media'][:args.limit]
            logging.info(f"Limited to first {args.limit} entries for testing")

    except Exception as e:
        logging.error(f"Failed to load JSON file: {e}")
        return

    output_dir = Path(args.output)
    temp_dir = output_dir / "temp"
    downloaded_dir = output_dir / "downloaded"
    temp_dir.mkdir(parents=True, exist_ok=True)
    downloaded_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Download
    downloaded_count = 0
    if not args.skip_download:
        logging.info("\n" + "=" * 60)
        logging.info("STEP 1/4: Downloading Media Files")
        logging.info("=" * 60)
        downloaded_files = download_all_media(json_data, temp_dir, args.workers)
        downloaded_count = len(downloaded_files)

    # Step 2: Process zips
    combined_count = 0
    if not args.skip_zip:
        logging.info("\n" + "=" * 60)
        logging.info("STEP 2/4: Processing Zip Files")
        logging.info("=" * 60)
        combined_files = process_zip_files(temp_dir, downloaded_dir, filter_ids)
        combined_count = len(combined_files)

    # Step 3: Move non-zip files from temp to downloaded
    moved_count = 0
    if not args.skip_download:
        logging.info("\n" + "=" * 60)
        logging.info("STEP 3/4: Moving Files to Downloaded Folder")
        logging.info("=" * 60)
        moved_count = move_non_zip_files(temp_dir, downloaded_dir)

    # Step 4: Set timestamps and GPS location
    if not args.skip_timestamps:
        logging.info("\n" + "=" * 60)
        logging.info("STEP 4/4: Setting File Timestamps and GPS Location")
        logging.info("=" * 60)
        set_all_timestamps(json_data, downloaded_dir)

    # Cleanup temp folder unless --preserve
    if not args.preserve:
        shutil.rmtree(temp_dir, ignore_errors=True)
        logging.info(f"Cleaned up temp folder: {temp_dir}")
    else:
        logging.info(f"Preserved temp folder: {temp_dir}")

    # Print summary
    logging.info("\n" + "=" * 60)
    logging.info("DOWNLOAD SUMMARY")
    logging.info("=" * 60)
    if not args.skip_download:
        logging.info(f"Downloaded files: {downloaded_count}")
        logging.info(f"Moved non-zip files: {moved_count}")
    if not args.skip_zip:
        logging.info(f"Processed zip files: {combined_count}")
    logging.info(f"Output directory: {downloaded_dir}")
    logging.info(f"Log file: {LOG_FILE}")
    logging.info("=" * 60)
    logging.info("All processing complete!")

    print("\n" + "=" * 60)
    print("PROCESSING COMPLETE!")
    print("=" * 60)
    print(f"Check {LOG_FILE} for detailed logs")
    print(f"Files saved to: {downloaded_dir}")
    print("=" * 60)


if __name__ == '__main__':
    main()
