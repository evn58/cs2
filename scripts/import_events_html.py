"""Import manually saved HLTV stats/events pages into the tournament catalog.

Open the desired stats/events URL in your browser, save every page as
"Web Page, HTML only", then feed the files here. The existing pure parser
``parse_mvp_events_html`` reads the rows straight from the saved HTML — no network,
no Cloudflare handshake.

Usage:
    python scripts/import_events_html.py data/hand_downloaded_top50/
    python scripts/import_events_html.py page0.html page50.html page100.html
    python scripts/import_events_html.py --print data/hand_downloaded_top50/
    python scripts/import_events_html.py --fresh data/hand_downloaded_top50/
"""
import argparse
import json
import logging
import re
import sys
from collections import OrderedDict
from pathlib import Path

# Allow running directly as `python scripts/import_events_html.py ...`.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.config import CATALOG_DIR, setup_logging
from src.db import get_db_conn, init_db, upsert_event
from src.scraper.harvest_events import parse_mvp_events_html

logger = logging.getLogger(__name__)

_OFFSET_RE = re.compile(r"offset(\d+)", re.IGNORECASE)


def _page_offset(path: Path) -> int:
    """Extract the pagination offset encoded in a saved file name (0 when absent)."""
    match = _OFFSET_RE.search(path.name)
    return int(match.group(1)) if match else 0


def collect_html_files(paths) -> list[Path]:
    """Expand directories and files into a list, ordered by page offset."""
    files: list[Path] = []
    seen = set()
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_file():
            candidates = [path]
        elif path.is_dir():
            candidates = sorted(path.glob("*.html"))
        else:
            logger.warning("Skipping missing path: %s", path)
            continue
        for candidate in candidates:
            key = str(candidate.resolve())
            if key in seen:
                continue
            seen.add(key)
            files.append(candidate)
    # HLTV paginates with `offset=0, 50, 100...`; sort numerically so page order is
    # deterministic regardless of how the arguments were typed.
    files.sort(key=_page_offset)
    return files


def parse_files(files: list[Path]) -> list:
    """Parse every saved page and return the combined event rows."""
    all_events = []
    for file in files:
        html = file.read_text(encoding="utf-8", errors="replace")
        events = parse_mvp_events_html(html)
        logger.info("%s -> %d events", file.name, len(events))
        all_events.extend(events)
    return all_events


def dedupe_events(events: list) -> tuple[list, int]:
    """Drop repeated event_ids (HLTV pagination can overlap at page boundaries)."""
    unique = OrderedDict()
    duplicates = 0
    for event in events:
        if event.event_id in unique:
            duplicates += 1
            continue
        unique[event.event_id] = event
    return list(unique.values()), duplicates


def _print_catalog(events: list) -> None:
    print(f"{'name':<64} {'id':>8}  {'winner':<16} maps")
    print("-" * 100)
    for event in events:
        print(f"{event.name:<64} {event.event_id:>8}  {(event.winner or '-'):<16} {event.maps_count or 0}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Parse manually saved HLTV stats/events HTML and rebuild the catalog."
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="Saved HTML file path(s), or a directory of saved HTML files.",
    )
    parser.add_argument(
        "--output",
        default=str(CATALOG_DIR / "mvp_events.json"),
        help="JSON output path (default: data/catalog/mvp_events.json).",
    )
    parser.add_argument(
        "--print",
        action="store_true",
        help="Print the parsed tournament list and exit without writing anything.",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Wipe events/matches/demos/stats tables before importing (destructive).",
    )
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging()

    files = collect_html_files(args.paths)
    if not files:
        print("No HTML files found.", file=sys.stderr)
        return 2

    events = parse_files(files)
    unique, duplicates = dedupe_events(events)
    # Match harvest_mvp_events: reverse so the catalog reads oldest-first.
    unique.reverse()

    if args.print:
        print(
            f"Parsed {len(events)} rows from {len(files)} files -> {len(unique)} unique events "
            f"({duplicates} duplicate rows removed)."
        )
        _print_catalog(unique)
        return 0

    init_db()

    if args.fresh:
        with get_db_conn() as conn:
            for table in ("hltv_player_stats", "hltv_map_stats", "demos", "matches", "events"):
                conn.execute(f"DELETE FROM {table}")
            conn.commit()
        logger.info("Cleared catalog tables (%s) before import.", len(unique))

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps([event.to_dict() for event in unique], indent=2), encoding="utf-8"
    )
    logger.info("Wrote %d events to %s", len(unique), output)

    with get_db_conn() as conn:
        for event in unique:
            upsert_event(conn, event.to_dict())
        conn.commit()
    logger.info("Upserted %d events into SQLite (%d duplicate rows skipped).", len(unique), duplicates)

    print(f"Imported {len(unique)} events ({duplicates} duplicate rows removed) -> {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
