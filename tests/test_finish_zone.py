"""Puzzle finish-zone checkerboard helpers."""

from __future__ import annotations

import unittest

import state
from ui import (
    CHECKER_BLACK,
    CHECKER_WHITE,
    SURVIVE_GRAY,
    SURVIVE_WHITE,
    finish_zone_bg,
    puzzle_finish_zone,
)


class PuzzleFinishZoneTests(unittest.TestCase):
    def test_win_zone_on_human_seat(self) -> None:
        z = puzzle_finish_zone(
            goal="win", min_length=16, max_length=19, human_seat=state.P1
        )
        self.assertEqual(z.style, "checker")
        self.assertEqual(z.seat, state.P1)
        self.assertEqual(z.lo, 15)
        self.assertEqual(z.hi, 18)

    def test_lose_zone_on_opponent(self) -> None:
        z = puzzle_finish_zone(
            goal="lose", min_length=31, max_length=33, human_seat=state.P1
        )
        self.assertEqual(z.seat, state.P2)
        self.assertEqual(z.lo, 30)
        self.assertEqual(z.hi, 32)

    def test_survive_is_one_column(self) -> None:
        z = puzzle_finish_zone(
            goal="draw", min_length=20, max_length=24, human_seat=state.P2
        )
        self.assertEqual(z.style, "survive")
        self.assertIsNone(z.seat)
        self.assertEqual(z.lo, z.hi)
        self.assertEqual(z.lo, 19)

    def test_checker_only_on_winner_panel(self) -> None:
        z = puzzle_finish_zone(
            goal="win", min_length=10, max_length=12, human_seat=state.P1
        )
        # col 9 (min-1): row0 → black, row1 → white
        self.assertEqual(
            finish_zone_bg(9, 0, z, state.P1), CHECKER_BLACK
        )
        self.assertEqual(
            finish_zone_bg(9, 1, z, state.P1), CHECKER_WHITE
        )
        self.assertIsNone(finish_zone_bg(9, 0, z, state.P2))
        self.assertIsNone(finish_zone_bg(8, 0, z, state.P1))

    def test_survive_gray_white_both_panels(self) -> None:
        z = puzzle_finish_zone(
            goal="draw", min_length=5, max_length=8, human_seat=state.P1
        )
        self.assertEqual(finish_zone_bg(4, 0, z, state.P1), SURVIVE_WHITE)
        self.assertEqual(finish_zone_bg(4, 1, z, state.P2), SURVIVE_GRAY)
        self.assertIsNone(finish_zone_bg(5, 0, z, state.P1))


if __name__ == "__main__":
    unittest.main()
