import re


def parse_timestamp(value):
    text = str(value).strip()
    if not text:
        raise ValueError("Timestamp is missing")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        result = float(text)
    else:
        parts = text.split(":")
        if len(parts) not in (2, 3):
            raise ValueError(f"Invalid timestamp format: {value}")
        if not all(re.fullmatch(r"\d+(?:\.\d+)?", part) for part in parts):
            raise ValueError(f"Invalid timestamp format: {value}")
        numbers = [float(part) for part in parts]
        if len(numbers) == 2:
            result = numbers[0] * 60 + numbers[1]
        else:
            if numbers[1] >= 60 or numbers[2] >= 60:
                raise ValueError(f"Invalid timestamp format: {value}")
            result = numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
    if result < 0:
        raise ValueError("Negative timestamps are not allowed")
    return result


def format_timestamp(seconds):
    seconds = float(seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:06.3f}".replace(".000", "")
    return f"{minutes:02d}:{secs:06.3f}".replace(".000", "")
