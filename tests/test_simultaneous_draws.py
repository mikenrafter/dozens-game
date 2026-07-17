"""Simultaneous wins, draw modes, and IGNORED_PATTERNS scoping."""

from __future__ import annotations

import unittest

import bots
import state
from tests._helpers import StateCleanupMixin

# Both seats win under variant 1 (verified).
SIMULTANEOUS_BOARD = "XXOXXOXXOXXOOXXOXXOXXOXX"

# Rare pass-through: 3(4O)-4(3O) vs 3(4X)-4(3X).
RARE_PASS_BOARD = "OOOOOOOOOOOOOOOXOOOXOOOX"
RARE_PASS_ROLES = ("3(4O)-4(3O)", "3(4X)-4(3X)")


class SimultaneousDrawTests(StateCleanupMixin, unittest.TestCase):
    def setUp(self) -> None:
        state.set_seat_roles(*state.VARIANTS[1])
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = False
        state.RARE_DRAWS = False

    def test_neither_mode_is_draw(self) -> None:
        self.assertEqual(bots.outcome(SIMULTANEOUS_BOARD, state.P1), 0)

    def test_mover_advantage_last_stone_wins(self) -> None:
        state.MOVER_ADVANTAGE = True
        self.assertEqual(len(SIMULTANEOUS_BOARD) % 2, 0)
        self.assertEqual(bots.outcome(SIMULTANEOUS_BOARD, state.P2), bots.WIN_SCORE)
        self.assertEqual(bots.outcome(SIMULTANEOUS_BOARD, state.P1), -bots.WIN_SCORE)

    def test_rare_draws_does_not_always_return_zero(self) -> None:
        state.RARE_DRAWS = True
        before = set(state.IGNORED_PATTERNS)
        score = bots.outcome(SIMULTANEOUS_BOARD, state.P1)
        self.assertIsNotNone(score)
        self.assertNotEqual(score, 0)
        self.assertTrue(state.IGNORED_PATTERNS > before)


class IgnoredScopeTests(StateCleanupMixin, unittest.TestCase):
    def test_ignored_branch_restores_on_exit(self) -> None:
        state.IGNORED_PATTERNS.clear()
        state.IGNORED_PATTERNS.add("pre")
        pre = set(state.IGNORED_PATTERNS)
        with bots._ignored_branch({"branch_a", "branch_b"}):
            self.assertEqual(state.IGNORED_PATTERNS, {"branch_a", "branch_b"})
        self.assertEqual(state.IGNORED_PATTERNS, pre)

    def test_play_instant_clears_ignored_each_call_and_restores(self) -> None:
        state.set_seat_roles(*state.VARIANTS[1])
        state.IGNORED_PATTERNS.clear()
        prev = set(state.IGNORED_PATTERNS)

        state.play_instant(
            {0: 1, 1: 1},
            max_moves=8,
            start_with=["X", "O"],
            rare_draws=True,
        )
        self.assertEqual(state.IGNORED_PATTERNS, prev)

        state.play_instant(
            {0: 1, 1: 1},
            max_moves=8,
            start_with=["X"],
            rare_draws=True,
        )
        self.assertEqual(state.IGNORED_PATTERNS, prev)


class RarePassThroughTests(StateCleanupMixin, unittest.TestCase):
    def setUp(self) -> None:
        state.set_seat_roles(*RARE_PASS_ROLES)
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = False
        state.RARE_DRAWS = True

    def test_resolve_rare_simultaneous_passes_through(self) -> None:
        before = set(state.IGNORED_PATTERNS)
        resolved = bots._resolve_rare_simultaneous(RARE_PASS_BOARD, state.P1)
        self.assertIsNone(resolved)
        self.assertTrue(state.IGNORED_PATTERNS > before)

    def test_outcome_passes_through_under_rare_draws(self) -> None:
        before = set(state.IGNORED_PATTERNS)
        score = bots.outcome(RARE_PASS_BOARD, state.P1)
        self.assertIsNone(score)
        self.assertTrue(state.IGNORED_PATTERNS > before)


if __name__ == "__main__":
    unittest.main()
