#!/usr/bin/env python3
"""
Extract CS2 2D radar kill and duel spatial telemetry from parquet data lake.
Generates compact, client-optimized JSON datasets for top professional players
across all maps in the database into the portfolio public data directory.
"""

import glob
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict

import polars as pl

from src.match_sides import CT_WEAPONS, T_WEAPONS, resolve_match_sides
from src.radar import ALL_MAPS, radar_coords_in_bounds

PLAYER_PROFILES: Dict[str, Dict[str, str]] = json.loads(
    (Path(__file__).with_name("player_profiles.json")).read_text(encoding="utf-8")
)
TARGET_PLAYERS = set(PLAYER_PROFILES)


def extract_radar_data(
    lake_dir: str,
    output_dir: str,
    max_kills_per_player_map: int = 350,
    max_deaths_per_player_map: int = 200,
):
    print(f"Scanning parquet files in {lake_dir}...")
    files = glob.glob(os.path.join(lake_dir, "*/*/*/kills.parquet"))
    print(f"Found {len(files)} kill parquet files.")

    player_kills = defaultdict(lambda: defaultdict(list))
    player_deaths = defaultdict(lambda: defaultdict(list))

    total_files_processed = 0

    cols_needed = [
        "attacker_name", "victim_name", "map_name",
        "attacker_X", "attacker_Y", "victim_X", "victim_Y",
        "attacker_radar_x", "attacker_radar_y", "victim_radar_x", "victim_radar_y",
        "weapon", "headshot", "is_first_kill", "is_trade_kill", "distance", "round_num"
    ]

    for idx, f in enumerate(files):
        if idx > 0 and idx % 500 == 0:
            print(f"Processed {idx}/{len(files)} files...")
        try:
            df = pl.read_parquet(f)
            available_cols = [c for c in cols_needed if c in df.columns]
            sub_df = df.select(available_cols)

            match_sides = resolve_match_sides(sub_df)

            for row in sub_df.iter_rows(named=True):
                m_name = (row.get("map_name") or "").lower().replace("de_", "")
                if m_name not in ALL_MAPS:
                    continue

                att = row.get("attacker_name")
                vic = row.get("victim_name")

                att_is_target = att in TARGET_PLAYERS
                vic_is_target = vic in TARGET_PLAYERS

                if not (att_is_target or vic_is_target):
                    continue

                ax, ay = row.get("attacker_radar_x"), row.get("attacker_radar_y")
                vx, vy = row.get("victim_radar_x"), row.get("victim_radar_y")

                try:
                    ax = float(ax) if ax is not None else None
                    ay = float(ay) if ay is not None else None
                except (ValueError, TypeError):
                    ax, ay = None, None

                try:
                    vx = float(vx) if vx is not None else None
                    vy = float(vy) if vy is not None else None
                except (ValueError, TypeError):
                    vx, vy = None, None

                if ax is None or ay is None:
                    ax, ay = radar_coords_in_bounds(row.get("attacker_X"), row.get("attacker_Y"), m_name)
                else:
                    ax, ay = round(ax, 4), round(ay, 4)

                if vx is None or vy is None:
                    vx, vy = radar_coords_in_bounds(row.get("victim_X"), row.get("victim_Y"), m_name)
                else:
                    vx, vy = round(vx, 4), round(vy, 4)

                if ax is None or ay is None or vx is None or vy is None:
                    continue

                if not (0.0 <= ax <= 1.0 and 0.0 <= ay <= 1.0 and 0.0 <= vx <= 1.0 and 0.0 <= vy <= 1.0):
                    continue

                raw_dist = row.get("distance")
                dist_m = round(float(raw_dist), 1) if raw_dist is not None else None
                weapon = (row.get("weapon") or "unknown").lower()
                headshot = bool(row.get("headshot", False))
                first_kill = bool(row.get("is_first_kill", False))
                trade_kill = bool(row.get("is_trade_kill", False))
                round_num = int(row.get("round_num") or 1)

                is_first_half = (round_num <= 12) or (25 <= round_num <= 27) or (31 <= round_num <= 33)
                att_side = None
                if att and att in match_sides:
                    att_side = match_sides[att] if is_first_half else ('CT' if match_sides[att] == 'T' else 'T')
                elif vic and vic in match_sides:
                    vic_side_start = match_sides[vic]
                    vic_curr_side = vic_side_start if is_first_half else ('CT' if vic_side_start == 'T' else 'T')
                    att_side = 'CT' if vic_curr_side == 'T' else 'T'
                else:
                    if weapon in T_WEAPONS:
                        att_side = 'T'
                    elif weapon in CT_WEAPONS:
                        att_side = 'CT'
                    else:
                        att_side = 'T'

                vic_side = 'CT' if att_side == 'T' else 'T'

                event_data = {
                    "m": m_name,
                    "ax": ax,
                    "ay": ay,
                    "vx": vx,
                    "vy": vy,
                    "w": weapon,
                    "hs": headshot,
                    "fk": first_kill,
                    "tk": trade_kill,
                    "d": dist_m,
                    "rnd": round_num,
                }

                if att_is_target:
                    if len(player_kills[att][m_name]) < max_kills_per_player_map:
                        e = dict(event_data)
                        e["s"] = att_side
                        e["opp"] = vic or "Opponent"
                        player_kills[att][m_name].append(e)

                if vic_is_target:
                    if len(player_deaths[vic][m_name]) < max_deaths_per_player_map:
                        e = dict(event_data)
                        e["s"] = vic_side
                        e["opp"] = att or "Opponent"
                        player_deaths[vic][m_name].append(e)

            total_files_processed += 1
        except Exception as exc:
            print(f"Skipped {f}: {exc}", file=sys.stderr)

    print(f"Extraction complete. Total files processed: {total_files_processed}")
    os.makedirs(output_dir, exist_ok=True)

    manifest_players = []

    for player in sorted(TARGET_PLAYERS):
        profile = PLAYER_PROFILES.get(player, {})
        all_kills = []
        all_deaths = []
        map_stats = {}

        total_hs = 0
        total_dist_sum = 0.0
        total_dist_count = 0
        opening_duels_won = 0
        opening_duels_total = 0

        for m_name in ALL_MAPS:
            k_list = player_kills[player].get(m_name, [])
            d_list = player_deaths[player].get(m_name, [])
            all_kills.extend(k_list)
            all_deaths.extend(d_list)

            map_stats[m_name] = {
                "kills": len(k_list),
                "deaths": len(d_list),
            }

            for k in k_list:
                if k["hs"]:
                    total_hs += 1
                if k["d"] is not None and k["d"] > 0:
                    total_dist_sum += k["d"]
                    total_dist_count += 1
                if k["fk"]:
                    opening_duels_won += 1
                    opening_duels_total += 1

            for d in d_list:
                if d["fk"]:
                    opening_duels_total += 1

        total_k = len(all_kills)
        total_d = len(all_deaths)
        hs_pct = round((total_hs / total_k * 100.0), 1) if total_k > 0 else 0.0
        avg_dist = round((total_dist_sum / total_dist_count), 1) if total_dist_count > 0 else 0.0
        fk_win_pct = round((opening_duels_won / opening_duels_total * 100.0), 1) if opening_duels_total > 0 else 0.0

        player_data = {
            "player": player,
            "team": profile.get("team", ""),
            "role": profile.get("role", ""),
            "country": profile.get("country", ""),
            "stats": {
                "totalKills": total_k,
                "totalDeaths": total_d,
                "headshotPct": hs_pct,
                "avgDistanceMeters": avg_dist,
                "openingDuelWinPct": fk_win_pct,
                "maps": map_stats,
            },
            "kills": all_kills,
            "deaths": all_deaths,
        }

        player_filepath = os.path.join(output_dir, f"{player}.json")
        with open(player_filepath, "w", encoding="utf-8") as out_f:
            json.dump(player_data, out_f, separators=(",", ":"))

        file_size_kb = round(os.path.getsize(player_filepath) / 1024, 1)
        print(f"Wrote {player}.json: {total_k} kills, {total_d} deaths ({file_size_kb} KB)")

        manifest_players.append({
            "player": player,
            "team": profile.get("team", ""),
            "role": profile.get("role", ""),
            "country": profile.get("country", ""),
            "totalKills": total_k,
            "totalDeaths": total_d,
            "headshotPct": hs_pct,
            "avgDistanceMeters": avg_dist,
            "openingDuelWinPct": fk_win_pct,
            "maps": [m for m in ALL_MAPS if map_stats[m]["kills"] > 0 or map_stats[m]["deaths"] > 0],
        })

    manifest = {
        "version": "1.0",
        "generatedAt": datetime.now(timezone.utc).date().isoformat(),
        "allMaps": ALL_MAPS,
        "players": manifest_players,
        "weaponCategories": {
            "rifles": ["ak47", "m4a1_silencer", "m4a1", "galilar", "famas", "sg556", "aug"],
            "snipers": ["awp", "ssg08", "g3sg1", "scar20"],
            "pistols": ["deagle", "usp_silencer", "glock", "p250", "cz75a", "tec9", "fiveseven", "elite", "revolver"],
            "smg_heavy": ["mp9", "mac10", "mp7", "mp5sd", "ump45", "p90", "bizon", "nova", "xm1014", "mag7", "sawedoff", "m249", "negev"]
        }
    }

    manifest_filepath = os.path.join(output_dir, "manifest.json")
    with open(manifest_filepath, "w", encoding="utf-8") as out_f:
        json.dump(manifest, out_f, indent=2)

    print(f"Manifest successfully written to {manifest_filepath}")


if __name__ == "__main__":
    lake_directory = os.path.abspath("data/lake")
    output_directory = os.path.abspath("../portfolio/public/data/cs2/radar")
    if len(sys.argv) > 1:
        lake_directory = sys.argv[1]
    if len(sys.argv) > 2:
        output_directory = sys.argv[2]
    extract_radar_data(lake_directory, output_directory)
