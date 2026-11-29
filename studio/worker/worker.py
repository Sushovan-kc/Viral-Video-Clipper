import threading
import time
from pathlib import Path

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from studio.models import (
    ShortFormConversion,
    SubtitleJob,
    SubtitleFile,
    SubtitleSegment,
    VideoClip,
    VideoProject,
)
from studio.services.extraction_service import extract_project_clip
from studio.services.short_form_service import convert_to_short
from studio.services.subtitle_service import generate_srt, generate_vtt
from studio.services.subtitle_service import parse_srt_file, clip_srt_segments
from studio.services.transcription_service import transcribe_clip

_stop_event = threading.Event()


def extract_uploaded_srt_for_clip(project, clip):
    if not project.full_video_srt:
        return None
    existing = clip.subtitle_jobs.filter(source_type="UPLOADED_SRT").exists()
    if existing:
        return clip.subtitle_jobs.filter(source_type="UPLOADED_SRT").first()
    full_segments, invalid_entries = parse_srt_file(project.full_video_srt.path)
    clipped = clip_srt_segments(full_segments, clip.start_time, clip.end_time)
    if not clipped:
        return None

    subtitle_dir = (
        Path(settings.MEDIA_ROOT)
        / "outputs"
        / f"project_{project.id}"
        / "subtitles"
        / f"clip_{clip.id:03d}"
    )
    subtitle_dir.mkdir(parents=True, exist_ok=True)
    srt_path = subtitle_dir / f"uploaded_source_{clip.id:03d}.srt"
    vtt_path = subtitle_dir / f"uploaded_source_{clip.id:03d}.vtt"
    generate_srt(clipped, srt_path)
    generate_vtt(clipped, vtt_path)

    job = SubtitleJob.objects.create(
        clip=clip,
        source_type="UPLOADED_SRT",
        model_name="",
        language="",
        processing_device="",
        status=SubtitleJob.Status.COMPLETED,
        progress=100,
        error_message="; ".join(
            f"Entry {entry['block']}: {entry['reason']}"
            for entry in invalid_entries[:20]
        ),
    )
    for order, segment in enumerate(clipped, 1):
        SubtitleSegment.objects.create(
            subtitle_job=job,
            start_time=segment["start"],
            end_time=segment["end"],
            text=segment["text"],
            segment_order=order,
        )

    for path, file_format in ((srt_path, "SRT"), (vtt_path, "VTT")):
        SubtitleFile.objects.create(
            project=project,
            clip=clip,
            source_type="UPLOADED_SRT",
            format=file_format,
            file=str(path.relative_to(settings.MEDIA_ROOT)).replace("\\", "/"),
            status=SubtitleFile.Status.COMPLETED,
        )
    return job


def process_project(project_id):
    close_old_connections()
    try:
        project = VideoProject.objects.get(id=project_id)
        if project.status == VideoProject.Status.PROCESSING:
            return
        project.status = VideoProject.Status.PROCESSING
        project.save(update_fields=["status", "updated_at"])

        outputs = list(project.clips.filter(video_status__in=[
            VideoClip.Status.PENDING,
            VideoClip.Status.PROCESSING,
            VideoClip.Status.FAILED,
        ]))
        if not outputs:
            timestamps = project.timestamps.filter(is_selected=True)
            outputs = []
            for timestamp in timestamps:
                start = float(timestamp.edited_start_time)
                end = float(timestamp.edited_end_time)
                outputs.append(VideoClip.objects.create(
                    project=project,
                    clip_timestamp=timestamp,
                    clip_title=timestamp.title or f"Clip {timestamp.clip_number}",
                    start_time=start,
                    end_time=end,
                    duration=end - start,
                ))

        for clip in outputs:
            if clip.video_status == VideoClip.Status.COMPLETED:
                if project.full_video_srt:
                    try:
                        extract_uploaded_srt_for_clip(project, clip)
                    except Exception as exc:
                        print(
                            f"Uploaded SRT extraction failed for project "
                            f"{project.id}, clip {clip.id}: {exc}"
                        )
                continue
            extract_project_clip(project, clip)
            if clip.video_status == VideoClip.Status.COMPLETED:
                try:
                    extract_uploaded_srt_for_clip(project, clip)
                except Exception as exc:
                    print(
                        f"Uploaded SRT extraction failed for project "
                        f"{project.id}, clip {clip.id}: {exc}"
                    )

        project.refresh_from_db()
        statuses = list(project.clips.values_list("video_status", "audio_status"))
        failures = sum(1 for video_status, _ in statuses if video_status == VideoClip.Status.FAILED)
        project.status = (
            VideoProject.Status.COMPLETED_WITH_ERRORS
            if failures
            else VideoProject.Status.COMPLETED
        )
        project.save(update_fields=["status", "updated_at"])
    except Exception as exc:
        project = VideoProject.objects.filter(id=project_id).first()
        if project:
            project.status = VideoProject.Status.FAILED
            project.save(update_fields=["status", "updated_at"])
        print(f"Worker project {project_id} failed: {exc}")
    finally:
        close_old_connections()


