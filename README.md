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

## Tests

```powershell
python manage.py test
```
