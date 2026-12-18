#!/usr/bin/env python3
"""Retry demos that failed to parse, without touching already-parsed demos.

A failed demo keeps its ``download_url`` in the catalog (needed to re-download),
so instead of deleting the row we reset it back to the pending ``DISCOVERED``
state and clear the stale path bookkeeping. The corrupted/partial ``.dem`` files
and stray archive fragments are removed so the next ``--all`` run re-extracts
them cleanly from a freshly downloaded archive.

The next normal run picks the reset demos up automatically:
    python -m src.tournament_runner --all --keep-demos

Run this script first in the default dry-run mode to preview the report, then
apply with ``--apply``.
"""

import argparse
import logging
import os
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from src.config import ARCHIVES_DIR, CATALOG_DIR, DATABASE_PATH, DEMOS_DIR, setup_logging
from src.db import get_db, get_db_conn

logger = logging.getLogger(__name__)

# Extract-directory names are `match_<match_id>_<team1>_vs_<team2>`.
MATCH_DIR_RE = re.compile(r"^match_(\d+)_")


def classify_failure(error_message: str) -> str:
    """Return a compact human-readable failure bucket for the report."""
    if not error_message:
        return "DISCOVERED (no error)"
    if error_message.startswith("Extraction error: "):
        return "extraction, old code (no detail)"
    if "not a RAR" in error_message:
        return "not-a-RAR (HTML/challenge page)"
    if "read more data" in error_message or ("rc=" in error_message and "unar" in error_message):
        return "truncated RAR5 archive"
    if "Timed out" in error_message:
        return "CDP browser download timeout"
    if "downloads.html" in error_message:
        return "CDP downloads.html rename"
    if "FailedByteRead" in error_message:
        return "truncated .dem (parse FailedByteRead)"
    return error_message[:80]


def build_match_dir_map() -> Dict[int, List[Path]]:
    """Map match_id -> list of retained extraction directories under DEMOS_DIR."""
    mapping: Dict[int, List[Path]] = {}
    demos_root = Path(DEMOS_DIR)
    if not demos_root.exists():
        return mapping
    for root, _dirs, _files in os.walk(demos_root):
        root_path = Path(root)
        m = MATCH_DIR_RE.match(root_path.name)
        if m:
            mapping.setdefault(int(m.group(1)), []).append(root_path)
    return mapping


def backup_database(conn: sqlite3.Connection) -> Path:
    """Create a consistent snapshot of the catalog database via the backup API."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = CATALOG_DIR / "backups" / f"retry_{ts}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / DATABASE_PATH.name
    dst = sqlite3.connect(str(backup_path))
    try:
        conn.backup(dst)
    finally:
        dst.close()
    logger.info("Database backed up to %s", backup_path)
    return backup_path


def collect_failed(conn: sqlite3.Connection) -> List[Dict]:
    """Return all FAILED demos with their match/event ids in demo_id order."""
    rows = conn.execute(
        """
        SELECT d.demo_id, d.match_id, m.event_id, d.error_message,
               d.archive_path, d.extracted_paths_json
        FROM demos d
        JOIN matches m ON d.match_id = m.match_id
        WHERE d.status = 'FAILED'
        ORDER BY d.demo_id
        """
    ).fetchall()
    return [dict(r) for r in rows]


def reset_failed(conn: sqlite3.Connection, demo_ids: List[int]) -> None:
    """Reset FAILED demos back to DISCOVERED and clear stale path bookkeeping."""
    if not demo_ids:
        return
    placeholders = ",".join("?" for _ in demo_ids)
    conn.execute(
        f"""
        UPDATE demos
        SET status = 'DISCOVERED',
            archive_path = NULL,
            extracted_paths_json = NULL,
            error_message = NULL,
            updated_at = CURRENT_TIMESTAMP
        WHERE demo_id IN ({placeholders})
        """,
        demo_ids,
    )


def collect_stray_archive_files() -> List[Path]:
    """List stray archive fragments (incomplete browser downloads, challenge pages)."""
    stray: List[Path] = []
    patterns = ("*.crdownload", "*.part", "downloads.html")
    for pattern in patterns:
        stray.extend(ARCHIVES_DIR.glob(pattern))
    return sorted(stray)


def run(apply: bool) -> None:
    with get_db_conn() as conn:
        failed = collect_failed(conn)
        if not failed:
            print("No FAILED demos found in the catalog. Nothing to do.")
            return

        match_dir_map = build_match_dir_map()
        stray_files = collect_stray_archive_files()

        # Which retained extraction dirs belong to a failed demo?
        match_ids = {f["match_id"] for f in failed}
        failed_dirs: Dict[int, List[Path]] = {
            mid: dirs for mid, dirs in match_dir_map.items() if mid in match_ids
        }

        # ---- report ----
        from collections import Counter

        buckets = Counter(classify_failure(f["error_message"]) for f in failed)
        print("=" * 78)
        print("FAILED demos by reason:")
        for bucket, cnt in buckets.most_common():
            print(f"  {bucket:<45} {cnt:>4}")
        print(f"  {'TOTAL FAILED':<45} {len(failed):>4}")
        demos_with_dirs = sum(1 for f in failed if f["match_id"] in failed_dirs)
        print(f"  demos with retained .dem dirs: {demos_with_dirs}")
        print(f"  stray archive fragments      : {len(stray_files)}")
        print("=" * 78)

        demo_ids = [f["demo_id"] for f in failed]
        if not apply:
            print("\n[DRY RUN] Would reset %d demos to DISCOVERED:" % len(demo_ids))
            print("  demo_ids:", demo_ids)
            print("\n[DRY RUN] Would delete retained .dem dirs:")
            for mid, dirs in sorted(failed_dirs.items()):
                for d in dirs:
                    print("  -", d)
            print("\n[DRY RUN] Would delete stray archive files:")
            for p in stray_files:
                print("  -", p)
            print("\nRun with --apply to perform these changes.")
            return

        # ---- apply ----
        backup_database(conn)
        reset_failed(conn, demo_ids)
        conn.commit()
        print("Reset %d demos to DISCOVERED." % len(demo_ids))

        # Remove retained (likely corrupt/partial) .dem extraction directories.
        removed_dirs = 0
        for mid, dirs in sorted(failed_dirs.items()):
            for d in dirs:
                if d.exists():
                    shutil.rmtree(d)
                    removed_dirs += 1
                    logger.info("Removed corrupt extraction dir: %s", d)
        print(f"Removed {removed_dirs} retained .dem extraction directories.")

        # Remove stray archive fragments.
        removed_stray = 0
        for p in stray_files:
            if p.exists():
                p.unlink()
                removed_stray += 1
                logger.info("Removed stray archive file: %s", p)
        print(f"Removed {removed_stray} stray archive fragments.")

        print(
            "\nDone. Re-run with:\n"
            "  python -m src.tournament_runner --all --keep-demos\n"
            "Already-parsed demos are left untouched (no --force)."
        )


if __name__ == "__main__":
    setup_logging()
    parser = argparse.ArgumentParser(
        description="Reset FAILED demos to DISCOVERED and clean corrupt/partial files."
    )
    parser.add_argument("--apply", action="store_true", help="Actually apply changes (default is dry run)")
    args = parser.parse_args()
    run(apply=args.apply)
