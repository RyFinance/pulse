import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import research
from collections import defaultdict
from research import detect, moves, outcome, summary, velocity, SIGNALS, BASE


class ReplayTest(unittest.TestCase):
    def test_first_launch(self):
        with TemporaryDirectory() as root, patch.object(
            research, "sources", return_value={}
        ):
            path = Path(root) / "history" / "research" / "observations.json"
            with patch.object(research, "JOURNAL", path):
                for stamp in [1000, 2000]:
                    journal = research.observe({"Stock:ABC": [SIGNALS[0]]}, stamp)
                self.assertEqual(
                    list(journal.values()), [["Stock:ABC", SIGNALS[0], 1000]]
                )

    def test_prior_only(self):
        bars = [[100, 100, 10] for _ in range(21)]
        bars[0][1] = 110
        bars[-1] = [101, 105, 20]
        self.assertEqual(detect(bars, 0), SIGNALS)
        self.assertEqual(detect(bars, 0.03), [SIGNALS[0], SIGNALS[2], SIGNALS[3]])

    def test_next_open_and_pending(self):
        data = [[50, 100, 1], [200, 211, 1]]
        self.assertEqual(outcome(data, 1, 0.05), [5.5, None, None, 1])
        self.assertEqual(outcome(data, 2, 0.05), [None] * 4)
        self.assertIsNone(summary("test", [outcome(data, 1, 0.05)])["hit"])

    def test_move_excludes_crossing_and_resets(self):
        data = [[100, 100, 1]] * 21 + [
            [100, 103, 1],
            [100, 106, 1],
            [100, 107, 1],
            [100, 112, 1],
        ]
        caught = defaultdict(list)
        moves(data, {20: ["a"], 21: ["a"], 22: ["b"], 24: ["c"]}, 0.05, caught)
        self.assertEqual(len(caught[BASE]), 2)
        self.assertEqual(caught["a"], [2])
        self.assertEqual(caught["b"], [2])
        self.assertFalse(caught["c"])

    def test_velocity(self):
        items = [
            ("A", 5000, "supply chain"),
            ("a", 5001, "chain supply"),
            ("B", 1, "chain supply"),
            ("C", 6000, "chain supply"),
            ("D", 5000, "supply changes"),
        ]
        self.assertEqual(velocity(items, 5100), 1)
        self.assertEqual(
            velocity(items + [("B", 5050, "global supply chain")], 5100), 2
        )

    def test_hit_and_win_differ(self):
        r = summary("test", [[1, -1, 2, 2], [2, 3, 1, 3], [1, None, None, None]])
        self.assertEqual((r["hit"], r["win"], r["mature"]), (100, 50, 2))
