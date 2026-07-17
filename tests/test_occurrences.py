"""Non-overlapping pattern occurrence counting."""

from __future__ import annotations

import unittest

import state
from win import occurrences


class NeedTableTests(unittest.TestCase):
    def test_need_counts(self) -> None:
        self.assertEqual(state.NEED[3], 4)
        self.assertEqual(state.NEED[4], 3)


class OccurrencesTests(unittest.TestCase):
    def test_two_non_overlapping_spans(self) -> None:
        spans = occurrences("OOOOOOOO", "OOOO")
        self.assertEqual(spans, [(0, 4), (4, 8)])

    def test_greedy_left_to_right_no_double_count(self) -> None:
        # Overlapping "OO" at 0 and 1 — greedy takes 0 only.
        spans = occurrences("OOOX", "OO")
        self.assertEqual(spans, [(0, 2)])


if __name__ == "__main__":
    unittest.main()
