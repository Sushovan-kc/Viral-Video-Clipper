import io
import shutil
import zipfile
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core.files.storage import default_storage
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import ProjectCreateForm
from .models import (
    VideoProject,
    ClipTimestamp,
    VideoClip,
    ShortFormConversion,
    SubtitleJob,
    SubtitleFile,
    SubtitleSegment,
)
from .services.ffprobe_service import probe_video
from .services.timestamp_service import import_timestamp_file
from .services.timestamp_validator import validate_range
from .services.crop_service import ASPECT_RATIOS, validate_aspect_ratio
from .services.crop_service import position_crop_window
from .services.face_tracking_service import track_face
from .services.subtitle_service import generate_srt, generate_vtt
from .services.subtitle_service import parse_srt_file


def dashboard(request):
    projects = VideoProject.objects.prefetch_related(
        "clips",
        "clips__short_conversions",
        "clips__subtitle_files",
    ).order_by("-updated_at")
    search = request.GET.get("q", "").strip()
    if search:
        projects = projects.filter(title__icontains=search)
    for project in projects:
        project.completed_clip_count = project.clips.filter(
            video_status=VideoClip.Status.COMPLETED
        ).count()
        project.short_count = ShortFormConversion.objects.filter(
            clip__project=project,
            status=ShortFormConversion.Status.COMPLETED,
        ).count()
        project.subtitle_count = SubtitleFile.objects.filter(project=project).count()
    all_clips = VideoClip.objects.filter(project__in=projects)
    stats = {
        "projects": projects.count(),
        "clips": all_clips.count(),
        "shorts": ShortFormConversion.objects.filter(
            clip__project__in=projects,
            status=ShortFormConversion.Status.COMPLETED,
        ).count(),
        "subtitles": SubtitleFile.objects.filter(project__in=projects).count(),
    }
    return render(request, "studio/dashboard.html", {"projects": projects, "stats": stats})


def create_project(request):
    form = ProjectCreateForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        project = VideoProject(title=form.cleaned_data["title"], status=VideoProject.Status.VALIDATING)
        project.save()
        try:
            video = form.cleaned_data["video"]
            timestamp_file = form.cleaned_data["timestamp_file"]
            full_video_srt = form.cleaned_data.get("full_video_srt")
            video_name = default_storage.save(f"uploads/project_{project.id}/source_{video.name}", video)
            timestamp_name = default_storage.save(f"uploads/project_{project.id}/timestamps_{timestamp_file.name}", timestamp_file)
            project.source_video.name = video_name
            project.timestamp_file.name = timestamp_name
            if full_video_srt:
                srt_name = default_storage.save(
                    f"uploads/project_{project.id}/full_video_subtitles_{full_video_srt.name}",
                    full_video_srt,
                )
                project.full_video_srt.name = srt_name
            project.save(update_fields=["source_video", "timestamp_file", "full_video_srt", "updated_at"])
            metadata = probe_video(project.source_video.path)
            project.video_duration = metadata["duration"]
            project.video_width = metadata["width"]
            project.video_height = metadata["height"]
            project.frame_rate = metadata["frame_rate"]
            project.video_codec = metadata["video_codec"]
            project.audio_codec = metadata["audio_codec"]
            project.has_audio = metadata["has_audio"]
            project.save(update_fields=["video_duration", "video_width", "video_height", "frame_rate", "video_codec", "audio_codec", "has_audio", "updated_at"])
            if project.full_video_srt:
                try:
                    _segments, invalid_entries = parse_srt_file(project.full_video_srt.path)
                    if invalid_entries:
                        project.srt_validation_status = "VALID_WITH_ERRORS"
                        project.srt_validation_error = "; ".join(
                            f"Entry {entry['block']}: {entry['reason']}"
                            for entry in invalid_entries[:20]
                        )
                    else:
                        project.srt_validation_status = "VALID"
                        project.srt_validation_error = ""
                except Exception as exc:
                    project.srt_validation_status = "INVALID"
                    project.srt_validation_error = str(exc)
                    project.full_video_srt = None
            project.save(update_fields=[
                "full_video_srt",
                "srt_validation_status",
                "srt_validation_error",
                "updated_at",
            ])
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
    clips = project.clips.filter(video_status=VideoClip.Status.COMPLETED).select_related(
        "clip_timestamp"
    ).prefetch_related(
        "short_conversions",
        "subtitle_jobs",
        "subtitle_files",
    )
    search = request.GET.get("q", "").strip()
    sort = request.GET.get("sort", "number")
    filter_type = request.GET.get("filter", "all")
    if search:
        clips = clips.filter(clip_title__icontains=search)
    if filter_type == "shorts":
        clips = clips.filter(short_conversions__status=ShortFormConversion.Status.COMPLETED).distinct()
    elif filter_type == "subtitles":
        clips = clips.filter(subtitle_files__status=SubtitleFile.Status.COMPLETED).distinct()
    if sort == "title":
        clips = clips.order_by("clip_title")
    elif sort == "duration":
        clips = clips.order_by("-duration")
    elif sort == "recent":
        clips = clips.order_by("-created_at")
    else:
        clips = clips.order_by("id")
    return render(request, "studio/clip_library.html", {
        "project": project,
        "clips": clips,
        "sort": sort,
        "filter": filter_type,
        "search": search,
    })


