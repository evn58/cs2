import unittest

from src.scraper.harvest_matches import parse_event_matches_html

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


if __name__ == "__main__":
    unittest.main()
