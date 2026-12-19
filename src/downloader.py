"""Streaming demo downloader and unar extractor with CS2 Source 2 validation."""
import argparse
import json
import logging
import subprocess
import time
from pathlib import Path
from typing import List, Optional

from src.config import (
    ARCHIVES_DIR,
    DEMOS_DIR,
    LSAR_PATH,
    SEVEN_ZIP_PATH,
    UNAR_PATH,
    UNRAR_PATH,
    setup_logging,
)
from src.db import get_db, get_db_conn
from src.utils.browser_downloader import download_via_cdp
from src.utils.client import StealthHLTVClient

logger = logging.getLogger(__name__)


def _slug(text: str) -> str:
    """Make text safe for file names: non-alphanumerics become '_'."""
    return "".join(c if c.isalnum() else "_" for c in text).strip("_")


def validate_cs2_demo(dem_path: Path) -> bool:
    """Verify that a .dem file has the CS2 Source 2 protobuf magic header (PBDEMS2\\0)."""
    if not dem_path.exists() or dem_path.stat().st_size < 16:
        return False
    with open(dem_path, "rb") as f:
        header = f.read(8)
    return header.startswith(b"PBDEMS2")


def _validate_downloaded_archive(path: Path) -> None:
    """Refuse empty or non-RAR downloads (truncated file / HTML challenge page)."""
    if not path.exists() or path.stat().st_size == 0:
        raise RuntimeError(f"Downloaded archive is empty: {path.name}")
    if not _has_rar_signature(path):
        raise RuntimeError(
            f"Downloaded file {path.name} is not a RAR archive (bad signature); "
            f"likely truncated or an HTML/challenge page"
        )
    if not verify_archive_integrity(path):
        raise RuntimeError(
            f"Downloaded archive {path.name} failed integrity check (corrupt/truncated)"
        )


def verify_archive_integrity(path: Path) -> bool:
    """Verify a downloaded archive is complete and uncorrupted.

    Tries, in order of reliability: ``unrar t``, 7-Zip's ``t``, then ``lsar -t``.
    ``unrar`` is the reference RAR tool and avoids 7-Zip's false negatives on some
    valid HLTV RAR archives.
    """
    candidates = []
    if UNRAR_PATH:
        candidates.append([UNRAR_PATH, "t", str(path)])
    if SEVEN_ZIP_PATH:
        candidates.append([SEVEN_ZIP_PATH, "t", str(path)])
    if LSAR_PATH:
        candidates.append([LSAR_PATH, "-t", str(path)])
    if not candidates:
        return True  # no integrity tool available

    for cmd in candidates:
        try:
            result = subprocess.run(cmd, capture_output=True, text=True)
        except OSError as exc:
            logger.warning("Integrity tool %s failed to run: %s", Path(cmd[0]).name, exc)
            continue
        if result.returncode == 0:
            return True
        logger.warning(
            "Archive integrity check failed with %s: rc=%d (%s)",
            Path(cmd[0]).name,
            result.returncode,
            (result.stdout + result.stderr).strip()[:200],
        )
    return False


def _has_rar_signature(path: Path) -> bool:
    """Check the RAR4 (Rar!\\x1a\\x07\\x00) / RAR5 (Rar!\\x1a\\x07\\x01\\x00) magic bytes."""
    with open(path, "rb") as f:
        return f.read(7).startswith(b"Rar!\x1a\x07")


