import unittest

from bs4 import BeautifulSoup

from src.scraper.harvest_matches import parse_event_matches_html, parse_match_page_info

RESULT_HTML = """
<div class="result-con" data-zonedgrouping-entry-unix="1697972284000">
  <a class="a-reset" href="/matches/2367122/alpha-vs-beta">
    <div class="team1"><div class="team">Alpha</div></div>
    <span class="score-lost">1</span>
    <span class="score-won">2</span>
    <div class="team2"><div class="team team-won">Beta</div></div>
    <div class="map-text">bo3</div>
  </a>
</div>
<div class="result-con" data-zonedgrouping-entry-unix="1697882962000">
  <a class="a-reset" href="/matches/2367123/gamma-vs-delta">
    <div class="team1"><div class="team team-won">Gamma</div></div>
    <span class="score-won">2</span>
    <span class="score-lost">0</span>
    <div class="team2"><div class="team">Delta</div></div>
    <div class="map-text">bo3</div>
  </a>
</div>
"""


class ParseEventMatchesTests(unittest.TestCase):
    def test_scores_follow_team_order_not_winner(self):
        first, second = parse_event_matches_html(RESULT_HTML, event_id=1)

        self.assertEqual((first["team1"], first["score1"]), ("Alpha", 1))
        self.assertEqual((first["team2"], first["score2"]), ("Beta", 2))
        self.assertEqual((second["team1"], second["score1"]), ("Gamma", 2))
        self.assertEqual((second["team2"], second["score2"]), ("Delta", 0))

    def test_match_date_is_utc(self):
        first, _ = parse_event_matches_html(RESULT_HTML, event_id=1)
        self.assertEqual(first["match_date"], "2023-10-22 10:58:04")


MAP_INFO_HTML = """
<div class="veto-box real-veto-only">
  <div class="padding">
    <div>1. BETBOOM removed Inferno</div>
    <div>2. GamerLegion removed Anubis</div>
    <div>3. BETBOOM picked Mirage</div>
    <div>4. GamerLegion picked Nuke</div>
    <div>5. BETBOOM removed Vertigo</div>
    <div>6. GamerLegion removed Overpass</div>
    <div>7. Ancient was left over</div>
  </div>
</div>
<div class="veto-box">
  <div class="padding preformatted-text">Best of 3 (LAN)

* Group A upper bracket semi-final. Winner advances to playoffs.</div>
</div>
"""


class ParseMatchPageInfoTests(unittest.TestCase):
    def test_parses_format_play_format_stage_and_veto(self):
        soup = BeautifulSoup(MAP_INFO_HTML, "html.parser")
        info = parse_match_page_info(soup, match_id=2367245)

        self.assertEqual(info["format"], "bo3")
        self.assertEqual(info["play_format"], "LAN")
        self.assertEqual(info["stage"], "Group A upper bracket semi-final. Winner advances to playoffs.")

        self.assertEqual(info["map_veto"], [
            {"step": 1, "team": "BETBOOM", "action": "removed", "map": "Inferno"},
            {"step": 2, "team": "GamerLegion", "action": "removed", "map": "Anubis"},
            {"step": 3, "team": "BETBOOM", "action": "picked", "map": "Mirage"},
            {"step": 4, "team": "GamerLegion", "action": "picked", "map": "Nuke"},
            {"step": 5, "team": "BETBOOM", "action": "removed", "map": "Vertigo"},
            {"step": 6, "team": "GamerLegion", "action": "removed", "map": "Overpass"},
            {"step": 7, "team": None, "action": "left_over", "map": "Ancient"},
        ])


if __name__ == "__main__":
    unittest.main()
