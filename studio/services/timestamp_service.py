from django.db import transaction
from studio.models import ClipTimestamp, VideoProject
from .timestamp_parser import parse_timestamp_file
from .timestamp_validator import validate_range


@transaction.atomic
def import_timestamp_file(project):
    valid, invalid = parse_timestamp_file(project.timestamp_file.path)
    duration = float(project.video_duration) if project.video_duration is not None else None
    accepted = []
    ClipTimestamp.objects.filter(project=project).delete()
    for entry in valid:
        normalized, error = validate_range(entry["start"], entry["end"], duration)
        if error:
            invalid.append({"line_number": entry["source_line_number"], "text": f'{entry["original_start_time"]} - {entry["original_end_time"]}', "reason": error})
            continue
        clip = ClipTimestamp.objects.create(
            project=project,
            clip_number=entry["clip_number"],
            title=entry["title"],
            original_start_time=entry["original_start_time"],
            original_end_time=entry["original_end_time"],
            edited_start_time=normalized[0],
            edited_end_time=normalized[1],
            is_selected=True,
            source_line_number=entry["source_line_number"],
            parse_status="VALID",
        )
        accepted.append(clip)
    project.invalid_entries = invalid
    if accepted:
        project.status = VideoProject.Status.READY
    elif invalid:
        project.status = VideoProject.Status.FAILED
    else:
        project.status = VideoProject.Status.READY
    project.save(update_fields=["invalid_entries", "status", "updated_at"])
    return accepted, invalid
