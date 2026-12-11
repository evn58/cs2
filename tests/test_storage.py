import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class StorageConfigTests(unittest.TestCase):
    def test_storage_environment_moves_only_large_artifacts(self):
        project_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp_dir:
            storage = Path(temp_dir) / "mounted-disk" / "cs2"
            env = os.environ.copy()
            env["CS2_STORAGE_DIR"] = str(storage)
            code = """
import json
from src.config import (
    ARCHIVES_DIR, CACHE_DIR, DATA_DIR, DATABASE_PATH,
    DEMOS_DIR, LAKE_DIR, STORAGE_DIR,
)
print(json.dumps({
    'storage': str(STORAGE_DIR),
    'archives': str(ARCHIVES_DIR),
    'demos': str(DEMOS_DIR),
    'lake': str(LAKE_DIR),
    'cache': str(CACHE_DIR),
    'database': str(DATABASE_PATH),
    'data': str(DATA_DIR),
}))
"""
            result = subprocess.run(
                [sys.executable, "-c", code],
                cwd=project_root,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            paths = json.loads(result.stdout)

            self.assertEqual(paths["storage"], str(storage.resolve()))
            self.assertEqual(paths["archives"], str(storage / "archives"))
            self.assertEqual(paths["demos"], str(storage / "demos"))
            self.assertEqual(paths["lake"], str(storage / "lake"))
            self.assertEqual(paths["cache"], str(project_root / "data" / "cache"))
            self.assertEqual(
                paths["database"],
                str(project_root / "data" / "catalog" / "cs2_pro_demos.sqlite"),
            )
            for name in ("archives", "demos", "lake"):
                self.assertTrue((storage / name).is_dir())


if __name__ == "__main__":
    unittest.main()
