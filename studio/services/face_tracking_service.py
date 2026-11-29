import logging
import shutil

import cv2

from .crop_service import smooth_positions

logger = logging.getLogger(__name__)


def detect_faces(frame):
    try:
        import mediapipe as mp
        if hasattr(mp, "solutions"):
            mp_face_detection = mp.solutions.face_detection
            with mp_face_detection.FaceDetection(model_selection=0, min_detection_confidence=0.5) as detector:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                result = detector.process(rgb)
                candidates = []
                if result.detections:
                    height, width = frame.shape[:2]
                    for face_id, detection in enumerate(result.detections):
                        box = detection.location_data.relative_bounding_box
                        candidates.append({
                            "id": face_id,
                            "center_x": (box.xmin + box.width / 2) * width,
                            "center_y": (box.ymin + box.height / 2) * height,
                            "confidence": float(detection.score[0]),
                            "width": box.width * width,
                            "height": box.height * height,
                        })
                return candidates
    except Exception:
        logger.debug("MediaPipe unavailable or incompatible; using OpenCV fallback.")

    cascade_path = getattr(cv2.data, "haarcascades", "")
    cascade_file = f"{cascade_path}/haarcascade_frontalface_default.xml"
    if not cascade_path:
        return []
    detector = cv2.CascadeClassifier(cascade_file)
    if detector.empty():
        return []
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    faces = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5)
    return [
        {
            "id": face_id,
            "center_x": x + width / 2,
            "center_y": y + height / 2,
            "confidence": 0.5,
            "width": width,
            "height": height,
        }
        for face_id, (x, y, width, height) in enumerate(faces)
    ]


def track_face(video_path, sample_interval=0.5, selected_face_id=None):
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError("OpenCV could not open the extracted video.")
    fps = capture.get(cv2.CAP_PROP_FPS) or 30
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = frame_count / fps
    sample_interval = max(0.1, float(sample_interval))
    positions = []
    times = []
    last_position = None
    missed_frames = 0
    selected_candidates = {}

    frame_index = 0
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        timestamp = frame_index / fps
        if frame_index % max(1, round(fps * sample_interval)) == 0:
            candidates = detect_faces(frame)
            if candidates:
                missed_frames = 0
                if selected_face_id is None:
                    selected = max(candidates, key=lambda candidate: candidate["confidence"])
                else:
                    selected = next(
                        (candidate for candidate in candidates if candidate["id"] == selected_face_id),
                        max(candidates, key=lambda candidate: candidate["confidence"]),
                    )
                selected_candidates.setdefault(selected["id"], selected)
                last_position = selected["center_x"] / frame.shape[1]
            else:
                missed_frames += 1
            positions.append(last_position if last_position is not None else 0.5)
            times.append(timestamp)
        frame_index += 1
    capture.release()

    positions = smooth_positions(positions, alpha=0.20)
    return {
        "times": times,
        "positions": positions,
        "duration": duration,
        "candidates": list(selected_candidates.values()),
    }
