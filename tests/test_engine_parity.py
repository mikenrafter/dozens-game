"""Parity checks between Python search and kissytape_engine."""

from __future__ import annotations

import unittest

import bots
import puzzle
import state
from tests._helpers import StateCleanupMixin

try:
    import kissytape_engine as _native
except ImportError:  # pragma: no cover
    _native = None


def _engine_goals_for_roles(role_p1: str, role_p2: str):
    goals = (state.ROLE_GOALS[role_p1], state.ROLE_GOALS[role_p2])
    return tuple(
        tuple((length, anchor, side) for length, anchor, side in seat)
        for seat in goals
    )


@unittest.skipIf(_native is None, "kissytape_engine not built")
class EngineChooseParityTests(StateCleanupMixin, unittest.TestCase):
    def setUp(self) -> None:
        state.set_seat_roles(*state.VARIANTS[1])
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = False
        state.RARE_DRAWS = False

    def _assert_choose(self, board: str, bot: int, depth: int) -> None:
        ignored = list(state.IGNORED_PATTERNS)
        py = bots._bot_choose_py(board, bot, depth)
        native = _native.choose(
            board,
            bot,
            depth,
            bots._engine_goals(),
            state.RARE_DRAWS,
            state.MOVER_ADVANTAGE,
            ignored,
        )
        self.assertEqual(py, native, msg=f"board={board!r} bot={bot} depth={depth}")

    def test_empty_and_short_boards_depths(self) -> None:
        for depth in (1, 2, 3, 4):
            for board in ("", "X", "XO", "XOX", "XOXO", "XXXX"):
                turn = state.P1 if len(board) % 2 == 0 else state.P2
                self._assert_choose(board, turn, depth)

    def test_draw_modes(self) -> None:
        board = "XOXOXO"
        turn = state.P1 if len(board) % 2 == 0 else state.P2
        for rare, adv in ((False, False), (True, False), (False, True)):
            state.RARE_DRAWS = rare
            state.MOVER_ADVANTAGE = adv
            state.IGNORED_PATTERNS.clear()
            for depth in (1, 2, 3):
                self._assert_choose(board, turn, depth)

    def test_variant_two(self) -> None:
        state.set_seat_roles(*state.VARIANTS[2])
        for depth in (1, 2, 3):
            self._assert_choose("XOXOX", state.P2, depth)


@unittest.skipIf(_native is None, "kissytape_engine not built")
class EngineCountParityTests(StateCleanupMixin, unittest.TestCase):
    def setUp(self) -> None:
        state.set_seat_roles(*state.VARIANTS[1])
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = False
        state.RARE_DRAWS = False

    def _assert_count(self, **kwargs) -> None:
        py = puzzle._count_solutions_py(**kwargs)
        role_p1 = kwargs["role_p1"]
        role_p2 = kwargs["role_p2"]
        native = _native.count_solutions(
            list(kwargs["starts_with"]),
            kwargs["min_length"],
            kwargs["max_length"],
            kwargs["goal"],
            kwargs["human_seat"],
            kwargs["bot_depth"],
            _engine_goals_for_roles(role_p1, role_p2),
            kwargs.get("rare_draws", False),
            kwargs.get("mover_advantage", False),
            kwargs.get("stop_after"),
            kwargs.get("bot_depth_mid"),
            kwargs.get("bot_depth_end"),
            kwargs.get("mid_end"),
        )
        self.assertEqual(py, native, msg=repr(kwargs))

    def test_short_win_window(self) -> None:
        role_p1, role_p2 = state.VARIANTS[1]
        self._assert_count(
            starts_with=["X", "O", "X"],
            min_length=6,
            max_length=8,
            goal="win",
            human_seat=state.P1,
            bot_depth=2,
            role_p1=role_p1,
            role_p2=role_p2,
        )

    def test_short_draw_window_phased(self) -> None:
        role_p1, role_p2 = state.VARIANTS[1]
        self._assert_count(
            starts_with=["X", "O"],
            min_length=4,
            max_length=6,
            goal="draw",
            human_seat=state.P1,
            bot_depth=2,
            role_p1=role_p1,
            role_p2=role_p2,
            bot_depth_mid=2,
            bot_depth_end=3,
            mid_end=5,
        )

    def test_rare_draws_short(self) -> None:
        role_p1, role_p2 = state.VARIANTS[1]
        self._assert_count(
            starts_with=["X", "O", "X", "O"],
            min_length=6,
            max_length=8,
            goal="lose",
            human_seat=state.P2,
            bot_depth=1,
            role_p1=role_p1,
            role_p2=role_p2,
            rare_draws=True,
        )


if __name__ == "__main__":
    unittest.main()
