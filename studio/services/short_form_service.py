import logging
import shutil
from pathlib import Path

from django.conf import settings

from studio.utils.ffmpeg_utils import ffmpeg_executable, run_ffmpeg, sanitize_filename
from .crop_service import ASPECT_RATIOS, position_crop_window
from .face_tracking_service import track_face
from .thumbnail_service import generate_thumbnail

logger = logging.getLogger(__name__)


def _tracked_face_position(times, positions, source_width, source_height, aspect_ratio):
    if not positions:
        return position_crop_window(
            source_width,
            source_height,
            aspect_ratio,
            0.5,
        ).x
    median_position = sorted(float(position) for position in positions)[len(positions) // 2]
    window = position_crop_window(
        source_width,
        source_height,
        aspect_ratio,
        median_position,
    )
    return window.x


def _crop_expression(times, positions, source_width, source_height, aspect_ratio):
    window = position_crop_window(source_width, source_height, aspect_ratio, 0.5)
    max_x = max(0, source_width - window.width)
    smoothed_x = [max_x * position for position in positions]
    if len(times) == 1:
        return str(max(0, min(max_x, round(smoothed_x[0]))))

    clauses = []
    for index in range(len(times) - 1):
        start = times[index]
        end = times[index + 1]
        x1 = max(0, min(max_x, smoothed_x[index]))
        x2 = max(0, min(max_x, smoothed_x[index + 1]))
        clauses.append(
            f"if(between(t,{start:.3f},{end:.3f}),"
            f"{x1:.3f}+({x2:.3f}-{x1:.3f})*(t-{start:.3f})/{max(0.001,end-start):.3f},"
        )
    expression = "".join(clauses) + "0" + ")" * len(clauses)
    return expression


def convert_to_short(project, clip, conversion):
    source = Path(settings.MEDIA_ROOT) / str(clip.video_file.name)
    if not source.exists():
        raise RuntimeError("The original extracted clip file is missing.")

    output_dir = (
        Path(settings.MEDIA_ROOT)
        / "outputs"
        / f"project_{project.id}"
        / "vertical"
    )
    temp_dir = Path(settings.MEDIA_ROOT) / "temp" / f"project_{project.id}"
    output_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)

    import cv2
    capture = cv2.VideoCapture(str(source))
    source_width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    source_height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    capture.release()
    if not source_width or not source_height:
        raise RuntimeError("Could not read source video dimensions.")

    output_width, output_height = ASPECT_RATIOS[conversion.aspect_ratio]
    crop_mode = conversion.crop_mode
    settings_json = conversion.tracking_settings or {}
    if crop_mode == "AUTO":
        tracking = track_face(
            source,
            sample_interval=float(settings_json.get("sample_interval", 0.5)),
            selected_face_id=conversion.selected_face_id,
        )
        x_expression = str(_tracked_face_position(
            tracking["times"],
            tracking["positions"],
            source_width,
            source_height,
            conversion.aspect_ratio,
        ))
    elif crop_mode == "LEFT":
        x_expression = str(position_crop_window(
            source_width, source_height, conversion.aspect_ratio, 0.0
        ).x)
    elif crop_mode == "RIGHT":
        x_expression = str(position_crop_window(
            source_width, source_height, conversion.aspect_ratio, 1.0
        ).x)
    else:
        x_expression = str(position_crop_window(
            source_width, source_height, conversion.aspect_ratio,
            conversion.manual_crop_position,
        ).x)

    base_window = position_crop_window(
        source_width, source_height, conversion.aspect_ratio, 0.5
    )
    crop_width = base_window.width
    crop_height = base_window.height
    y_expression = str(position_crop_window(
        source_width, source_height, conversion.aspect_ratio, 0.5
    ).y)

    title = sanitize_filename(clip.clip_title)
    aspect_name = conversion.aspect_ratio.replace(":", "x")
    final_file = output_dir / f"clip_{clip.id:03d}_{title}_{aspect_name}_{crop_mode.lower()}.mp4"
    temp_file = temp_dir / f"{final_file.stem}.tmp.mp4"
    if temp_file.exists():
        temp_file.unlink()

    executable = ffmpeg_executable()
    crop_filter = (
        f"crop=w={crop_width}:h={crop_height}:"
        f"x='max(0,min({source_width-crop_width}\\,{x_expression}))':"
        f"y={y_expression},"
        f"scale={output_width}:{output_height}:force_original_aspect_ratio=decrease,"
        "pad=ceil(iw/2)*2:ceil(ih/2)*2"
    )
    command = [
        executable, "-y", "-i", str(source),
        "-vf", crop_filter,
        "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(temp_file),
    ]
    result = run_ffmpeg(command)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[-4000:] or "Short-form FFmpeg conversion failed.")
    if not temp_file.exists() or temp_file.stat().st_size <= 0:
        raise RuntimeError("Short-form conversion did not create a valid output file.")
    temp_file.replace(final_file)
    conversion.output_video.name = str(final_file.relative_to(settings.MEDIA_ROOT)).replace("\\", "/")
    try:
        thumbnail = generate_thumbnail(
            final_file,
            f"project_{project.id}/short_clips",
            f"clip_{clip.id:03d}_{conversion.aspect_ratio.replace(':', 'x')}",
        )
        conversion.thumbnail.name = str(thumbnail.relative_to(settings.MEDIA_ROOT)).replace("\\", "/")
    except Exception as exc:
        logger.warning("Short-form thumbnail failed for conversion %s: %s", conversion.id, exc)
    return conversion
