import json
import shutil
import subprocess


def probe_video(path):
    executable = shutil.which("ffprobe")
    if not executable:
        raise RuntimeError("FFprobe is unavailable. Install FFmpeg/FFprobe and add it to PATH.")
    command = [
        executable, "-v", "error", "-show_entries",
        "format=duration:stream=index,codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate",
        "-of", "json", str(path),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or "FFprobe could not read the video.")
    data = json.loads(completed.stdout)
    video = next((stream for stream in data.get("streams", []) if stream.get("codec_type") == "video"), None)
    audio = next((stream for stream in data.get("streams", []) if stream.get("codec_type") == "audio"), None)
    if not video:
        raise RuntimeError("The uploaded file contains no video stream.")
    frame_rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or ""
    duration = float(data.get("format", {}).get("duration") or 0)
    if duration <= 0:
        raise RuntimeError("Could not determine a valid video duration.")
    return {
        "duration": duration,
        "width": video.get("width"),
        "height": video.get("height"),
        "frame_rate": frame_rate,
        "video_codec": video.get("codec_name", ""),
        "audio_codec": audio.get("codec_name", "") if audio else "",
        "has_audio": audio is not None,
    }
