"""Harvest matches, demo download links, and official HLTV stats with cautious rate limiting and caching."""
import argparse
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup

from src.config import (
    EVENTS_CACHE_DIR,
    MATCHES_CACHE_DIR,
    HLTV_BASE_URL,
    setup_logging,
)
from src.db import (
    get_db,
    get_db_conn,
    upsert_match,
    upsert_match_info,
    upsert_demo,
    upsert_hltv_map_stat,
    upsert_hltv_player_stat,
)
from src.scraper.harvest_stats import parse_hltv_match_stats
from src.utils.client import StealthHLTVClient

logger = logging.getLogger(__name__)


def parse_event_matches_html(html_content: str, event_id: int, event_name: str = "") -> List[Dict[str, Any]]:
    """Extract list of matches from an event results page."""
    soup = BeautifulSoup(html_content, "html.parser")
    result_divs = soup.find_all("div", class_="result-con")
    matches = []

    for r in result_divs:
        a_tag = r.find("a", class_="a-reset") or r.find("a")
        if not a_tag:
            continue

        href = a_tag.get("href", "")
        match_search = re.search(r"/matches/(\d+)/", href)
        if not match_search:
            continue

        match_id = int(match_search.group(1))
        match_url = f"{HLTV_BASE_URL}{href}"

        team1_elem = r.find("div", class_="team1")
        team2_elem = r.find("div", class_="team2")

        team1_name = team1_elem.find("div", class_="team").text.strip() if team1_elem and team1_elem.find("div", class_="team") else "Unknown"
        team2_name = team2_elem.find("div", class_="team").text.strip() if team2_elem and team2_elem.find("div", class_="team") else "Unknown"

        # Spans appear in team order; the won/lost classes only mark the winner.
        scores = [int(s.text.strip()) for s in r.select("span.score-won, span.score-lost")]
        score1, score2 = scores[:2] if len(scores) >= 2 else (0, 0)

        format_elem = r.find("div", class_="map-text")
        match_format = format_elem.text.strip().lower() if format_elem else "bo3"

        unix_ts = r.get("data-zonedgrouping-entry-unix")
        match_date = None
        if unix_ts and unix_ts.isdigit():
            match_date = datetime.fromtimestamp(int(unix_ts) / 1000.0, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

        matches.append({
            "match_id": match_id,
            "event_id": event_id,
            "team1": team1_name,
            "team2": team2_name,
            "score1": score1,
            "score2": score2,
            "format": match_format,
            "url": match_url,
            "match_date": match_date,
        })

    logger.info("Found %d matches for event %d", len(matches), event_id)
    return matches


def parse_match_page_demos(soup: BeautifulSoup, match_id: int) -> Optional[Dict[str, Any]]:
    """Extract demo download ID and maps played from match BeautifulSoup."""
    demo_tag = soup.find("a", href=re.compile(r"/download/demo/(\d+)"))
    if not demo_tag:
        logger.warning("No GOTV demo link found for match %d", match_id)
        return None

    href = demo_tag["href"]
    m = re.search(r"/download/demo/(\d+)", href)
    if not m:
        return None

    demo_id = int(m.group(1))
    download_url = f"{HLTV_BASE_URL}/download/demo/{demo_id}"

    maps = []
    for mh in soup.find_all("div", class_="mapholder"):
        name_elem = mh.find("div", class_="mapname")
        if name_elem:
            maps.append(name_elem.text.strip().lower())

    return {
        "demo_id": demo_id,
        "match_id": match_id,
        "download_url": download_url,
        "maps": maps,
    }


VETO_LINE_RE = re.compile(r"^(\d+)\.\s*(.*)$")


def _parse_map_veto(veto_box) -> List[Dict[str, Any]]:
    """Parse the veto/pick-ban sequence from a `.real-veto-only` box."""
    padding = veto_box.find("div", class_="padding") if veto_box else None
    if not padding:
        return []

    veto: List[Dict[str, Any]] = []
    for div in padding.find_all("div", recursive=False):
        text = div.get_text(" ", strip=True)
        match = VETO_LINE_RE.match(text)
        if not match:
            continue

        step = int(match.group(1))
        rest = match.group(2)

        if rest.endswith(" was left over"):
            veto.append({
                "step": step,
                "team": None,
                "action": "left_over",
                "map": rest[: -len(" was left over")].strip(),
            })
        elif " removed " in rest:
            team, _, map_name = rest.partition(" removed ")
            veto.append({"step": step, "team": team.strip(), "action": "removed", "map": map_name.strip()})
        elif " picked " in rest:
            team, _, map_name = rest.partition(" picked ")
            veto.append({"step": step, "team": team.strip(), "action": "picked", "map": map_name.strip()})
        else:
            veto.append({"step": step, "team": None, "action": "unknown", "map": rest})

    return veto


def parse_match_page_info(soup: BeautifulSoup, match_id: int) -> Optional[Dict[str, Any]]:
    """Extract format, LAN/Online context, stage, and map veto from a match page."""
    info_box = soup.find("div", class_="preformatted-text")
    veto_box = soup.find("div", class_="real-veto-only")

    if info_box is None and veto_box is None:
        return None

    info: Dict[str, Any] = {"match_id": match_id}

    if info_box is not None:
        text = info_box.get_text("\n", strip=True)
        best_of = re.match(r"Best of (\d+)\s*\(([^)]*)\)", text)
        if best_of:
            info["format"] = f"bo{best_of.group(1)}"
            info["play_format"] = best_of.group(2).strip() or None

        stage_lines = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("**"):
                continue  # notes (e.g. coach substitution), not the stage itself
            if line.startswith("*"):
                stage_lines.append(line.lstrip("*").strip())
        if stage_lines:
            info["stage"] = " ".join(stage_lines)

    if veto_box is not None:
        info["map_veto"] = _parse_map_veto(veto_box)

    return info


def harvest_matches_for_event(
    event_id: int,
    resolve_demos: bool = True,
    max_matches: Optional[int] = None,
    client: Optional[StealthHLTVClient] = None,
    force_refresh_results: bool = False,
) -> List[Dict[str, Any]]:
    """Crawl results page and resolve demo links + HLTV stats for an event."""
    close_client = False
    if client is None:
        client = StealthHLTVClient()
        close_client = True

    event_cache = EVENTS_CACHE_DIR / f"event_{event_id}_results.html"
    if force_refresh_results and event_cache.exists():
        event_cache.unlink()
    results_url = f"{HLTV_BASE_URL}/results?event={event_id}"

    try:
        logger.info("Fetching results for event %d...", event_id)
        html = client.get(results_url, cache_path=event_cache)
        matches = parse_event_matches_html(html, event_id=event_id)

        # Upsert matches to DB
        with get_db_conn() as conn:
            for m in matches:
                upsert_match(conn, m)
            conn.commit()

        if not resolve_demos:
            return matches

        with get_db_conn() as conn:
            existing_match_demos = {row["match_id"] for row in conn.execute("SELECT match_id FROM demos")}

        target_matches = matches[:max_matches] if max_matches else matches
        logger.info("Processing %d matches (%d already in DB)...",
                    len(target_matches), len(existing_match_demos))

        resolved_count = 0
        for idx, m in enumerate(target_matches, 1):
            match_id = m["match_id"]
            match_url = m["url"]
            match_cache = MATCHES_CACHE_DIR / f"match_{match_id}.html"

            # Check if we already have both the demo and the stats
            with get_db_conn() as conn:
                stats_exist = conn.execute(
                    "SELECT 1 FROM hltv_player_stats WHERE match_id = ? LIMIT 1",
                    (match_id,),
                ).fetchone()

            if match_id in existing_match_demos and stats_exist:
                logger.info("[%d/%d] Match %d already has demo and stats cataloged. Skipping.",
                            idx, len(target_matches), match_id)
                continue

            logger.info("[%d/%d] Fetching/Parsing match %d (%s vs %s)...",
                        idx, len(target_matches), match_id, m["team1"], m["team2"])
            match_html = client.get(match_url, referer=results_url, cache_path=match_cache)
            soup = BeautifulSoup(match_html, "html.parser")

            # 1. Resolve Demo Target
            demo_info = parse_match_page_demos(soup, match_id)
            if demo_info:
                with get_db_conn() as conn:
                    upsert_demo(conn, demo_info)
                    conn.commit()
                resolved_count += 1
                logger.info("[RESOLVED] Demo %d with maps: %s", demo_info["demo_id"], demo_info["maps"])

            # 2. Extract match info (format, LAN/Online, stage) and map veto
            match_info = parse_match_page_info(soup, match_id)
            if match_info:
                with get_db_conn() as conn:
                    upsert_match_info(conn, match_info)
                    conn.commit()

            # 3. Extract HLTV Stats & Scoreboards
            parsed_stats = parse_hltv_match_stats(match_html, match_id=match_id, event_id=event_id)
            with get_db_conn() as conn:
                for mr in parsed_stats["map_results"]:
                    upsert_hltv_map_stat(conn, mr)
                for ps in parsed_stats["player_stats"]:
                    upsert_hltv_player_stat(conn, ps)
                conn.commit()
            logger.info("[STATS] Saved %d player boxscore entries for match %d",
                        len(parsed_stats["player_stats"]), match_id)

        logger.info("[COMPLETE] Finished processing event %d.", event_id)
        return target_matches

    finally:
        if close_client:
            client.close()


if __name__ == "__main__":
    setup_logging()
    parser = argparse.ArgumentParser(description="Harvest matches, demos, and HLTV stats for an event.")
    parser.add_argument("--event", type=int, default=6865, help="HLTV Event ID (default: 6865 for IEM Sydney 2023)")
    parser.add_argument("--max-matches", type=int, default=None, help="Limit number of match pages to crawl")
    args = parser.parse_args()

    harvest_matches_for_event(event_id=args.event, max_matches=args.max_matches)
