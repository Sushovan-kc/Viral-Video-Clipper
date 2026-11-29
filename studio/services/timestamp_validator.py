from studio.utils.timestamp_utils import parse_timestamp


def validate_range(start_value, end_value, duration, clip_title=""):
    try:
        start = parse_timestamp(start_value) if isinstance(start_value, str) else float(start_value)
        end = parse_timestamp(end_value) if isinstance(end_value, str) else float(end_value)
    except (TypeError, ValueError) as exc:
        return None, str(exc)
    if start < 0 or end < 0:
        return None, "Negative timestamps are not allowed."
    if start >= end:
        return None, "Start time must be less than end time."
    if duration is not None and end > float(duration) + 0.001:
        return None, f"End timestamp exceeds source duration of {float(duration):.3f} seconds."
    return (start, end), None
