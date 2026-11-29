import logging
from pathlib import Path
import shutil
import tempfile

from django.conf import settings

from studio.utils.ffmpeg_utils import ffmpeg_executable, run_ffmpeg

logger = logging.getLogger(__name__)


def transcribe_clip(source_path, model_name="base", language="auto", processing_device="cpu"):
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "Faster-Whisper is not installed. Install the V2 dependencies before generating subtitles."
        ) from exc

    if model_name not in {"tiny", "base", "small"}:
        raise ValueError("Model must be tiny, base, or small.")
    if processing_device not in {"cpu", "cuda"}:
        raise ValueError("Processing device must be cpu or cuda.")

    if processing_device == "cuda":
        device = "cuda"
        compute_type = "int8_float16"
    else:
        device = "cpu"
        compute_type = "int8"

    if not Path(source_path).exists():
        raise RuntimeError("The extracted clip file is missing.")

    temp_dir = Path(settings.MEDIA_ROOT) / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    wav_path = temp_dir / f"whisper_{Path(source_path).stem}_{abs(hash(str(source_path)))}.wav"
    if wav_path.exists():
        wav_path.unlink()
    audio_command = [
        ffmpeg_executable(),
        "-y",
        "-i",
        str(source_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    audio_result = run_ffmpeg(audio_command)
    if audio_result.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size <= 0:
        raise RuntimeError(
            "Could not extract a 16 kHz mono WAV from the clip for transcription."
            + (f" FFmpeg: {audio_result.stderr.strip()[-2000:]}" if audio_result.stderr else "")
        )

    try:
        model = WhisperModel(model_name, device=device, compute_type=compute_type)
    except Exception as exc:
        if processing_device == "cuda":
            logger.warning("CUDA initialization failed; falling back to CPU: %s", exc)
            try:
                model = WhisperModel(model_name, device="cpu", compute_type="int8")
            except Exception as cpu_exc:
                wav_path.unlink(missing_ok=True)
                raise RuntimeError(
                    f"CUDA and CPU transcription initialization failed: {cpu_exc}"
                ) from cpu_exc
        else:
            wav_path.unlink(missing_ok=True)
            raise RuntimeError(f"Could not load the local Whisper model: {exc}") from exc

    language_arg = None if language in {"", "auto"} else language
    try:
        segments, info = model.transcribe(
            str(wav_path),
            language=language_arg,
            vad_filter=True,
        )
        results = [
            {
                "start": float(segment.start),
                "end": float(segment.end),
                "text": segment.text.strip(),
            }
            for segment in segments
            if segment.text.strip()
        ]
    except Exception as exc:
        raise RuntimeError(f"Subtitle transcription failed: {exc}") from exc
    finally:
        del model
        try:
            wav_path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove temporary Whisper audio file: %s", wav_path)

    if not results:
        raise RuntimeError("No speech segments were detected in the extracted clip.")
    return results
