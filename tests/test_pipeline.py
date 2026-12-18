import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from src.config import STORAGE_DIR
from src.pipeline import (
    _archive_file_missing,
    _extracted_files_missing,
    check_disk_space,
    fetch_pending_demos,
    run_pipeline,
)


class PipelineRetentionTests(unittest.TestCase):
    def test_missing_file_helpers(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            demo = Path(temp_dir) / "map.dem"
            archive = Path(temp_dir) / "match.rar"
            self.assertTrue(_extracted_files_missing(None))
            self.assertTrue(_extracted_files_missing("not-json"))
            self.assertTrue(_extracted_files_missing(json.dumps([str(demo)])))
            self.assertTrue(_archive_file_missing(str(archive)))

            demo.write_bytes(b"demo")
            archive.write_bytes(b"archive")
            self.assertFalse(_extracted_files_missing(json.dumps([str(demo)])))
            self.assertFalse(_archive_file_missing(str(archive)))

    def test_recovery_skips_parsed_demo_only_when_dem_exists(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            demo = Path(temp_dir) / "map.dem"
            demo.write_bytes(b"demo")
            rows = [
                {
                    "demo_id": 1,
                    "status": "PARSED",
                    "archive_path": None,
                    "extracted_paths_json": json.dumps([str(demo)]),
                },
                {
                    "demo_id": 2,
                    "status": "DISCOVERED",
                    "archive_path": None,
                    "extracted_paths_json": None,
                },
            ]
            connection = MagicMock()
            connection.execute.return_value.fetchall.return_value = rows
            with patch("src.pipeline.get_db_conn") as get_db_conn:
                get_db_conn.return_value.__enter__.return_value = connection
                retained = fetch_pending_demos(recover_missing_demos=True)
                demo.unlink()
                missing = fetch_pending_demos(recover_missing_demos=True)

        self.assertEqual([row["demo_id"] for row in retained], [2])
        self.assertEqual([row["demo_id"] for row in missing], [1, 2])

    def test_run_pipeline_enables_recovery_from_retention_flags(self):
        with patch("src.pipeline.init_db"), patch(
            "src.pipeline.fetch_pending_demos", return_value=[]
        ) as fetch:
            run_pipeline(keep_demos=True, keep_archives=False, dry_run=True)

        self.assertTrue(fetch.call_args.kwargs["recover_missing_demos"])
        self.assertFalse(fetch.call_args.kwargs["recover_missing_archives"])

    def test_disk_check_defaults_to_configured_storage(self):
        with patch("src.pipeline.shutil.disk_usage") as disk_usage:
            disk_usage.return_value.free = 3 * 1024 * 1024 * 1024
            check_disk_space()

        disk_usage.assert_called_once_with(STORAGE_DIR)


if __name__ == "__main__":
    unittest.main()
