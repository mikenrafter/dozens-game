"""Prefix wins, play_instant shortcuts, and apply_move turn order."""

from __future__ import annotations

import unittest

import state
from tests._helpers import StateCleanupMixin

# P1 wins via four XXO triples under variant 1.
WINNING_PREFIX = list("XXOXXOXXOXXO")


class PrefixAlreadyWonTests(StateCleanupMixin, unittest.TestCase):
    def setUp(self) -> None:
        state.set_seat_roles(*state.VARIANTS[1])

    def test_game_from_prefix_detects_winner(self) -> None:
        board, turn, winner = state.game_from_prefix(WINNING_PREFIX)
        self.assertEqual("".join(board), "".join(WINNING_PREFIX))
        self.assertIsNotNone(winner)
        self.assertEqual(winner, state.P1)

    def test_play_instant_returns_immediately_on_prefix_win(self) -> None:
        board, winner = state.play_instant(
            {0: 1, 1: 1},
            start_with=WINNING_PREFIX,
            max_moves=5,
        )
        self.assertEqual(board, "".join(WINNING_PREFIX))
        self.assertEqual(winner, state.P1)


class ApplyMoveTurnSwapTests(StateCleanupMixin, unittest.TestCase):
    def setUp(self) -> None:
        state.set_seat_roles(*state.VARIANTS[1])

    def test_alternating_turns_follow_symbols(self) -> None:
        board: list[str] = []
        turn = state.P1
        x_idx = state.SYMBOLS.index("X")
        o_idx = state.SYMBOLS.index("O")

        turn, result = state.apply_move(board, turn, x_idx)
        self.assertEqual(board, ["X"])
        self.assertEqual(turn, state.P2)
        self.assertIsNone(result)

        turn, result = state.apply_move(board, turn, o_idx)
        self.assertEqual(board, ["X", "O"])
        self.assertEqual(turn, state.P1)
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