def clip_detail(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(
        VideoClip.objects.select_related("clip_timestamp").prefetch_related(
            "short_conversions",
            "subtitle_jobs",
            "subtitle_files",
        ),
        id=clip_id,
        project=project,
    )
    return render(request, "studio/clip_detail.html", {
        "project": project,
        "clip": clip,
    })


def short_clips(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    conversions = ShortFormConversion.objects.select_related("clip").filter(
        clip__project=project,
        status=ShortFormConversion.Status.COMPLETED,
        output_video__isnull=False,
    ).exclude(output_video="")
    aspect_ratio = request.GET.get("aspect_ratio")
    filter_type = request.GET.get("filter")
    sort = request.GET.get("sort", "recent")
    if aspect_ratio:
        conversions = conversions.filter(aspect_ratio=aspect_ratio)
    if filter_type == "clip":
        clip_id = request.GET.get("clip")
        if clip_id:
            conversions = conversions.filter(clip_id=clip_id)
    if filter_type == "subtitles":
        conversions = conversions.filter(clip__subtitle_files__status=SubtitleFile.Status.COMPLETED).distinct()
    if sort == "clip":
        conversions = conversions.order_by("clip_id", "-created_at")
    else:
        conversions = conversions.order_by("-created_at")
    return render(request, "studio/short_clips.html", {
        "project": project,
        "conversions": conversions,
        "clips": project.clips.all(),
        "aspect_ratio": aspect_ratio,
        "filter": filter_type,
        "sort": sort,
    })


def subtitles(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    subtitle_files = SubtitleFile.objects.select_related("clip").filter(project=project)
    format_type = request.GET.get("format")
    source_type = request.GET.get("source")
    clip_id = request.GET.get("clip")
    sort = request.GET.get("sort", "recent")
    if format_type:
        subtitle_files = subtitle_files.filter(format=format_type.upper())
    if source_type:
        subtitle_files = subtitle_files.filter(source_type=source_type.upper())
    if clip_id:
        subtitle_files = subtitle_files.filter(clip_id=clip_id)
    if sort == "clip":
        subtitle_files = subtitle_files.order_by("clip_id", "-created_at")
    else:
        subtitle_files = subtitle_files.order_by("-created_at")
    return render(request, "studio/subtitles.html", {
        "project": project,
        "subtitle_files": subtitle_files,
        "clips": project.clips.all(),
        "format": format_type,
        "source": source_type,
        "clip": clip_id,
        "sort": sort,
    })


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
    safe_project_name = "".join(
        character if character.isalnum() or character in "._- " else "_"
        for character in project.title
    ).strip()[:80] or f"Project_{project.id}"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for clip in project.clips.all():
            clip_number = clip.clip_timestamp.clip_number if clip.clip_timestamp else clip.id
            clip_folder = f"Clip_{clip_number:03d}"
            if clip.video_file:
                path = Path(settings.MEDIA_ROOT) / str(clip.video_file.name)
                if path.exists():
                    archive.write(path, arcname=f"{safe_project_name}/Original_Clips/{clip_folder}/{path.name}")
            if clip.audio_file:
                path = Path(settings.MEDIA_ROOT) / str(clip.audio_file.name)
                if path.exists():
                    archive.write(path, arcname=f"{safe_project_name}/Audio/{clip_folder}/{path.name}")
            for conversion in clip.short_conversions.filter(status=ShortFormConversion.Status.COMPLETED):
                if conversion.output_video:
                    path = Path(settings.MEDIA_ROOT) / str(conversion.output_video.name)
                    if path.exists():
                        aspect_folder = conversion.aspect_ratio.replace(":", "x")
                        archive.write(
                            path,
                            arcname=f"{safe_project_name}/Short_Clips/{aspect_folder}/{clip_folder}/{path.name}",
                        )
            for subtitle in clip.subtitle_files.filter(status=SubtitleFile.Status.COMPLETED):
                if subtitle.file:
                    path = Path(settings.MEDIA_ROOT) / str(subtitle.file.name)
                    if path.exists():
                        archive.write(
                            path,
                            arcname=f"{safe_project_name}/Subtitles/{clip_folder}/{path.name}",
                        )
    output.seek(0)
    filename = f"{safe_project_name}_outputs.zip"
    return FileResponse(output, as_attachment=True, filename=filename)


@require_POST
def download_clip_media(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for field in (clip.video_file, clip.audio_file):
            if field:
                path = Path(settings.MEDIA_ROOT) / str(field.name)
                if not field:
                    continue
                if path.exists():
                    archive.write(path, arcname=path.name)
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename=f"clip_{clip.id}_video_audio.zip")


def download_conversion(request, project_id, clip_id, conversion_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    conversion = get_object_or_404(ShortFormConversion, id=conversion_id, clip=clip)
    if not conversion.output_video:
        return redirect("clip_detail", project_id=project.id, clip_id=clip.id)
    path = Path(settings.MEDIA_ROOT) / str(conversion.output_video.name)
    if not path.exists():
        return redirect("clip_detail", project_id=project.id, clip_id=clip.id)
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


@require_POST
def download_conversion_with_subtitle(request, project_id, clip_id, conversion_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    conversion = get_object_or_404(ShortFormConversion, id=conversion_id, clip=clip)
    format_type = request.POST.get("format", "SRT").upper()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        if conversion.output_video:
            video_path = Path(settings.MEDIA_ROOT) / str(conversion.output_video.name)
            if video_path.exists():
                archive.write(video_path, arcname=video_path.name)
        subtitle = clip.subtitle_files.filter(format=format_type, status=SubtitleFile.Status.COMPLETED).order_by("-created_at").first()
        if subtitle and subtitle.file:
            subtitle_path = Path(settings.MEDIA_ROOT) / str(subtitle.file.name)
            if subtitle_path.exists():
                archive.write(subtitle_path, arcname=subtitle_path.name)
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename=f"clip_{clip.id}_{conversion.aspect_ratio.replace(':', 'x')}_with_subtitles.zip")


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


@require_POST
def rename_project(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    title = request.POST.get("title", "").strip()[:200]
    if title:
        project.title = title
        project.save(update_fields=["title", "updated_at"])
    return redirect("dashboard")


def project_details(request, project_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clips = project.clips.select_related("clip_timestamp").prefetch_related(
        "short_conversions",
        "subtitle_jobs",
        "subtitle_files",
    )
    return render(request, "studio/project_details.html", {
        "project": project,
        "clips": clips,
    })


@require_POST
def rename_clip(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    title = request.POST.get("title", "").strip()[:300]
    if title:
        clip.clip_title = title
        clip.save(update_fields=["clip_title", "updated_at"])
    return redirect("clip_library", project_id=project.id)


@require_POST
def delete_clip(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    for field in (clip.video_file, clip.audio_file):
        if field:
            path = Path(settings.MEDIA_ROOT) / str(field.name)
            if path.exists():
                path.unlink(missing_ok=True)
    for conversion in clip.short_conversions.all():
        if conversion.output_video:
            path = Path(settings.MEDIA_ROOT) / str(conversion.output_video.name)
            if path.exists():
                path.unlink(missing_ok=True)
    for subtitle in clip.subtitle_files.all():
        if subtitle.file:
            path = Path(settings.MEDIA_ROOT) / str(subtitle.file.name)
            if path.exists():
                path.unlink(missing_ok=True)
    clip.delete()
    return redirect("clip_library", project_id=project.id)


@require_POST
def delete_converted_video(request, project_id, clip_id, conversion_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    conversion = get_object_or_404(ShortFormConversion, id=conversion_id, clip=clip)
    if conversion.output_video:
        path = Path(settings.MEDIA_ROOT) / str(conversion.output_video.name)
        if path.exists():
            path.unlink(missing_ok=True)
        conversion.output_video = ""
    conversion.status = ShortFormConversion.Status.SKIPPED
    conversion.progress = 0
    conversion.save(update_fields=["output_video", "status", "progress", "updated_at"])
    return redirect("clip_library", project_id=project.id)


@require_POST
def delete_subtitle_file(request, project_id, clip_id, subtitle_file_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    subtitle = get_object_or_404(SubtitleFile, id=subtitle_file_id, project=project, clip=clip)
    if subtitle.file:
        path = Path(settings.MEDIA_ROOT) / str(subtitle.file.name)
        if path.exists():
            path.unlink(missing_ok=True)
    subtitle.delete()
    return redirect("clip_library", project_id=project.id)


def download_subtitle_file(request, project_id, clip_id, subtitle_file_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    subtitle = get_object_or_404(SubtitleFile, id=subtitle_file_id, project=project, clip=clip)
    if not subtitle.file:
        return redirect("clip_library", project_id=project.id)
    path = Path(settings.MEDIA_ROOT) / str(subtitle.file.name)
    if not path.exists():
        return redirect("clip_library", project_id=project.id)
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


def conversion_status(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    conversion = clip.short_conversions.order_by("-created_at", "-id").first()
    if not conversion:
        return JsonResponse({"status": "NOT_STARTED", "progress": 0})
    return JsonResponse({
        "status": conversion.status,
        "progress": conversion.progress,
        "error": conversion.error_message,
        "output": conversion.output_video.url if conversion.output_video else None,
    })


def short_form(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project, video_status=VideoClip.Status.COMPLETED)

    candidates = []
    if request.method == "GET":
        try:
            source = Path(settings.MEDIA_ROOT) / str(clip.video_file.name)
            tracking = track_face(source, sample_interval=1.0)
            candidates = tracking["candidates"]
        except Exception:
            candidates = []

    if request.method == "POST":
        aspect_ratio = request.POST.get("aspect_ratio", "9:16")
        crop_mode = request.POST.get("crop_mode", "AUTO").upper()
        try:
            validate_aspect_ratio(aspect_ratio)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("short_form", project_id=project.id, clip_id=clip.id)
        if crop_mode not in {"AUTO", "CENTER", "LEFT", "RIGHT", "MANUAL"}:
            messages.error(request, "Invalid crop mode.")
            return redirect("short_form", project_id=project.id, clip_id=clip.id)
        manual_position = max(0.0, min(1.0, float(request.POST.get("manual_crop_position", "0.5"))))
        selected_face = request.POST.get("selected_face_id")
        selected_face_id = int(selected_face) if selected_face and selected_face.isdigit() else None
        sample_interval = max(0.1, min(5.0, float(request.POST.get("sample_interval", "0.5"))))
        conversion = ShortFormConversion.objects.create(
            clip=clip,
            aspect_ratio=aspect_ratio,
            output_width=ASPECT_RATIOS[aspect_ratio][0],
            output_height=ASPECT_RATIOS[aspect_ratio][1],
            crop_mode=crop_mode,
            selected_face_id=selected_face_id,
            manual_crop_position=manual_position,
            tracking_settings={
                "sample_interval": sample_interval,
                "smoothing_alpha": 0.20,
            },
            status=ShortFormConversion.Status.PENDING,
        )
        return redirect("processing_v2", project_id=project.id, clip_id=clip.id, job_type="conversion", job_id=conversion.id)

    return render(request, "studio/short_form.html", {
        "project": project,
        "clip": clip,
        "aspect_ratios": ASPECT_RATIOS,
        "candidates": candidates,
        "conversions": clip.short_conversions.all(),
    })


def short_form_preview(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    source = Path(settings.MEDIA_ROOT) / str(clip.video_file.name)
    if not source.exists():
        return HttpResponse(status=404)

    try:
        import cv2
        capture = cv2.VideoCapture(str(source))
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        frame_index = int(frame_count * max(0.0, min(1.0, float(request.GET.get("position", "0.5")))))
        capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
        ok, frame = capture.read()
        capture.release()
        if not ok:
            return HttpResponse(status=404)

        aspect_ratio = request.GET.get("aspect_ratio", "9:16")
        if aspect_ratio not in ASPECT_RATIOS:
            aspect_ratio = "9:16"
        manual_position = max(0.0, min(1.0, float(request.GET.get("manual_crop_position", "0.5"))))
        height, width = frame.shape[:2]
        window = position_crop_window(width, height, aspect_ratio, manual_position)
        overlay = frame.copy()
        cv2.rectangle(
            overlay,
            (window.x, window.y),
            (window.x + window.width, window.y + window.height),
            (124, 92, 255),
            3,
        )
        _, encoded = cv2.imencode(".jpg", overlay)
        return HttpResponse(encoded.tobytes(), content_type="image/jpeg")
    except Exception as exc:
        return HttpResponse(str(exc), status=500)


def processing_v2(request, project_id, clip_id, job_type, job_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    if job_type == "conversion":
        job = get_object_or_404(ShortFormConversion, id=job_id, clip=clip)
    else:
        job = get_object_or_404(SubtitleJob, id=job_id, clip=clip)
    return render(request, "studio/processing_v2.html", {
        "project": project,
        "clip": clip,
        "job": job,
        "job_type": job_type,
    })


def processing_v2_status(request, project_id, clip_id, job_type, job_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    if job_type == "conversion":
        job = get_object_or_404(ShortFormConversion, id=job_id, clip=clip)
        output_url = job.output_video.url if job.output_video else None
    else:
        job = get_object_or_404(SubtitleJob, id=job_id, clip=clip)
        output_url = None
    return JsonResponse({
        "status": job.status,
        "progress": job.progress,
        "error": job.error_message,
        "output": output_url,
    })


def subtitle_generation(request, project_id, clip_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project, video_status=VideoClip.Status.COMPLETED)
    if request.method == "POST":
        model_name = request.POST.get("model_name", "base").lower()
        language = request.POST.get("language", "auto").lower()
        processing_device = request.POST.get("processing_device", "cpu").lower()
        if model_name not in {"tiny", "base", "small"}:
            messages.error(request, "Unsupported Whisper model.")
            return redirect("subtitle_generation", project_id=project.id, clip_id=clip.id)
        if processing_device not in {"cpu", "cuda"}:
            messages.error(request, "Unsupported processing device.")
            return redirect("subtitle_generation", project_id=project.id, clip_id=clip.id)
        job = SubtitleJob.objects.create(
            clip=clip,
            model_name=model_name,
            language=language,
            processing_device=processing_device,
            status=SubtitleJob.Status.PENDING,
        )
        return redirect("processing_v2", project_id=project.id, clip_id=clip.id, job_type="subtitle", job_id=job.id)
    return render(request, "studio/subtitle_generation.html", {
        "project": project,
        "clip": clip,
        "jobs": clip.subtitle_jobs.all(),
    })


def subtitle_editor(request, project_id, clip_id, job_id):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    job = get_object_or_404(SubtitleJob, id=job_id, clip=clip)
    if request.method == "POST":
        job.segments.all().delete()
        order = 1
        for key in sorted(request.POST.keys()):
            if not key.startswith("text_"):
                continue
            segment_id = key.removeprefix("text_")
            if request.POST.get(f"delete_{segment_id}") == "on":
                continue
            start_value = request.POST.get(f"start_{segment_id}", "")
            end_value = request.POST.get(f"end_{segment_id}", "")
            text = request.POST.get(key, "").strip()
            try:
                start = float(start_value)
                end = float(end_value)
                if start < 0 or end <= start or not text:
                    continue
            except ValueError:
                continue
            job.segments.create(
                start_time=start,
                end_time=end,
                text=text,
                segment_order=order,
            )
            order += 1

        manual_starts = request.POST.getlist("manual_start")
        manual_ends = request.POST.getlist("manual_end")
        manual_texts = request.POST.getlist("manual_text")
        for start_value, end_value, text in zip(manual_starts, manual_ends, manual_texts):
            try:
                start = float(start_value)
                end = float(end_value)
                if start < 0 or end <= start or not text.strip():
                    continue
            except ValueError:
                continue
            job.segments.create(
                start_time=start,
                end_time=end,
                text=text.strip(),
                segment_order=order,
            )
            order += 1

        subtitle_dir = Path(settings.MEDIA_ROOT) / "outputs" / f"project_{project.id}" / "subtitles"
        subtitle_dir.mkdir(parents=True, exist_ok=True)
        base_name = f"clip_{clip.id:03d}_{job.id:03d}"
        segment_dicts = [
            {"start": float(segment.start_time), "end": float(segment.end_time), "text": segment.text}
            for segment in job.segments.all()
        ]
        generate_srt(segment_dicts, subtitle_dir / f"{base_name}.srt")
        generate_vtt(segment_dicts, subtitle_dir / f"{base_name}.vtt")
        messages.success(request, "Subtitle segments and export files updated.")
        return redirect("subtitle_editor", project_id=project.id, clip_id=clip.id, job_id=job.id)
    return render(request, "studio/subtitle_editor.html", {
        "project": project,
        "clip": clip,
        "job": job,
    })


def download_subtitle(request, project_id, clip_id, job_id, file_type):
    project = get_object_or_404(VideoProject, id=project_id)
    clip = get_object_or_404(VideoClip, id=clip_id, project=project)
    job = get_object_or_404(SubtitleJob, id=job_id, clip=clip)
    if file_type not in {"srt", "vtt"}:
        return redirect("subtitle_editor", project_id=project.id, clip_id=clip.id, job_id=job.id)
    path = (
        Path(settings.MEDIA_ROOT)
        / "outputs"
        / f"project_{project.id}"
        / "subtitles"
        / f"clip_{clip.id:03d}_{job.id:03d}.{file_type}"
    )
    if not path.exists():
        return redirect("subtitle_editor", project_id=project.id, clip_id=clip.id, job_id=job.id)
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)
