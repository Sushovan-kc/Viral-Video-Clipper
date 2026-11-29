import re
import shutil
import subprocess


def ffmpeg_executable():
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("FFmpeg is unavailable. Install FFmpeg and add it to PATH.")
    return executable


def sanitize_filename(value):
    value = re.sub(r"[^\w\-]+", "_", str(value).strip(), flags=re.UNICODE)
    value = re.sub(r"_+", "_", value).strip("._")
    return value[:120] or "clip"


def run_ffmpeg(command):
    return subprocess.run(command, capture_output=True, text=True, check=False)
