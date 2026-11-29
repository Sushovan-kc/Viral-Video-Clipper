from dataclasses import dataclass


ASPECT_RATIOS = {
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "16:9": (1920, 1080),
}


@dataclass
class CropWindow:
    x: int
    y: int
    width: int
    height: int


def validate_aspect_ratio(aspect_ratio):
    if aspect_ratio not in ASPECT_RATIOS:
        raise ValueError("Unsupported aspect ratio.")
    return ASPECT_RATIOS[aspect_ratio]


def calculate_crop_window(source_width, source_height, aspect_ratio):
    if source_width <= 0 or source_height <= 0:
        raise ValueError("Source dimensions must be positive.")
    target_width, target_height = validate_aspect_ratio(aspect_ratio)
    target_ratio = target_width / target_height
    source_ratio = source_width / source_height

    if source_ratio > target_ratio:
        height = source_height
        width = round(height * target_ratio)
    else:
        width = source_width
        height = round(width / target_ratio)
    width = max(2, min(source_width, width))
    height = max(2, min(source_height, height))
    if width % 2:
        width -= 1
    if height % 2:
        height -= 1
    return validate_crop_window(CropWindow(0, 0, width, height), source_width, source_height)


def validate_crop_window(window, source_width, source_height):
    x = max(0, min(int(window.x), max(0, source_width - int(window.width))))
    y = max(0, min(int(window.y), max(0, source_height - int(window.height))))
    width = max(2, min(int(window.width), source_width))
    height = max(2, min(int(window.height), source_height))
    x = min(x, max(0, source_width - width))
    y = min(y, max(0, source_height - height))
    return CropWindow(x, y, width, height)


def position_crop_window(source_width, source_height, aspect_ratio, position):
    position = max(0.0, min(1.0, float(position)))
    window = calculate_crop_window(source_width, source_height, aspect_ratio)
    x = round((source_width - window.width) * position)
    y = round((source_height - window.height) * 0.5)
    return validate_crop_window(CropWindow(x, y, window.width, window.height), source_width, source_height)


def smooth_positions(positions, alpha=0.25):
    if not positions:
        return []
    smoothed = [float(positions[0])]
    for position in positions[1:]:
        smoothed.append(alpha * float(position) + (1 - alpha) * smoothed[-1])
    return smoothed
