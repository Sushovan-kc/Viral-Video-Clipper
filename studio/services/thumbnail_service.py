import logging
import json
import shutil
import subprocess
from pathlib import Path

from django.conf import settings

from studio.utils.ffmpeg_utils import ffmpeg_executable, run_ffmpeg

logger = logging.getLogger(__name__)


def generate_thumbnail(video_path, relative_directory, basename):
    video_path = Path(video_path)
    if not video_path.exists():
        raise RuntimeError("Cannot generate a thumbnail because the video file is missing.")

    thumbnail_dir = Path(settings.MEDIA_ROOT) / "thumbnails" / relative_directory
    thumbnail_dir.mkdir(parents=True, exist_ok=True)
    thumbnail_path = thumbnail_dir / f"{basename}.jpg"
    if thumbnail_path.exists() and thumbnail_path.stat().st_size > 0:
        return thumbnail_path

    temporary = thumbnail_dir / f".{basename}.tmp.jpg"
    if temporary.exists():
        temporary.unlink()
    midpoint = "1"
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            result = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "json",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode == 0:
                duration = float(json.loads(result.stdout).get("format", {}).get("duration", 2))
                midpoint = f"{max(0.0, duration / 2):.3f}"
        except (ValueError, json.JSONDecodeError, RuntimeError):
            midpoint = "1"
    command = [
        ffmpeg_executable(),
        "-y",
        "-ss",
        midpoint,
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(temporary),
    ]
    result = run_ffmpeg(command)
    if result.returncode != 0 or not temporary.exists() or temporary.stat().st_size <= 0:
        if temporary.exists():
            temporary.unlink(missing_ok=True)
        raise RuntimeError(result.stderr.strip()[-2000:] or "Thumbnail generation failed.")
    temporary.replace(thumbnail_path)
    return thumbnail_path
