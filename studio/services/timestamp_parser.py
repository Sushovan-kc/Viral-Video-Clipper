import re
from studio.utils.timestamp_utils import parse_timestamp


STAMP = r"(?:\d{1,2}:\d{1,2}:\d{1,2}(?:\.\d{1,3})?|\d{1,2}:\d{1,2}(?:\.\d{1,3})?|\d+(?:\.\d+)?)"
RANGE_RE = re.compile(rf"(?P<start>{STAMP})\s*(?:-|–|—|to)\s*(?P<end>{STAMP})", re.I)


def parse_timestamp_file(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        lines = handle.readlines()

    valid = []
    invalid = []
    seen = set()
    for line_number, raw in enumerate(lines, 1):
        text = raw.strip()
        if not text:
            continue
        match = RANGE_RE.search(text)
        if not match:
            invalid.append({"line_number": line_number, "text": text, "reason": "Could not find an unambiguous start/end timestamp range."})
            continue

        try:
            start_original = match.group("start")
            end_original = match.group("end")
            start = parse_timestamp(start_original)
            end = parse_timestamp(end_original)
        except ValueError as exc:
            invalid.append({"line_number": line_number, "text": text, "reason": str(exc)})
            continue

        before = text[:match.start()].strip(" \t|")
        clip_number = None
        clip_match = re.match(r"(?:[-*]\s*)?(?:Clip\s*)?(\d+)\s*(?:[.)|:-]\s*)?", before, re.I)
        if clip_match:
            clip_number = int(clip_match.group(1))
            before = before[clip_match.end():].strip(" \t|:")

        parts = [part.strip() for part in text.split("|")]
        title = ""
        if len(parts) >= 3:
            title = parts[1].strip()
        elif before:
            title = before.strip(" -*")

        if not clip_number:
            clip_number = len(valid) + len(invalid) + 1
        key = (start, end)
        if key in seen:
            invalid.append({"line_number": line_number, "text": text, "reason": "Duplicate timestamp range."})
            continue
        seen.add(key)
        valid.append({
            "clip_number": clip_number,
            "title": title[:300],
            "original_start_time": start_original,
            "original_end_time": end_original,
            "start": start,
            "end": end,
            "source_line_number": line_number,
        })
    return valid, invalid
