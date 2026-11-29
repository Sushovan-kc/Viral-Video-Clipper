import io
import shutil
import zipfile
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core.files.storage import default_storage
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import ProjectCreateForm
from .models import VideoProject, ClipTimestamp, VideoClip
from .services.ffprobe_service import probe_video
from .services.timestamp_service import import_timestamp_file
from .services.timestamp_validator import validate_range


def dashboard(request):
    projects = VideoProject.objects.prefetch_related("clips").order_by("-created_at")
    return render(request, "studio/dashboard.html", {"projects": projects})


def create_project(request):
    form = ProjectCreateForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        project = VideoProject(title=form.cleaned_data["title"], status=VideoProject.Status.VALIDATING)
        project.save()
        try:
            video = form.cleaned_data["video"]
            timestamp_file = form.cleaned_data["timestamp_file"]
            video_name = default_storage.save(f"uploads/project_{project.id}/source_{video.name}", video)
            timestamp_name = default_storage.save(f"uploads/project_{project.id}/timestamps_{timestamp_file.name}", timestamp_file)
            project.source_video.name = video_name
            project.timestamp_file.name = timestamp_name
            project.save(update_fields=["source_video", "timestamp_file", "updated_at"])
            metadata = probe_video(project.source_video.path)
            project.video_duration = metadata["duration"]
            project.video_width = metadata["width"]
            project.video_height = metadata["height"]
            project.frame_rate = metadata["frame_rate"]
            project.video_codec = metadata["video_codec"]
            project.audio_codec = metadata["audio_codec"]
            project.has_audio = metadata["has_audio"]
            project.save(update_fields=["video_duration", "video_width", "video_height", "frame_rate", "video_codec", "audio_codec", "has_audio", "updated_at"])
            import_timestamp_file(project)
            return redirect("clip_review", project_id=project.id)
        except Exception as exc:
            project.status = VideoProject.Status.FAILED
            project.save(update_fields=["status", "updated_at"])
            messages.error(request, str(exc))
    return render(request, "studio/create_project.html", {"form": form})


def clip_review(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    return render(request, "studio/clip_review.html", {"project": project})


@require_POST
def save_clips(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    ids = request.POST.getlist("clip_ids")
    ClipTimestamp.objects.filter(project=project).update(is_selected=False)
    for clip in project.timestamps.all():
        if str(clip.id) in ids:
            clip.is_selected = True
        title = request.POST.get(f"title_{clip.id}", clip.title)
        start_value = request.POST.get(f"start_{clip.id}", str(clip.edited_start_time))
        end_value = request.POST.get(f"end_{clip.id}", str(clip.edited_end_time))
        normalized, error = validate_range(start_value, end_value, project.video_duration)
        if error:
            clip.validation_error = error
            clip.is_selected = False
        else:
            clip.validation_error = ""
            clip.title = title.strip()[:300]
            clip.edited_start_time = normalized[0]
            clip.edited_end_time = normalized[1]
        clip.save()

    manual_titles = request.POST.getlist("manual_title")
    manual_starts = request.POST.getlist("manual_start")
    manual_ends = request.POST.getlist("manual_end")
    next_number = project.timestamps.count() + 1
    for title, start_value, end_value in zip(manual_titles, manual_starts, manual_ends):
        normalized, error = validate_range(start_value, end_value, project.video_duration)
        if error:
            continue
        ClipTimestamp.objects.create(project=project, clip_number=next_number, title=title.strip()[:300],
            original_start_time=start_value, original_end_time=end_value,
            edited_start_time=normalized[0], edited_end_time=normalized[1], is_selected=True, parse_status="MANUAL")
        next_number += 1

    selected_count = project.timestamps.filter(is_selected=True, validation_error="").count()
    if not selected_count:
        messages.error(request, "No valid clips are selected.")
        return redirect("clip_review", project_id=project.id)
    project.status = VideoProject.Status.QUEUED
    project.save(update_fields=["status", "updated_at"])
    project.clips.all().delete()
    return redirect("processing", project_id=project.id)


@require_POST
def add_manual_clip(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    normalized, error = validate_range(request.POST.get("start", ""), request.POST.get("end", ""), project.video_duration)
    if error:
        return JsonResponse({"ok": False, "error": error}, status=400)
    clip = ClipTimestamp.objects.create(project=project, clip_number=project.timestamps.count() + 1,
        title=request.POST.get("title", "").strip()[:300],
        original_start_time=request.POST.get("start", ""), original_end_time=request.POST.get("end", ""),
        edited_start_time=normalized[0], edited_end_time=normalized[1], is_selected=True, parse_status="MANUAL")
    return JsonResponse({"ok": True, "id": clip.id})


@require_POST
def remove_clip(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    get_object_or_404(ClipTimestamp, id=clip_id, project=project).delete()
    return redirect("clip_review", project_id=project.id)


@require_POST
def reset_clip(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(ClipTimestamp, id=clip_id, project=project)
    normalized, error = validate_range(clip.original_start_time, clip.original_end_time, project.video_duration)
    if not error:
        clip.edited_start_time = normalized[0]
        clip.edited_end_time = normalized[1]
        clip.validation_error = ""
        clip.save(update_fields=["edited_start_time", "edited_end_time", "validation_error", "updated_at"])
    return redirect("clip_review", project_id=project.id)


def processing(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    return render(request, "studio/processing.html", {"project": project})


def processing_status(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clips = list(project.clips.all())
    total = len(clips)
    completed = sum(clip.video_status == VideoClip.Status.COMPLETED for clip in clips)
    failed = sum(clip.video_status == VideoClip.Status.FAILED for clip in clips)
    percent = int((completed + failed) * 100 / total) if total else 0
    return JsonResponse({"status": project.status, "total": total, "completed": completed, "failed": failed,
        "percent": percent, "clips": [{"title": clip.clip_title, "video_status": clip.video_status,
        "audio_status": clip.audio_status, "error": clip.error_message} for clip in clips]})


def clip_library(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    return render(request, "studio/clip_library.html", {"project": project, "clips": project.clips.order_by("id")})


def download_file(request, project_id, clip_id, file_type):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    field = clip.video_file if file_type == "video" else clip.audio_file
    if not field:
        return redirect("clip_library", project_id=project.id)
    path = Path(settings.MEDIA_ROOT) / str(field.name)
    if not path.exists():
        return redirect("clip_library", project_id=project.id)
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


def download_all(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for clip in project.clips.all():
            for field in (clip.video_file, clip.audio_file):
                if not field:
                    continue
                path = Path(settings.MEDIA_ROOT) / str(field.name)
                if path.exists():
                    archive.write(path, arcname=path.name)
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename=f"project_{project.id}_clips.zip")


@require_POST
def delete_project(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    for directory in (
        Path(settings.MEDIA_ROOT) / "uploads" / f"project_{project.id}",
        Path(settings.MEDIA_ROOT) / "outputs" / f"project_{project.id}",
        Path(settings.MEDIA_ROOT) / "temp" / f"project_{project.id}",
    ):
        if directory.exists():
            shutil.rmtree(directory)
    project.delete()
    return redirect("dashboard")
