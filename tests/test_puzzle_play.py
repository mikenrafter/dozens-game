"""Puzzle play outcome checks — solved only inside the length window."""

from __future__ import annotations

import unittest

import puzzle
import state
from tests._helpers import StateCleanupMixin


class PuzzleSolvedCheckTests(StateCleanupMixin, unittest.TestCase):
    def test_win_in_window_is_solved(self) -> None:
        self.assertTrue(
            puzzle.is_puzzle_solved(
                goal="win",
                human_seat=state.P1,
                winner=state.P1,
                length=32,
                min_length=31,
                max_length=33,
            )
        )

    def test_wrong_outcome_not_solved(self) -> None:
        self.assertFalse(
            puzzle.is_puzzle_solved(
                goal="win",
                human_seat=state.P1,
                winner=state.P2,
                length=32,
                min_length=31,
                max_length=33,
            )
        )

    def test_outside_window_not_solved(self) -> None:
        self.assertFalse(
            puzzle.is_puzzle_solved(
                goal="draw",
                human_seat=state.P1,
                winner=state.DRAW,
                length=30,
                min_length=31,
                max_length=33,
            )
        )

    def test_draw_survive_to_min_while_ongoing(self) -> None:
        """Draw = no win/lose before min_length; ongoing at min counts."""
        self.assertTrue(
            puzzle.is_puzzle_solved(
                goal="draw",
                human_seat=state.P1,
                winner=None,
                length=31,
                min_length=31,
                max_length=33,
            )
        )

    def test_draw_rejects_decisive_in_window(self) -> None:
        self.assertFalse(
            puzzle.is_puzzle_solved(
                goal="draw",
                human_seat=state.P1,
                winner=state.P1,
                length=32,
                min_length=31,
                max_length=33,
            )
        )

    def test_draw_accepts_draw_terminal_in_window(self) -> None:
        self.assertTrue(
            puzzle.is_puzzle_solved(
                goal="draw",
                human_seat=state.P1,
                winner=state.DRAW,
                length=32,
                min_length=31,
                max_length=33,
            )
        )

    def test_lose_goal_in_window(self) -> None:
        self.assertTrue(
            puzzle.is_puzzle_solved(
                goal="lose",
                human_seat=state.P1,
                winner=state.P2,
                length=24,
                min_length=21,
                max_length=25,
            )
        )

    def test_lose_outside_window_not_solved(self) -> None:
        self.assertFalse(
            puzzle.is_puzzle_solved(
                goal="lose",
                human_seat=state.P1,
                winner=state.P2,
                length=18,
                min_length=21,
                max_length=25,
            )
        )

    def test_win_outside_window_not_solved(self) -> None:
        self.assertFalse(
            puzzle.is_puzzle_solved(
                goal="win",
                human_seat=state.P1,
                winner=state.P1,
                length=28,
                min_length=31,
                max_length=33,
            )
        )


if __name__ == "__main__":
    unittest.main()
