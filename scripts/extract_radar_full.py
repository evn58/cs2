#!/usr/bin/env python3
"""Build complete, match-filterable radar data from the parsed demo lake.

Run from the cs2 repository with Polars installed:
    python -m scripts.extract_radar_full [lake_dir] [radar_public_dir]
"""

import gzip
import glob
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

from src.match_sides import resolve_match_sides
from src.radar import ALL_MAPS, radar_coords_in_bounds


def radar_position(row, prefix, map_name):
    x, y = row.get(f"{prefix}_radar_x"), row.get(f"{prefix}_radar_y")
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        return radar_coords_in_bounds(row.get(f"{prefix}_X"), row.get(f"{prefix}_Y"), map_name)
    if 0 <= x <= 1 and 0 <= y <= 1:
        return round(x, 4), round(y, 4)
    return radar_coords_in_bounds(row.get(f"{prefix}_X"), row.get(f"{prefix}_Y"), map_name)


def valid_steamid(value):
    return bool(value and re.fullmatch(r"7656\d{13}", str(value)))


def build(lake_dir: Path, output_dir: Path, catalog_path: Path):
    catalog = sqlite3.connect(f"file:{catalog_path}?mode=ro", uri=True)
    catalog.row_factory = sqlite3.Row
    matches = {
        row["match_id"]: dict(row)
        for row in catalog.execute(
            "SELECT m.match_id, m.match_date, m.team1, m.team2, m.score1, m.score2, "
            "e.name AS event FROM matches m LEFT JOIN events e ON e.event_id = m.event_id"
        )
    }
    files = sorted(glob.glob(str(lake_dir / "*/*/*/kills.parquet")))
    players = defaultdict(lambda: {"kills": [], "deaths": [], "names": Counter(), "matches": defaultdict(set)})
    skipped_files = []
    skipped_events = 0
    accepted_events = 0

    columns = [
        "match_id", "map_name", "round_num", "attacker_name", "victim_name",
        "attacker_steamid", "victim_steamid", "attacker_X", "attacker_Y",
        "victim_X", "victim_Y", "attacker_radar_x", "attacker_radar_y",
        "victim_radar_x", "victim_radar_y", "weapon", "headshot",
        "is_first_kill", "is_trade_kill", "distance",
    ]
    for index, file in enumerate(files, 1):
        try:
            frame = pl.read_parquet(file)
            if not set(columns).issubset(frame.columns):
                skipped_files.append((file, "missing columns"))
                continue
            frame = frame.select(columns)
            sides = resolve_match_sides(frame)
            for row in frame.iter_rows(named=True):
                map_name = str(row["map_name"] or "").lower().removeprefix("de_")
                match_id = row["match_id"]
                if map_name not in ALL_MAPS or match_id not in matches:
                    skipped_events += 1
                    continue
                ax, ay = radar_position(row, "attacker", map_name)
                vx, vy = radar_position(row, "victim", map_name)
                if None in (ax, ay, vx, vy):
                    skipped_events += 1
                    continue
                attacker = str(row["attacker_steamid"] or "")
                victim = str(row["victim_steamid"] or "")
                if not (valid_steamid(attacker) and valid_steamid(victim)):
                    skipped_events += 1
                    continue
                round_num = int(row["round_num"] or 1)
                first_half = round_num <= 12 or 25 <= round_num <= 27 or 31 <= round_num <= 33
                attacker_name = row["attacker_name"] or "Unknown"
                victim_name = row["victim_name"] or "Unknown"
                initial_side = sides.get(attacker_name)
                attacker_side = initial_side if first_half else (
                    "CT" if initial_side == "T" else "T" if initial_side == "CT" else None
                )
                victim_side = "CT" if attacker_side == "T" else "T" if attacker_side == "CT" else None
                try:
                    distance = round(float(row["distance"]), 1) if row["distance"] is not None else None
                except (TypeError, ValueError):
                    distance = None
                event = {
                    "mid": match_id, "m": map_name, "ax": ax, "ay": ay, "vx": vx, "vy": vy,
                    "w": str(row["weapon"] or "unknown").lower(),
                    "hs": bool(row["headshot"]), "fk": bool(row["is_first_kill"]),
                    "tk": bool(row["is_trade_kill"]), "d": distance, "rnd": round_num,
                }
                for steamid, name, kind, side, opponent in (
                    (attacker, attacker_name, "kills", attacker_side, victim_name),
                    (victim, victim_name, "deaths", victim_side, attacker_name),
                ):
                    player = players[steamid]
                    player[kind].append({**event, "s": side, "opp": opponent})
                    player["names"][name] += 1
                    player["matches"][match_id].add(map_name)
                accepted_events += 1
        except Exception as exc:
            skipped_files.append((file, str(exc)))
        if index % 500 == 0:
            print(f"Read {index}/{len(files)} map files", flush=True)

    output_dir.mkdir(parents=True, exist_ok=True)
    player_dir = output_dir / "v2"
    player_dir.mkdir(exist_ok=True)
    manifest_players = []
    for steamid, player in players.items():
        name = player["names"].most_common(1)[0][0]
        recent_match_id = max(player["matches"], key=lambda mid: matches[mid]["match_date"] or "")
        team_row = catalog.execute(
            "SELECT team FROM hltv_player_stats WHERE match_id = ? AND lower(player_nick) = lower(?) LIMIT 1",
            (recent_match_id, name),
        ).fetchone()
        team = team_row[0] if team_row else ""
        kills, deaths = player["kills"], player["deaths"]
        match_list = [
            {
                "id": match_id,
                "date": matches[match_id]["match_date"],
                "event": matches[match_id]["event"],
                "team1": matches[match_id]["team1"],
                "team2": matches[match_id]["team2"],
                "score1": matches[match_id]["score1"],
                "score2": matches[match_id]["score2"],
                "maps": sorted(map_names, key=ALL_MAPS.index),
            }
            for match_id, map_names in player["matches"].items()
        ]
        match_list.sort(key=lambda match: (match["date"] or "", match["id"]), reverse=True)
        map_stats = {
            map_name: {
                "kills": sum(event["m"] == map_name for event in kills),
                "deaths": sum(event["m"] == map_name for event in deaths),
            }
            for map_name in ALL_MAPS
        }
        distances = [event["d"] for event in kills if event["d"] is not None and event["d"] > 0]
        opening_wins = sum(event["fk"] for event in kills)
        opening_losses = sum(event["fk"] for event in deaths)
        stats = {
            "totalKills": len(kills), "totalDeaths": len(deaths),
            "headshotPct": round(100 * sum(event["hs"] for event in kills) / len(kills), 1) if kills else 0,
            "avgDistanceMeters": round(sum(distances) / len(distances), 1) if distances else 0,
            "openingDuelWinPct": round(100 * opening_wins / (opening_wins + opening_losses), 1)
            if opening_wins + opening_losses else 0,
            "maps": map_stats,
        }
        detail = {
            "id": steamid, "player": name, "team": team, "role": "", "country": "",
            "stats": stats, "matches": match_list, "kills": kills, "deaths": deaths,
        }
        with gzip.open(player_dir / f"{steamid}.json.gz", "wt", encoding="utf-8", compresslevel=9) as output:
            json.dump(detail, output, separators=(",", ":"))
        manifest_players.append({
            "id": steamid, "player": name, "team": team, "role": "", "country": "",
            **{key: stats[key] for key in (
                "totalKills", "totalDeaths", "headshotPct", "avgDistanceMeters", "openingDuelWinPct"
            )},
            "maps": [map_name for map_name, counts in map_stats.items() if counts["kills"] or counts["deaths"]],
        })

    manifest_players.sort(key=lambda player: (-player["totalKills"], player["player"].lower()))
    manifest = {
        "version": "2.0", "generatedAt": datetime.now(timezone.utc).date().isoformat(),
        "allMaps": ALL_MAPS, "players": manifest_players,
        "matchCount": len({mid for player in players.values() for mid in player["matches"]}),
        "eventCount": accepted_events,
    }
    with open(output_dir / "manifest.json", "w", encoding="utf-8") as output:
        json.dump(manifest, output, separators=(",", ":"))
    print(f"Exported {len(players)} players, {manifest['matchCount']} matches, {accepted_events} kills")
    print(f"Skipped {skipped_events} invalid events and {len(skipped_files)} files")
    for file, reason in skipped_files[:20]:
        print(f"  {file}: {reason}")
    catalog.close()


if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    lake = Path(sys.argv[1]) if len(sys.argv) > 1 else repo / "data/lake"
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else repo.parent / "portfolio/public/data/cs2/radar"
    build(lake, output, repo / "data/catalog/cs2_pro_demos.sqlite")
