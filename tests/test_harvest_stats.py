import unittest

from src.scraper.harvest_stats import parse_hltv_match_stats

MAP_RESULTS_HTML = """
<div class="mapholder">
  <div class="mapname">Mirage</div>
  <div class="results played">
    <div class="results-left lost pick">
      <div class="results-teamname-container text-ellipsis">
        <div class="results-teamname text-ellipsis">Natus Vincere</div>
        <div class="results-team-score">13</div>
      </div>
    </div>
    <div class="results-center">
      <div class="results-center-half-score">
        <span>(</span><span class="t">4</span><span class="">:</span><span class="ct">8</span>
        <span>;</span><span class="ct">8</span><span class="">:</span><span class="t">4</span><span>)</span>
      </div>
    </div>
    <span class="results-right won">
      <div class="results-teamname-container text-ellipsis">
        <div class="results-teamname text-ellipsis">MOUZ</div>
        <div class="results-team-score">16</div>
      </div>
    </span>
  </div>
</div>
<div class="mapholder">
  <div class="mapname">Ancient</div>
  <div class="results">
    <div class="results-left">
      <div class="results-teamname-container text-ellipsis">
        <div class="results-teamname text-ellipsis">Natus Vincere</div>
        <div class="results-team-score">-</div>
      </div>
    </div>
    <span class="results-right">
      <div class="results-teamname-container text-ellipsis">
        <div class="results-teamname text-ellipsis">MOUZ</div>
        <div class="results-team-score">-</div>
      </div>
    </span>
  </div>
</div>
"""


class ParseHltvMatchStatsTests(unittest.TestCase):
    def test_team_names_are_extracted_without_scores(self):
        parsed = parse_hltv_match_stats(MAP_RESULTS_HTML, match_id=2367244, event_id=6865)
        results = parsed["map_results"]

        self.assertEqual(len(results), 2)

        first, second = results
        self.assertEqual(first["map_name"], "Mirage")
        self.assertEqual((first["team1"], first["team2"]), ("Natus Vincere", "MOUZ"))
        self.assertEqual((first["score1"], first["score2"]), (13, 16))
        self.assertEqual(first["half_scores"], "(4:8;8:4)")

        self.assertEqual(second["map_name"], "Ancient")
        self.assertEqual((second["team1"], second["team2"]), ("Natus Vincere", "MOUZ"))
        self.assertEqual((second["score1"], second["score2"]), (0, 0))
        self.assertIsNone(second["half_scores"])


if __name__ == "__main__":
    unittest.main()
