from pathlib import Path

from django.conf import settings
from django.db import close_old_connections

from studio.models import VideoClip
from studio.utils.ffmpeg_utils import ffmpeg_executable, sanitize_filename, run_ffmpeg
from studio.services.thumbnail_service import generate_thumbnail


def extract_project_clip(project, clip):
    close_old_connections()
    project_dir = Path(settings.MEDIA_ROOT) / "outputs" / f"project_{project.id}"
    video_dir = project_dir / "clips"
    audio_dir = project_dir / "audio"
    temp_dir = Path(settings.MEDIA_ROOT) / "temp" / f"project_{project.id}"
    video_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)

    index = int(clip.id)
    title = sanitize_filename(clip.clip_title)
    final_video = video_dir / f"clip_{index:03d}_{title}.mp4"
    final_audio = audio_dir / f"clip_{index:03d}_{title}.mp3"
    temp_video = temp_dir / f"{final_video.stem}.tmp.mp4"
    temp_audio = temp_dir / f"{final_audio.stem}.tmp.mp3"
    for temporary in (temp_video, temp_audio):
        if temporary.exists():
            temporary.unlink()

    start = float(clip.start_time)
    duration = float(clip.duration)
    source = str(project.source_video.path)
    executable = ffmpeg_executable()

    clip.video_status = VideoClip.Status.PROCESSING
    clip.save(update_fields=["video_status", "updated_at"])
    video_command = [
        executable, "-y", "-ss", f"{start:.3f}", "-i", source,
        "-t", f"{duration:.3f}", "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(temp_video),
    ]
    result = run_ffmpeg(video_command)
    if result.returncode == 0 and temp_video.exists() and temp_video.stat().st_size > 0:
        temp_video.replace(final_video)
        clip.video_file.name = str(final_video.relative_to(settings.MEDIA_ROOT)).replace("\\", "/")
        clip.video_status = VideoClip.Status.COMPLETED
    else:
        clip.video_status = VideoClip.Status.FAILED
        clip.error_message = result.stderr.strip()[-4000:] or "FFmpeg video extraction failed."

    clip.audio_status = VideoClip.Status.SKIPPED if not project.has_audio else VideoClip.Status.PROCESSING
    clip.save(update_fields=["video_file", "video_status", "audio_status", "error_message", "updated_at"])

    if project.has_audio:
        audio_command = [
            executable, "-y", "-ss", f"{start:.3f}", "-i", source,
            "-t", f"{duration:.3f}", "-vn", "-map", "0:a:0",
            "-c:a", "libmp3lame", "-b:a", "192k", str(temp_audio),
        ]
        audio_result = run_ffmpeg(audio_command)
        if audio_result.returncode == 0 and temp_audio.exists() and temp_audio.stat().st_size > 0:
            temp_audio.replace(final_audio)
            clip.audio_file.name = str(final_audio.relative_to(settings.MEDIA_ROOT)).replace("\\", "/")
            clip.audio_status = VideoClip.Status.COMPLETED
        else:
            clip.audio_status = VideoClip.Status.FAILED
            audio_error = audio_result.stderr.strip()[-4000:] or "MP3 extraction failed."
            clip.error_message = (clip.error_message + "\n" if clip.error_message else "") + audio_error
    clip.save(update_fields=["audio_file", "audio_status", "error_message", "updated_at"])
    if clip.video_status == "COMPLETED":
        try:
            thumbnail = generate_thumbnail(
                final_video,
                f"project_{project.id}/clips",
                f"clip_{clip.id:03d}",
            )
            clip.thumbnail.name = str(thumbnail.relative_to(settings.MEDIA_ROOT)).replace("\\", "/")
            clip.save(update_fields=["thumbnail", "updated_at"])
            if not project.thumbnail:
                project_thumbnail = generate_thumbnail(
                    project.source_video.path,
                    f"project_{project.id}",
                    "project",
                )
                project.thumbnail.name = str(project_thumbnail.relative_to(settings.MEDIA_ROOT)).replace("\\", "/")
                project.save(update_fields=["thumbnail", "updated_at"])
        except Exception as exc:
            clip.error_message = (clip.error_message + "\n" if clip.error_message else "") + f"Thumbnail: {exc}"
            clip.save(update_fields=["error_message", "updated_at"])
    close_old_connections()
    return clip