def process_short_conversion(conversion_id):
    close_old_connections()
    conversion = ShortFormConversion.objects.select_related(
        "clip",
        "clip__project",
    ).filter(
        id=conversion_id,
        status=ShortFormConversion.Status.PENDING,
    ).first()
    if not conversion:
        close_old_connections()
        return

    conversion.status = ShortFormConversion.Status.PROCESSING
    conversion.progress = 10
    conversion.error_message = ""
    conversion.save(update_fields=["status", "progress", "error_message", "updated_at"])
    try:
        conversion.progress = 40
        conversion.save(update_fields=["progress", "updated_at"])
        convert_to_short(conversion.clip.project, conversion.clip, conversion)
        conversion.progress = 100
        conversion.status = ShortFormConversion.Status.COMPLETED
        conversion.save(update_fields=["output_video", "thumbnail", "status", "progress", "updated_at"])
    except Exception as exc:
        conversion.status = ShortFormConversion.Status.FAILED
        conversion.progress = 0
        conversion.error_message = str(exc)
        conversion.save(update_fields=["status", "progress", "error_message", "updated_at"])
    finally:
        close_old_connections()


def process_subtitle_job(job_id):
    close_old_connections()
    job = SubtitleJob.objects.select_related(
        "clip",
        "clip__project",
    ).filter(
        id=job_id,
        status=SubtitleJob.Status.PENDING,
    ).first()
    if not job:
        close_old_connections()
        return

    job.status = SubtitleJob.Status.PROCESSING
    job.progress = 10
    job.error_message = ""
    job.save(update_fields=["status", "progress", "error_message", "updated_at"])
    try:
        clip = job.clip
        source = Path(settings.MEDIA_ROOT) / str(clip.video_file.name)
        job.progress = 25
        job.save(update_fields=["progress", "updated_at"])
        segments = transcribe_clip(
            source,
            model_name=job.model_name,
            language=job.language,
            processing_device=job.processing_device,
        )
        job.progress = 80
        job.save(update_fields=["progress", "updated_at"])

        job.segments.all().delete()
        for order, segment in enumerate(segments, 1):
            job.segments.create(
                start_time=segment["start"],
                end_time=segment["end"],
                text=segment["text"],
                segment_order=order,
            )

        subtitle_dir = (
            Path(settings.MEDIA_ROOT)
            / "outputs"
            / f"project_{clip.project_id}"
            / "subtitles"
        )
        subtitle_dir.mkdir(parents=True, exist_ok=True)
        base_name = f"clip_{clip.id:03d}_{job.id:03d}"
        segment_dicts = [
            {"start": segment["start"], "end": segment["end"], "text": segment["text"]}
            for segment in segments
        ]
        generate_srt(segment_dicts, subtitle_dir / f"{base_name}.srt")
        generate_vtt(segment_dicts, subtitle_dir / f"{base_name}.vtt")
        for path, file_format in (
            (subtitle_dir / f"{base_name}.srt", "SRT"),
            (subtitle_dir / f"{base_name}.vtt", "VTT"),
        ):
            SubtitleFile.objects.create(
                project=clip.project,
                clip=clip,
                source_type="WHISPER",
                format=file_format,
                file=str(path.relative_to(settings.MEDIA_ROOT)).replace("\\", "/"),
                status=SubtitleFile.Status.COMPLETED,
            )

        job.progress = 100
        job.status = SubtitleJob.Status.COMPLETED
        job.save(update_fields=["progress", "status", "updated_at"])
    except Exception as exc:
        job.status = SubtitleJob.Status.FAILED
        job.progress = 0
        job.error_message = str(exc)
        job.save(update_fields=["status", "progress", "error_message", "updated_at"])
    finally:
        close_old_connections()


def run_worker(poll_interval=1.0):
    close_old_connections()
    VideoProject.objects.filter(status=VideoProject.Status.PROCESSING).update(
        status=VideoProject.Status.QUEUED,
        updated_at=timezone.now(),
    )
    ShortFormConversion.objects.filter(status=ShortFormConversion.Status.PROCESSING).update(
        status=ShortFormConversion.Status.PENDING,
        progress=0,
        updated_at=timezone.now(),
    )
    SubtitleJob.objects.filter(status=SubtitleJob.Status.PROCESSING).update(
        status=SubtitleJob.Status.PENDING,
        progress=0,
        updated_at=timezone.now(),
    )

    while not _stop_event.is_set():
        close_old_connections()
        conversion = ShortFormConversion.objects.filter(
            status=ShortFormConversion.Status.PENDING
        ).order_by("created_at", "id").first()
        if conversion:
            process_short_conversion(conversion.id)
            continue

        subtitle_job = SubtitleJob.objects.filter(
            status=SubtitleJob.Status.PENDING
        ).order_by("created_at", "id").first()
        if subtitle_job:
            process_subtitle_job(subtitle_job.id)
            continue

        project = VideoProject.objects.filter(
            status=VideoProject.Status.QUEUED
        ).order_by("updated_at", "id").first()
        if project:
            process_project(project.id)
        else:
            time.sleep(poll_interval)
    close_old_connections()