def download_demo_archive(demo_id: int, client: Optional[StealthHLTVClient] = None) -> Path:
    """Stream a demo archive from HLTV/R2; detect truncation and retry via CDP.

    A successful download is validated against ``content-length`` (when present)
    and the RAR magic signature before being recorded. Truncated or non-RAR
    results are discarded and retried through the browser (CDP) fallback.
    """
    close_client_at_end = False
    if client is None:
        client = StealthHLTVClient()
        close_client_at_end = True

    def mark_downloaded() -> Path:
        logger.info("[COMPLETE] Downloaded %s (%.1f MB)", archive_path.name,
                    archive_path.stat().st_size / (1024 * 1024))
        with get_db_conn() as conn:
            conn.execute(
                "UPDATE demos SET status = 'DOWNLOADED', archive_path = ?, updated_at = CURRENT_TIMESTAMP WHERE demo_id = ?",
                (str(archive_path), demo_id),
            )
            conn.commit()
        return archive_path

    try:
        with get_db_conn() as conn:
            row = conn.execute("""
                SELECT d.demo_id, d.match_id, d.download_url, d.status,
                       m.event_id, m.team1, m.team2, m.format, m.url as match_url,
                       e.name as event_name
                FROM demos d
                JOIN matches m ON d.match_id = m.match_id
                JOIN events e ON m.event_id = e.event_id
                WHERE d.demo_id = ?
            """, (demo_id,)).fetchone()

        if not row:
            raise ValueError(f"Demo ID {demo_id} not found in database!")

        filename = f"{row['event_id']}_{row['match_id']}_{demo_id}_{_slug(row['team1'])}_vs_{_slug(row['team2'])}.rar"
        archive_path = ARCHIVES_DIR / filename
        part_path = ARCHIVES_DIR / f"{filename}.part"

        if archive_path.exists():
            if (archive_path.stat().st_size > 0 and _has_rar_signature(archive_path)
                    and verify_archive_integrity(archive_path)):
                logger.info("Archive already exists on disk (verified): %s (%.1f MB)",
                            archive_path.name, archive_path.stat().st_size / (1024 * 1024))
                return mark_downloaded()
            logger.warning("Discarding stale/corrupt archive: %s", archive_path.name)
            archive_path.unlink(missing_ok=True)

        logger.info("Starting download for demo %d (%s vs %s, %s)...",
                    demo_id, row["team1"], row["team2"], row["format"])

        with get_db_conn() as conn:
            conn.execute("UPDATE demos SET status = 'DOWNLOADING', updated_at = CURRENT_TIMESTAMP WHERE demo_id = ?",
                         (demo_id,))
            conn.commit()

        headers = client.build_headers(referer=row["match_url"])
        last_error: Optional[Exception] = None

        for attempt in (1, 2):
            if attempt > 1:
                logger.info("Retrying demo %d (attempt 2)...", demo_id)

            # --- Direct stream (curl_cffi) ---
            try:
                resp = client._session.get(
                    row["download_url"], headers=headers, default_headers=False,
                    stream=True, allow_redirects=True, timeout=30,
                )
            except Exception as e:
                resp = None
                last_error = e
                logger.warning("Direct stream request failed for demo %d: %s", demo_id, e)

            if resp is not None and resp.status_code == 200:
                total_size = int(resp.headers.get("content-length", 0) or 0)
                downloaded = 0
                last_log_time = time.time()
                start_time = time.time()
                try:
                    with open(part_path, "wb") as f:
                        for chunk in resp.iter_content(chunk_size=2 * 1024 * 1024):
                            if chunk:
                                f.write(chunk)
                                downloaded += len(chunk)
                                now = time.time()
                                if now - last_log_time >= 3.0:
                                    speed = (downloaded / (1024 * 1024)) / max(0.1, now - start_time)
                                    if total_size > 0:
                                        logger.info("Downloading: %.1f%% (%.1f MB, %.1f MB/s)",
                                                    (downloaded / total_size) * 100,
                                                    downloaded / (1024 * 1024), speed)
                                    last_log_time = now
                except BaseException:
                    part_path.unlink(missing_ok=True)  # never leave a truncated .part behind
                    resp.close()
                    raise
                finally:
                    resp.close()

                if total_size > 0 and downloaded != total_size:
                    part_path.unlink(missing_ok=True)
                    last_error = RuntimeError(
                        f"Incomplete stream download: {downloaded}/{total_size} bytes "
                        f"({100 * downloaded / total_size:.1f}%)"
                    )
                    logger.warning("%s — falling back to browser (CDP)...", last_error)
                else:
                    part_path.rename(archive_path)
                    try:
                        _validate_downloaded_archive(archive_path)
                        return mark_downloaded()
                    except Exception as e:
                        archive_path.unlink(missing_ok=True)
                        last_error = e
                        logger.warning("%s — falling back to browser (CDP)...", e)
            else:
                if resp is not None:
                    resp.close()
                last_error = RuntimeError(
                    f"Direct stream returned HTTP {resp.status_code if resp is not None else 'request error'}"
                )
                logger.warning(
                    "Direct stream download of demo %d returned HTTP %s — falling back to browser (CDP)...",
                    demo_id, resp.status_code if resp is not None else "request error",
                )

            # --- Browser (CDP) fallback ---
            try:
                downloaded_file = download_via_cdp(row["download_url"], download_dir=ARCHIVES_DIR)
                if archive_path.exists():
                    archive_path.unlink()
                downloaded_file.replace(archive_path)
                _validate_downloaded_archive(archive_path)
                return mark_downloaded()
            except Exception as e:
                last_error = e
                logger.error("Browser fallback failed for demo %d (attempt %d): %s", demo_id, attempt, e)

        err_msg = f"Failed to download demo {demo_id}: {last_error}"
        logger.error(err_msg)
        with get_db_conn() as conn:
            conn.execute("UPDATE demos SET status = 'FAILED', error_message = ? WHERE demo_id = ?",
                         (err_msg, demo_id))
            conn.commit()
        raise RuntimeError(err_msg)

    finally:
        if close_client_at_end:
            client.close()


