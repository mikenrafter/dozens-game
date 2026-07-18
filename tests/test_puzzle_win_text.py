"""Puzzle-mode-aware end-of-game status text (ui.puzzle_result_text / status_line)."""

from __future__ import annotations

import unittest

import state
import theme
import ui


class PuzzleResultTextTests(unittest.TestCase):
    def test_win_goal_solved_when_human_wins(self) -> None:
        text = ui.puzzle_result_text(
            goal="win",
            human_seat=state.P1,
            winner=state.P1,
            length=18,
            min_length=16,
            max_length=19,
        )
        self.assertIn("solved", text.lower())
        self.assertNotIn("failed", text.lower())

    def test_win_goal_failed_when_human_loses(self) -> None:
        text = ui.puzzle_result_text(
            goal="win",
            human_seat=state.P1,
            winner=state.P2,
            length=18,
            min_length=16,
            max_length=19,
        )
        self.assertIn("failed", text.lower())

    def test_lose_goal_solved_when_human_loses(self) -> None:
        text = ui.puzzle_result_text(
            goal="lose",
            human_seat=state.P1,
            winner=state.P2,
            length=18,
            min_length=16,
            max_length=19,
        )
        self.assertIn("solved", text.lower())

    def test_lose_goal_failed_when_human_wins(self) -> None:
        text = ui.puzzle_result_text(
            goal="lose",
            human_seat=state.P1,
            winner=state.P1,
            length=18,
            min_length=16,
            max_length=19,
        )
        self.assertIn("failed", text.lower())

    def test_draw_goal_solved_when_still_ongoing_in_window(self) -> None:
        text = ui.puzzle_result_text(
            goal="draw",
            human_seat=state.P1,
            winner=None,
            length=17,
            min_length=16,
            max_length=19,
        )
        self.assertIn("solved", text.lower())
        self.assertIn("survive", text.lower())

    def test_draw_goal_failed_when_decisive_before_min_length(self) -> None:
        text = ui.puzzle_result_text(
            goal="draw",
            human_seat=state.P1,
            winner=state.P1,
            length=12,
            min_length=16,
            max_length=19,
        )
        self.assertIn("failed", text.lower())


class StatusLinePuzzleCtxTests(unittest.TestCase):
    def setUp(self) -> None:
        theme.enable_kissy(False)

    def test_puzzle_ctx_overrides_standard_win_wording(self) -> None:
        ctx = ui.PuzzleStatusCtx(
            goal="win", human_seat=state.P1, length=18, min_length=16, max_length=19
        )
        text = ui.status_line(state.P1, state.P1, {}, False, puzzle_ctx=ctx)
        self.assertIn("Puzzle solved", text)
        self.assertNotIn("dozen", text.lower())

    def test_no_puzzle_ctx_keeps_standard_wording(self) -> None:
        text = ui.status_line(state.P1, state.P1, {}, False)
        self.assertIn("dozen", text.lower())

    def test_puzzle_ctx_ignored_mid_game(self) -> None:
        ctx = ui.PuzzleStatusCtx(
            goal="win", human_seat=state.P1, length=18, min_length=16, max_length=19
        )
        text = ui.status_line(state.P1, None, {}, False, puzzle_ctx=ctx)
        self.assertIn("turn", text.lower())


if __name__ == "__main__":
    unittest.main()
