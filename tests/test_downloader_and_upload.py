import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib import error

from src import upload_supabase
from src.downloader import _slug, validate_cs2_demo


class ValidateDemoTests(unittest.TestCase):
    def _write(self, content: bytes) -> Path:
        tmp = tempfile.NamedTemporaryFile(suffix=".dem", delete=False)
        tmp.write(content)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_accepts_cs2_header(self):
        self.assertTrue(validate_cs2_demo(self._write(b"PBDEMS2\0" + b"x" * 32)))

    def test_rejects_source1_header_and_tiny_or_missing_files(self):
        self.assertFalse(validate_cs2_demo(self._write(b"HL2DEMO\0" + b"x" * 32)))
        self.assertFalse(validate_cs2_demo(self._write(b"PBDEMS2")))
        self.assertFalse(validate_cs2_demo(Path("/nonexistent/file.dem")))


class SlugTests(unittest.TestCase):
    def test_replaces_non_alphanumerics_and_trims(self):
        self.assertEqual(_slug("IEM Sydney 2023!"), "IEM_Sydney_2023")


class UpsertBatchTests(unittest.TestCase):
    def setUp(self):
        for patcher in (
            patch.object(upload_supabase.time, "sleep"),
            patch.object(upload_supabase, "SUPABASE_URL", "https://example.supabase.co"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_retries_network_error_then_succeeds(self):
        ok = MagicMock()
        ok.__enter__.return_value = ok
        with patch.object(upload_supabase.request, "urlopen", side_effect=[error.URLError("down"), ok]) as urlopen:
            upload_supabase.upsert_batch("cs2_events", "event_id", [{"event_id": 1}])
        self.assertEqual(urlopen.call_count, 2)

    def test_raises_after_all_attempts_fail(self):
        with patch.object(upload_supabase.request, "urlopen", side_effect=error.URLError("down")) as urlopen:
            with self.assertRaises(RuntimeError):
                upload_supabase.upsert_batch("cs2_events", "event_id", [{"event_id": 1}])
        self.assertEqual(urlopen.call_count, upload_supabase.MAX_ATTEMPTS)


if __name__ == "__main__":
    unittest.main()
