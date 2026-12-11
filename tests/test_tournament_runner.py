import unittest
from unittest.mock import patch

from src.tournament_runner import process_event, run_all_tournaments


class TournamentRunnerRetentionTests(unittest.TestCase):
    def setUp(self):
        self.event = {
            "event_id": 6865,
            "name": "IEM Sydney 2023",
            "winner": "FaZe",
        }
        self.progress = {
            "event_id": 6865,
            "matches_cataloged": 29,
            "demos_total": 29,
            "demos_parsed": 29,
            "is_complete": True,
            "status_breakdown": {"PARSED": 29},
        }

    def test_retention_flags_reach_pipeline_for_completed_event(self):
        with patch("src.tournament_runner.check_disk_space"), patch(
            "src.tournament_runner.get_event_progress", return_value=self.progress
        ), patch("src.tournament_runner.harvest_matches_for_event") as harvest, patch(
            "src.tournament_runner.run_pipeline", return_value={}
        ) as pipeline:
            process_event(
                self.event,
                keep_demos=True,
                keep_archives=False,
            )

        harvest.assert_called_once_with(event_id=6865, resolve_demos=True)
        pipeline.assert_called_once_with(
            event_id=6865,
            keep_demos=True,
            keep_archives=False,
            force=False,
        )

    def test_completed_event_still_skips_without_retention(self):
        with patch("src.tournament_runner.check_disk_space"), patch(
            "src.tournament_runner.get_event_progress", return_value=self.progress
        ), patch("src.tournament_runner.harvest_matches_for_event") as harvest, patch(
            "src.tournament_runner.run_pipeline"
        ) as pipeline:
            process_event(self.event)

        harvest.assert_not_called()
        pipeline.assert_not_called()

    def test_all_tournaments_forwards_retention_flags(self):
        with patch("src.tournament_runner.init_db"), patch(
            "src.tournament_runner.load_chronological_events", return_value=[self.event]
        ), patch("src.tournament_runner.check_disk_space", return_value=100.0), patch(
            "src.tournament_runner.process_event"
        ) as process, patch("src.tournament_runner.display_global_dashboard"):
            run_all_tournaments(keep_demos=True, keep_archives=True)

        process.assert_called_once_with(
            self.event,
            force=False,
            keep_demos=True,
            keep_archives=True,
        )


if __name__ == "__main__":
    unittest.main()
