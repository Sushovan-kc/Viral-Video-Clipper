from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import TestCase

from .models import VideoProject
from .models import VideoClip, SubtitleJob, SubtitleSegment, ShortFormConversion
from .services.timestamp_parser import parse_timestamp_file
from .services.timestamp_validator import validate_range
from .utils.timestamp_utils import parse_timestamp
from .services.crop_service import (
    calculate_crop_window,
    position_crop_window,
    smooth_positions,
    validate_crop_window,
)
from .services.subtitle_service import (
    format_srt_timestamp,
    format_vtt_timestamp,
    generate_srt,
    generate_vtt,
    parse_srt_timestamp,
    parse_srt_file,
    clip_srt_segments,
)


class TimestampParserTests(TestCase):
    def test_processing_page_renders_for_queued_project(self):
        project = VideoProject.objects.create(
            title="Processing test",
            source_video="uploads/test.mp4",
            status=VideoProject.Status.QUEUED,
        )
        response = self.client.get(f"/projects/{project.id}/processing/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="percent">0%</strong>')

    def test_supported_formats_and_bom(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "timestamps.txt"
            path.write_text(
                "\ufeffClip 1 | Opening | 01:15 - 01:48\n"
                "2. Discovery | 00:03:20 - 00:04:05\n"
                "75.5 - 108.0\n"
                "00:10:00.125 - 00:10:30.500\n",
                encoding="utf-8",
            )
            valid, invalid = parse_timestamp_file(path)
        self.assertEqual(len(valid), 4)
        self.assertEqual(invalid, [])
        self.assertEqual(valid[0]["title"], "Opening")

    def test_invalid_and_duplicate_entries_report_line_numbers(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "timestamps.txt"
            path.write_text(
                "01:15 - 01:48\n"
                "This line has no timestamps\n"
                "75.0 - 108.0\n",
                encoding="utf-8",
            )
            valid, invalid = parse_timestamp_file(path)
        self.assertEqual(len(valid), 1)
        self.assertEqual(invalid[0]["line_number"], 2)

    def test_timestamp_validation(self):
        self.assertEqual(parse_timestamp("01:15"), 75)
        self.assertEqual(parse_timestamp("00:01:15"), 75)
        normalized, error = validate_range("75.5", "108.0", 120)
        self.assertIsNone(error)
        self.assertEqual(normalized, (75.5, 108.0))
        self.assertIsNotNone(validate_range("-1", "5", 120)[1])
        self.assertIsNotNone(validate_range("10", "10", 120)[1])
        self.assertIsNotNone(validate_range("10", "121", 120)[1])


class Version2Tests(TestCase):
    def setUp(self):
        self.project = VideoProject.objects.create(
            title="V2 test",
            source_video="uploads/project_1/source.mp4",
            status=VideoProject.Status.COMPLETED,
            has_audio=True,
        )
        self.clip = VideoClip.objects.create(
            project=self.project,
            clip_title="Test clip",
            start_time=10,
            end_time=20,
            duration=10,
            video_status=VideoClip.Status.COMPLETED,
            audio_status=VideoClip.Status.COMPLETED,
        )

    def test_crop_calculation_and_smoothing(self):
        window = calculate_crop_window(1920, 1080, "9:16")
        self.assertEqual(window.width, 608)
        self.assertEqual(window.height, 1080)
        left = position_crop_window(1920, 1080, "9:16", 0)
        right = position_crop_window(1920, 1080, "9:16", 1)
        self.assertEqual(left.x, 0)
        self.assertEqual(right.x, 1312)
        bounded = validate_crop_window(
            type("Window", (), {"x": 5000, "y": -10, "width": 700, "height": 500})(),
            1920,
            1080,
        )
        self.assertGreaterEqual(bounded.x, 0)
        self.assertLessEqual(bounded.x + bounded.width, 1920)
        smoothed = smooth_positions([0.1, 0.9, 0.2], alpha=0.5)
        self.assertLess(smoothed[-1], 0.9)

    def test_subtitle_timestamp_and_exports(self):
        self.assertEqual(format_srt_timestamp(65.25), "00:01:05,250")
        self.assertEqual(format_vtt_timestamp(65.25), "00:01:05.250")
        segments = [{"start": 0.0, "end": 2.5, "text": "Hello"}]
        with TemporaryDirectory() as directory:
            srt = generate_srt(segments, Path(directory) / "test.srt")
            vtt = generate_vtt(segments, Path(directory) / "test.vtt")
            self.assertIn("00:00:00,000 --> 00:00:02,500", srt.read_text(encoding="utf-8"))
            self.assertIn("WEBVTT", vtt.read_text(encoding="utf-8"))

    def test_v2_models_and_routes(self):
        conversion = ShortFormConversion.objects.create(
            clip=self.clip,
            aspect_ratio="9:16",
            crop_mode="AUTO",
        )
        job = SubtitleJob.objects.create(
            clip=self.clip,
            model_name="base",
            language="auto",
            processing_device="cpu",
        )
        SubtitleSegment.objects.create(
            subtitle_job=job,
            start_time=0,
            end_time=1.5,
            text="Test",
            segment_order=1,
        )
        response = self.client.get(f"/projects/{self.project.id}/clips/{self.clip.id}/short/")
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/projects/{self.project.id}/clips/{self.clip.id}/subtitles/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(conversion.status, ShortFormConversion.Status.PENDING)

    def test_full_srt_timestamp_parsing_and_clipping(self):
        self.assertEqual(parse_srt_timestamp("00:01:10,000"), 70.0)
        full_segments = [
            {"start": 70.0, "end": 80.0, "text": "First"},
            {"start": 80.5, "end": 88.0, "text": "Second"},
            {"start": 90.0, "end": 95.0, "text": "Outside"},
        ]
        clipped = clip_srt_segments(full_segments, 75.0, 85.0)
        self.assertEqual(clipped[0]["start"], 0.0)
        self.assertEqual(clipped[0]["end"], 5.0)
        self.assertEqual(clipped[1]["start"], 5.5)
        self.assertEqual(clipped[1]["end"], 10.0)

    def test_srt_file_validation_preserves_valid_entries_and_reports_invalid(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "full.srt"
            path.write_text(
                "\ufeff1\n00:00:01,000 --> 00:00:02,000\nHello\n\n"
                "2\nnot a timestamp --> 00:00:04,000\nBad\n",
                encoding="utf-8",
            )
            segments, invalid = parse_srt_file(path)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["text"], "Hello")
        self.assertEqual(len(invalid), 1)
        self.assertIn("Invalid SRT timestamp", invalid[0]["reason"])

    def test_project_and_clip_management_routes(self):
        response = self.client.post(
            f"/projects/{self.project.id}/rename/",
            {"title": "Renamed project"},
        )
        self.assertEqual(response.status_code, 302)
        self.project.refresh_from_db()
        self.assertEqual(self.project.title, "Renamed project")

        response = self.client.post(
            f"/projects/{self.project.id}/clips/{self.clip.id}/rename/",
            {"title": "Renamed clip"},
        )
        self.assertEqual(response.status_code, 302)
        self.clip.refresh_from_db()
        self.assertEqual(self.clip.clip_title, "Renamed clip")

    def test_media_workspace_routes(self):
        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        all_clips = self.client.get(f"/projects/{self.project.id}/library/")
        self.assertEqual(all_clips.status_code, 200)
        detail = self.client.get(f"/projects/{self.project.id}/clips/{self.clip.id}/")
        self.assertEqual(detail.status_code, 200)
        short_clips = self.client.get(f"/projects/{self.project.id}/short-clips/")
        self.assertEqual(short_clips.status_code, 200)
        subtitles = self.client.get(f"/projects/{self.project.id}/subtitles/")
        self.assertEqual(subtitles.status_code, 200)

    def test_short_form_filter_and_crop_are_valid(self):
        from .services.crop_service import calculate_crop_window
        window = calculate_crop_window(1920, 1080, "9:16")
        self.assertEqual(window.width % 2, 0)
        self.assertEqual(window.height % 2, 0)
        conversion = ShortFormConversion.objects.create(
            clip=self.clip,
            aspect_ratio="9:16",
            crop_mode="CENTER",
            status=ShortFormConversion.Status.PENDING,
        )
        self.assertEqual(conversion.status, ShortFormConversion.Status.PENDING)
