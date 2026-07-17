"""Bot search pruning for immediate wins and losses."""

from __future__ import annotations

import unittest

import bots
import state
from tests._helpers import StateCleanupMixin

# P2 to move; one X wins for P2 → loss for P1 bot.
OPP_IMMEDIATE_WIN_BOARD = "XXXXXXXXXXX"
# P1 to move; one O wins for P1.
BOT_IMMEDIATE_WIN_BOARD = "XXXXXOXXXXOXXX"


class ImmediateWinPruningTests(StateCleanupMixin, unittest.TestCase):
    def setUp(self) -> None:
        state.set_seat_roles(*state.VARIANTS[1])
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = False
        state.RARE_DRAWS = False

    def test_side_to_move_can_win_in_one_symbol(self) -> None:
        won = False
        for sym in state.SYMBOLS:
            if bots.outcome(BOT_IMMEDIATE_WIN_BOARD + sym, state.P1) == bots.WIN_SCORE:
                won = True
                break
        self.assertTrue(won)

    def test_opp_has_immediate_win_when_opponent_can_force_win(self) -> None:
        self.assertEqual(len(OPP_IMMEDIATE_WIN_BOARD) % 2, 1)
        self.assertTrue(
            bots._opp_has_immediate_win(OPP_IMMEDIATE_WIN_BOARD, state.P1)
        )

    def test_bot_search_penalizes_immediate_opponent_win(self) -> None:
        turn = state.P2 if len(OPP_IMMEDIATE_WIN_BOARD) % 2 else state.P1
        score = bots.bot_search(
            OPP_IMMEDIATE_WIN_BOARD, turn, state.P1, depth=3, ply=0
        )
        self.assertLessEqual(score, -bots.WIN_SCORE // 2)


if __name__ == "__main__":
    unittest.main()
