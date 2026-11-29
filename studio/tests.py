from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import TestCase

from .models import VideoProject
from .services.timestamp_parser import parse_timestamp_file
from .services.timestamp_validator import validate_range
from .utils.timestamp_utils import parse_timestamp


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
