import threading
import time
from django.db import close_old_connections
from django.utils import timezone

from studio.models import VideoProject, ClipTimestamp, VideoClip
from studio.services.extraction_service import extract_project_clip
from studio.services.timestamp_validator import validate_range

_stop_event = threading.Event()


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
                continue
            extract_project_clip(project, clip)

        project.refresh_from_db()
        statuses = list(project.clips.values_list("video_status", "audio_status"))
        failures = sum(1 for video_status, _ in statuses if video_status == VideoClip.Status.FAILED)
        if failures:
            project.status = VideoProject.Status.COMPLETED_WITH_ERRORS
        else:
            project.status = VideoProject.Status.COMPLETED
        project.save(update_fields=["status", "updated_at"])
    except Exception as exc:
        project = VideoProject.objects.filter(id=project_id).first()
        if project:
            project.status = VideoProject.Status.FAILED
            project.save(update_fields=["status", "updated_at"])
        print(f"Worker project {project_id} failed: {exc}")
    finally:
        close_old_connections()


def run_worker(poll_interval=1.0):
    close_old_connections()
    VideoProject.objects.filter(status=VideoProject.Status.PROCESSING).update(
        status=VideoProject.Status.QUEUED, updated_at=timezone.now()
    )

    while not _stop_event.is_set():
        close_old_connections()
        project = (VideoProject.objects
                   .filter(status=VideoProject.Status.QUEUED)
                   .order_by("updated_at", "id").first())
        if project:
            process_project(project.id)
        else:
            time.sleep(poll_interval)
    close_old_connections()