def extract_demo_archive(demo_id: int, archive_path: Path, keep_archive: bool = True) -> List[Path]:
    """Unpack .rar archive via unrar/7-Zip/unar and validate CS2 demo files."""
    with get_db_conn() as conn:
        row = conn.execute("""
            SELECT d.demo_id, d.match_id,
                   m.event_id, m.team1, m.team2, m.format, m.match_date,
                   e.name as event_name
            FROM demos d
            JOIN matches m ON d.match_id = m.match_id
            JOIN events e ON m.event_id = e.event_id
            WHERE d.demo_id = ?
        """, (demo_id,)).fetchone()

    if not row:
        raise ValueError(f"Demo ID {demo_id} not found in database!")

    clean_event = _slug(row["event_name"])
    clean_t1 = _slug(row["team1"])
    clean_t2 = _slug(row["team2"])

    year = "2023"
    if row["match_date"]:
        year = row["match_date"].split("-")[0]

    extract_dir = DEMOS_DIR / year / clean_event / f"match_{row['match_id']}_{clean_t1}_vs_{clean_t2}"
    extract_dir.mkdir(parents=True, exist_ok=True)

    logger.info("Extracting %s into %s...", archive_path.name, extract_dir)

    # unrar (RARLAB) is the reference RAR tool and avoids 7-Zip's false negatives on
    # HLTV's archives; 7-Zip and unar remain fallbacks (and can also handle zip).
    if UNRAR_PATH:
        cmd = [UNRAR_PATH, "x", "-y", str(archive_path), f"{extract_dir}/"]
    elif SEVEN_ZIP_PATH:
        cmd = [SEVEN_ZIP_PATH, "x", str(archive_path), f"-o{extract_dir}", "-y"]
    elif UNAR_PATH:
        cmd = [UNAR_PATH, "-o", str(extract_dir), "-f", "-D", str(archive_path)]
    else:
        raise RuntimeError(
            "No extractor found. Install unrar, 7-Zip (7zz/7z), or unar, "
            "or set UNRAR_PATH / SEVEN_ZIP_PATH / UNAR_PATH."
        )

    if not _has_rar_signature(archive_path):
        err_msg = (
            f"Extraction error: {archive_path.name} is not a RAR archive "
            f"(bad signature, size {archive_path.stat().st_size} bytes); likely a truncated "
            f"download or an HTML error page"
        )
        logger.error(err_msg)
        with get_db_conn() as conn:
            conn.execute("UPDATE demos SET status = 'FAILED', error_message = ? WHERE demo_id = ?",
                         (err_msg, demo_id))
            conn.commit()
        raise RuntimeError(err_msg)

    result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")

    if result.returncode != 0:
        # unar/7zz print most diagnostics to stdout, so include both streams.
        details = "\n".join(
            part for part in (result.stderr.strip(), result.stdout.strip()[-2000:]) if part
        ) or "no output from extractor"
        err_msg = f"Extraction error (rc={result.returncode}, cmd={Path(cmd[0]).name}): {details}"
        logger.error(err_msg)
        with get_db_conn() as conn:
            conn.execute("UPDATE demos SET status = 'FAILED', error_message = ? WHERE demo_id = ?",
                         (err_msg, demo_id))
            conn.commit()
        raise RuntimeError(err_msg)

    dem_files = []
    for df in extract_dir.rglob("*.dem"):
        if validate_cs2_demo(df):
            logger.info("  - %s (%.1f MB) [CS2 Source 2 Verified]", df.name, df.stat().st_size / (1024 * 1024))
            dem_files.append(df)
        else:
            logger.warning("  - %s skipped: not a CS2 Source 2 demo (bad header)", df.name)
    logger.info("Extracted %d valid .dem files.", len(dem_files))

    with get_db_conn() as conn:
        conn.execute("""
            UPDATE demos
            SET status = 'EXTRACTED',
                extracted_paths_json = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE demo_id = ?
        """, (json.dumps([str(p) for p in dem_files]), demo_id))
        conn.commit()

    if not keep_archive:
        archive_path.unlink()
        logger.info("Removed archive %s to preserve disk space.", archive_path.name)

    return dem_files


def run_demo_pipeline(demo_id: int, keep_archive: bool = True) -> List[Path]:
    """Execute end-to-end download and extraction for a single demo ID."""
    archive_path = download_demo_archive(demo_id)
    dem_files = extract_demo_archive(demo_id, archive_path, keep_archive=keep_archive)
    return dem_files


if __name__ == "__main__":
    setup_logging()
    parser = argparse.ArgumentParser(description="Download and extract CS2 pro match demo archives.")
    parser.add_argument("--demo", type=int, required=True, help="Demo ID to download and unpack")
    parser.add_argument("--delete-archive", action="store_true", help="Delete the .rar archive after extraction")
    args = parser.parse_args()

    run_demo_pipeline(demo_id=args.demo, keep_archive=not args.delete_archive)
