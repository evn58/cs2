"""Work out which side (T or CT) each player started a match on."""
from collections import defaultdict
from typing import Dict

import polars as pl

T_WEAPONS = {'glock', 'ak47', 'galilar', 'mac10', 'tec9', 'sg556', 'g3sg1', 'sawedoff'}
CT_WEAPONS = {'usp_silencer', 'hkp2000', 'm4a1_silencer', 'm4a1', 'famas', 'mp9', 'fiveseven', 'aug', 'scar20', 'mag7'}


def resolve_match_sides(df: pl.DataFrame) -> Dict[str, str]:
    """
    Determine the first-half starting side ('T' or 'CT') for all players in a match.
    Uses bipartite opponent graph 2-coloring weighted heavily by pistol rounds
    and side-exclusive weapon distribution.
    """
    opponents = defaultdict(set)
    first_half_votes = defaultdict(lambda: {'T': 0, 'CT': 0})

    for r in df.iter_rows(named=True):
        att = r.get('attacker_name')
        vic = r.get('victim_name')
        rnd = r.get('round_num')
        w = (r.get('weapon') or '').lower()
        if att and vic:
            opponents[att].add(vic)
            opponents[vic].add(att)
        if att and rnd:
            is_first_half = (rnd <= 12) or (25 <= rnd <= 27) or (31 <= rnd <= 33)
            weight = 10 if rnd in (1, 13) else 1
            if w in T_WEAPONS:
                first_half_votes[att]['T' if is_first_half else 'CT'] += weight
            elif w in CT_WEAPONS:
                first_half_votes[att]['CT' if is_first_half else 'T'] += weight

    all_players = set(opponents.keys())
    if not all_players:
        return {}

    team1 = set()
    team2 = set()
    visited = set()

    for start_p in sorted(all_players, key=lambda p: len(opponents[p]), reverse=True):
        if start_p in visited:
            continue
        queue = [(start_p, 1)]
        visited.add(start_p)
        team1.add(start_p)
        while queue:
            curr, team_num = queue.pop(0)
            next_team_num = 2 if team_num == 1 else 1
            for nxt in opponents[curr]:
                if nxt not in visited:
                    visited.add(nxt)
                    if next_team_num == 1:
                        team1.add(nxt)
                    else:
                        team2.add(nxt)
                    queue.append((nxt, next_team_num))

    team1_t_votes = sum(first_half_votes[p]['T'] for p in team1)
    team1_ct_votes = sum(first_half_votes[p]['CT'] for p in team1)
    team2_t_votes = sum(first_half_votes[p]['T'] for p in team2)
    team2_ct_votes = sum(first_half_votes[p]['CT'] for p in team2)

    team1_net_t = (team1_t_votes - team1_ct_votes) + (team2_ct_votes - team2_t_votes)

    player_first_half_side = {}
    if team1_net_t >= 0:
        for p in team1:
            player_first_half_side[p] = 'T'
        for p in team2:
            player_first_half_side[p] = 'CT'
    else:
        for p in team1:
            player_first_half_side[p] = 'CT'
        for p in team2:
            player_first_half_side[p] = 'T'

    return player_first_half_side
