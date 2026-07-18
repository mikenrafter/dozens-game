"""Piecemeal bot probe + shared catalog."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import bots
import puzzle_catalog
import state
from tests._helpers import StateCleanupMixin


class BotProbeTests(StateCleanupMixin, unittest.TestCase):
    def setUp(self) -> None:
        state.set_seat_roles(*state.VARIANTS[1])
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = False
        state.RARE_DRAWS = False

    def test_probe_extend_on_empty(self) -> None:
        cache: dict = {}
        p = bots.bot_probe("", state.P1, depth=2, cache=cache)
        self.assertEqual(p.kind, "extend")
        self.assertIn(p.best_choice, (0, 1))
        self.assertGreater(len(cache), 0)

    def test_best_move_matches_choose_without_blunder_phase(self) -> None:
        # At move_n where blunder doesn't trigger for depth 4 early board.
        board = "X"
        choice, score = bots.bot_best_move(board, state.P2, 3)
        self.assertIn(choice, (0, 1))
        self.assertIsInstance(score, int)


class CatalogTests(unittest.TestCase):
    def test_append_and_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "catalog.csv"
            e = puzzle_catalog.CatalogEntry(
                role_p1=state.VARIANTS[1][0],
                role_p2=state.VARIANTS[1][1],
                draw_mode="neither",
                board="XOX",
                length=3,
                turn=1,
                kind="extend",
                winner="",
                seal="",
                analyzer_depth=12,
                best_choice=0,
                score=10,
            )
            puzzle_catalog.append_entries([e], path=path)
            idx = puzzle_catalog.load_index(path)
            hit = puzzle_catalog.lookup(
                idx,
                role_p1=e.role_p1,
                role_p2=e.role_p2,
                draw_mode="neither",
                board="XOX",
            )
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit.best_choice, 0)


if __name__ == "__main__":
    unittest.main()
