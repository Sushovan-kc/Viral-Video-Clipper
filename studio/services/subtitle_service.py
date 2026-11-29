import re
from pathlib import Path
from django.conf import settings


def format_srt_timestamp(seconds):
    total_milliseconds = max(0, round(float(seconds) * 1000))
    hours, remainder = divmod(total_milliseconds, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    secs, milliseconds = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{milliseconds:03d}"


def format_vtt_timestamp(seconds):
    total_milliseconds = max(0, round(float(seconds) * 1000))
    hours, remainder = divmod(total_milliseconds, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    secs, milliseconds = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{milliseconds:03d}"


def validate_segments(segments):
    validated = []
    for index, segment in enumerate(segments):
        start = float(segment["start"])
        end = float(segment["end"])
        text = str(segment["text"]).strip()
        if start < 0 or end <= start or not text:
            raise ValueError(f"Invalid subtitle segment at position {index + 1}.")
        validated.append({"start": start, "end": end, "text": text})
    return validated


def generate_srt(segments, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for index, segment in enumerate(validate_segments(segments), 1):
        lines.extend([
            str(index),
            f"{format_srt_timestamp(segment['start'])} --> {format_srt_timestamp(segment['end'])}",
            segment["text"],
            "",
        ])
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    if path.stat().st_size <= 0:
        raise RuntimeError("SRT export did not create a valid file.")
    return path


def generate_vtt(segments, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["WEBVTT", ""]
    for segment in validate_segments(segments):
        lines.extend([
            f"{format_vtt_timestamp(segment['start'])} --> {format_vtt_timestamp(segment['end'])}",
            segment["text"],
            "",
        ])
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    if path.stat().st_size <= 0:
        raise RuntimeError("VTT export did not create a valid file.")
    return path


SRT_TIMESTAMP_RE = re.compile(
    r"^(?P<hour>\d{1,2}):(?P<minute>[0-5]\d):(?P<second>[0-5]\d)"
    r"(?P<separator>[,.])(?P<millisecond>\d{1,3})$"
)


def parse_srt_timestamp(value):
    match = SRT_TIMESTAMP_RE.match(value.strip())
    if not match:
        raise ValueError(f"Invalid SRT timestamp: {value}")
    milliseconds = int(match.group("millisecond").ljust(3, "0"))
    total = (
        int(match.group("hour")) * 3600
        + int(match.group("minute")) * 60
        + int(match.group("second"))
        + milliseconds / 1000
    )
    if total < 0:
        raise ValueError("Negative SRT timestamps are not allowed.")
    return total


def parse_srt_file(path):
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip():
        raise ValueError("The full-video SRT file is empty.")

    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    segments = []
    invalid = []
    for block_number, block in enumerate(blocks, 1):
        lines = block.splitlines()
        if not lines:
            continue
        index = 0
        if re.fullmatch(r"\d+", lines[0].strip()):
            index = 1
        if len(lines) - index < 2:
            invalid.append({
                "block": block_number,
                "text": block,
                "reason": "Missing subtitle timing or text.",
            })
            continue

        timing_match = re.match(
            r"^\s*(.+?)\s*-->\s*(.+?)\s*$",
            lines[index].strip(),
        )
        if not timing_match:
            invalid.append({
                "block": block_number,
                "text": block,
                "reason": "Missing or malformed SRT timestamp separator.",
            })
            continue
        text_lines = lines[index + 1:]
        subtitle_text = "\n".join(text_lines).strip()
        if not subtitle_text:
            invalid.append({
                "block": block_number,
                "text": block,
                "reason": "Subtitle text is empty.",
            })
            continue
        try:
            start = parse_srt_timestamp(timing_match.group(1).strip())
            end = parse_srt_timestamp(timing_match.group(2).strip())
        except ValueError as exc:
            invalid.append({
                "block": block_number,
                "text": block,
                "reason": str(exc),
            })
            continue
        if end <= start:
            invalid.append({
                "block": block_number,
                "text": block,
                "reason": "Subtitle end time must be greater than start time.",
            })
            continue
        segments.append({
            "start": start,
            "end": end,
            "text": subtitle_text,
        })

    if not segments:
        raise ValueError(
            "The SRT file contains no valid subtitle entries."
            + (f" First error: {invalid[0]['reason']}" if invalid else "")
        )
    return segments, invalid


def clip_srt_segments(full_segments, clip_start, clip_end):
    clipped = []
    clip_start = float(clip_start)
    clip_end = float(clip_end)
    if clip_end <= clip_start:
        return clipped
    for segment in full_segments:
        overlap_start = max(float(segment["start"]), clip_start)
        overlap_end = min(float(segment["end"]), clip_end)
        if overlap_start < overlap_end:
            clipped.append({
                "start": overlap_start - clip_start,
                "end": overlap_end - clip_start,
                "text": segment["text"],
            })
    return clipped
