# Viral Clipper

Viral Clipper is a local Django application for reviewing externally generated video timestamps and extracting MP4 clips with optional MP3 audio.

## Requirements

- Windows 10/11
- Python 3.10+
- FFmpeg and FFprobe available on `PATH`

## Installation

```powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Start the worker in a second terminal:

```powershell
.\\.venv\\Scripts\\Activate.ps1
python manage.py run_worker
```

Open `http://127.0.0.1:8000/`.

The preferred timestamp format is `Clip 1 | Title | 00:01:15 - 00:01:48`. The parser also supports `MM:SS`, decimal seconds, millisecond timestamps, and optional numbering.

## Version 2 features

The Clip Library can now create separate 9:16, 1:1, 4:5, or 16:9 conversion jobs using center, left, right, manual, or MediaPipe/OpenCV face tracking. Video rendering is performed by FFmpeg and never overwrites the original extracted clip.

The Clip Library can also generate local subtitles with Faster-Whisper. Base is the default model. CPU is the default processing device; CUDA can be selected when a working NVIDIA/CUDA environment is available.

Install the complete V2 dependency set in the active virtual environment:

```powershell
python -m pip install -r requirements.txt
python manage.py migrate
```

For CUDA transcription, install compatible NVIDIA drivers and CUDA libraries for the installed `ctranslate2`/PyTorch environment. GPU transcription is optional; CPU transcription remains available.

## Docker

```powershell
docker compose up --build
```

The Compose setup runs the Django web process and a separate `run_worker` process with shared SQLite and media volumes.

## Project persistence and uploaded subtitles

Projects remain in SQLite and media volumes after navigation or browser refreshes. The dashboard provides Open Project, Rename, Details, and Delete actions.

Project creation optionally accepts a full-video `.srt` file. After extraction, the worker clips overlapping subtitle entries into relative per-clip SRT and VTT files. Uploaded SRT subtitles are separate from Faster-Whisper subtitle versions.

Subtitle generation now extracts the clip to a temporary 16 kHz mono WAV before running Faster-Whisper, which avoids direct-mp4 compatibility failures. CUDA failures fall back to CPU transcription when possible.

## Tests

```powershell
python manage.py test
```
