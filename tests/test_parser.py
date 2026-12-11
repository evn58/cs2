import unittest
from unittest.mock import Mock

import pandas as pd

from src.parser import build_round_timeline


def _parser_with_rounds(end_ticks):
    """Fake DemoParser returning a match start and the given round end ticks."""
    events = {
        "round_announce_match_start": pd.DataFrame({"tick": [10]}),
        "round_end": pd.DataFrame({"tick": end_ticks, "winner": [2] * len(end_ticks), "reason": [9] * len(end_ticks)}),
        "round_freeze_end": pd.DataFrame({"tick": [t - 50 for t in end_ticks]}),
    }
    parser = Mock()
    parser.parse_event.side_effect = lambda name, **_: events[name]
    return parser


class RoundMapperTests(unittest.TestCase):
    def setUp(self):
        _, self.round_of, _ = build_round_timeline(_parser_with_rounds([100, 200, 300]))

    def test_tick_inside_each_round(self):
        self.assertEqual(self.round_of(50), 1)
        self.assertEqual(self.round_of(150), 2)
        self.assertEqual(self.round_of(250), 3)

    def test_round_end_tick_belongs_to_that_round(self):
        self.assertEqual(self.round_of(100), 1)
        self.assertEqual(self.round_of(200), 2)

    def test_tick_after_last_round_maps_to_last_round(self):
        self.assertEqual(self.round_of(999), 3)

    def test_no_rounds_maps_to_round_one(self):
        parser = _parser_with_rounds([])
        parser.parse_event.side_effect = lambda name, **_: pd.DataFrame()
        _, round_of, _ = build_round_timeline(parser)
        self.assertEqual(round_of(5), 1)


if __name__ == "__main__":
    unittest.main()
