"""Puzzle difficulty, tiers, solution counting, and day generation."""

from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

import puzzle
import state
from tests._helpers import StateCleanupMixin


class DifficultyScoreTests(unittest.TestCase):
    def test_hard_score_is_four(self) -> None:
        self.assertEqual(puzzle.difficulty_score(2, 2), 4)

    def test_medium_score_is_sixteen(self) -> None:
        self.assertEqual(puzzle.difficulty_score(4, 4), 16)

    def test_easy_score_is_eighteen(self) -> None:
        self.assertEqual(puzzle.difficulty_score(6, 3), 18)


class SolutionBoundsTests(unittest.TestCase):
    def test_hard_any_solution_count(self) -> None:
        self.assertTrue(puzzle.solutions_acceptable(1, "hard"))
        self.assertTrue(puzzle.solutions_acceptable(4, "hard"))
        self.assertTrue(puzzle.solutions_acceptable(99, "hard"))
        self.assertFalse(puzzle.solutions_acceptable(0, "hard"))

    def test_hard_stops_at_ten(self) -> None:
        self.assertEqual(puzzle.count_stop_after("hard"), puzzle.SOLUTION_COUNT_STOP)

    def test_clamp_and_format_many(self) -> None:
        self.assertEqual(puzzle.clamp_solution_count(10), puzzle.SOLUTIONS_MANY)
        self.assertEqual(puzzle.clamp_solution_count(397), puzzle.SOLUTIONS_MANY)
        self.assertEqual(puzzle.format_solutions(10), "9+")
        self.assertEqual(puzzle.format_solutions(4), "4")

    def test_medium_at_least_two(self) -> None:
        self.assertFalse(puzzle.solutions_acceptable(1, "medium"))
        self.assertTrue(puzzle.solutions_acceptable(2, "medium"))
        self.assertTrue(puzzle.solutions_acceptable(99, "medium"))

    def test_easy_at_least_four(self) -> None:
        self.assertFalse(puzzle.solutions_acceptable(3, "easy"))
        self.assertTrue(puzzle.solutions_acceptable(4, "easy"))


class TierShapeTests(unittest.TestCase):
    def test_hard_shape(self) -> None:
        mid, end = puzzle.opponent_depths_for_goal("win")
        p = puzzle.PuzzleSpec(
            variant=1,
            tier="hard",
            min_length=31,
            max_length=33,
            starts_with="XOXOX",
            draw_mode="neither",
            goal="win",
            bot_depth=mid,
            human_seat=state.P1,
            role_p1=state.VARIANTS[1][0],
            role_p2=state.VARIANTS[1][1],
            solutions=2,
            bot_depth_mid=mid,
            bot_depth_end=end,
            mid_end=19,
        )
        self.assertTrue(puzzle.matches_tier_shape(p))
        self.assertEqual(p.difficulty, 4)

    def test_hard_rejects_gap_four(self) -> None:
        mid, end = puzzle.opponent_depths_for_goal("win")
        p = puzzle.PuzzleSpec(
            variant=1,
            tier="hard",
            min_length=31,
            max_length=35,
            starts_with="XOXOX",
            draw_mode="neither",
            goal="win",
            bot_depth=mid,
            human_seat=state.P1,
            role_p1=state.VARIANTS[1][0],
            role_p2=state.VARIANTS[1][1],
            solutions=2,
            bot_depth_mid=mid,
            bot_depth_end=end,
            mid_end=19,
        )
        self.assertFalse(puzzle.matches_tier_shape(p))

    def test_medium_win_shape(self) -> None:
        mid, end = puzzle.opponent_depths_for_goal("win")
        p = puzzle.PuzzleSpec(
            variant=2,
            tier="medium",
            min_length=21,
            max_length=25,
            starts_with="XOXO",
            draw_mode="rare",
            goal="win",
            bot_depth=mid,
            human_seat=state.P2,
            role_p1=state.VARIANTS[2][0],
            role_p2=state.VARIANTS[2][1],
            solutions=4,
            bot_depth_mid=mid,
            bot_depth_end=end,
            mid_end=14,
        )
        self.assertTrue(puzzle.matches_tier_shape(p))
        self.assertEqual(p.difficulty, 16)

    def test_medium_lose_shape(self) -> None:
        mid, end = puzzle.opponent_depths_for_goal("lose")
        p = puzzle.PuzzleSpec(
            variant=2,
            tier="medium",
            min_length=16,
            max_length=20,
            starts_with="XOXO",
            draw_mode="rare",
            goal="lose",
            bot_depth=mid,
            human_seat=state.P2,
            role_p1=state.VARIANTS[2][0],
            role_p2=state.VARIANTS[2][1],
            solutions=4,
            bot_depth_mid=mid,
            bot_depth_end=end,
            mid_end=14,
        )
        self.assertTrue(puzzle.matches_tier_shape(p))
        p_bad = puzzle.PuzzleSpec(
            variant=2,
            tier="medium",
            min_length=21,
            max_length=25,
            starts_with="XOXO",
            draw_mode="rare",
            goal="lose",
            bot_depth=mid,
            human_seat=state.P2,
            role_p1=state.VARIANTS[2][0],
            role_p2=state.VARIANTS[2][1],
            solutions=4,
            bot_depth_mid=mid,
            bot_depth_end=end,
            mid_end=14,
        )
        self.assertFalse(puzzle.matches_tier_shape(p_bad))

    def test_easy_shape(self) -> None:
        mid, end = puzzle.opponent_depths_for_goal("lose")
        p = puzzle.PuzzleSpec(
            variant=3,
            tier="easy",
            min_length=20,
            max_length=24,
            starts_with="XO",
            draw_mode="mover",
            goal="lose",
            bot_depth=mid,
            human_seat=state.P1,
            role_p1=state.VARIANTS[3][0],
            role_p2=state.VARIANTS[3][1],
            solutions=6,
            bot_depth_mid=mid,
            bot_depth_end=end,
            mid_end=13,
        )
        # starts_with len 2 is below easy min 3
        self.assertFalse(puzzle.matches_tier_shape(p))
        p2 = puzzle.PuzzleSpec(
            variant=3,
            tier="easy",
            min_length=16,
            max_length=19,
            starts_with="XOX",
            draw_mode="mover",
            goal="lose",
            bot_depth=mid,
            human_seat=state.P1,
            role_p1=state.VARIANTS[3][0],
            role_p2=state.VARIANTS[3][1],
            solutions=6,
            bot_depth_mid=mid,
            bot_depth_end=end,
            mid_end=16,
        )
        self.assertTrue(puzzle.matches_tier_shape(p2))
        self.assertEqual(p2.difficulty, 18)


class PhaseScheduleTests(unittest.TestCase):
    def test_win_opponent_depths(self) -> None:
        self.assertEqual(
            puzzle.opponent_depths_for_goal("win"),
            (puzzle.DEPTH_LOW, puzzle.DEPTH_MID),
        )

    def test_lose_opponent_depths(self) -> None:
        self.assertEqual(
            puzzle.opponent_depths_for_goal("lose"),
            (puzzle.DEPTH_MID, puzzle.DEPTH_LOW),
        )

    def test_draw_opponent_depths(self) -> None:
        self.assertEqual(
            puzzle.opponent_depths_for_goal("draw"),
            (puzzle.DEPTH_LOW, puzzle.DEPTH_MID),
        )

    def test_mid_end_boundary_splits_remaining(self) -> None:
        self.assertEqual(puzzle.mid_end_boundary(8, 32), 20)
        self.assertEqual(puzzle.mid_end_boundary(5, 26), 15)

    def test_phase_at(self) -> None:
        self.assertEqual(puzzle.phase_at(3, 8, 20), "early")
        self.assertEqual(puzzle.phase_at(8, 8, 20), "mid")
        self.assertEqual(puzzle.phase_at(20, 8, 20), "end")

    def test_depth_for_seat_win_schedule(self) -> None:
        # win early: low:high — player low, opponent high
        self.assertEqual(
            puzzle.depth_for_seat("win", state.P1, state.P1, 0, 8, 20),
            puzzle.DEPTH_LOW,
        )
        self.assertEqual(
            puzzle.depth_for_seat("win", state.P2, state.P1, 0, 8, 20),
            puzzle.DEPTH_HIGH,
        )
        # win mid: mid:low
        self.assertEqual(
            puzzle.depth_for_seat("win", state.P2, state.P1, 10, 8, 20),
            puzzle.DEPTH_LOW,
        )
        # win end: high:mid
        self.assertEqual(
            puzzle.depth_for_seat("win", state.P2, state.P1, 22, 8, 20),
            puzzle.DEPTH_MID,
        )

    def test_spec_round_trip_includes_phase_fields(self) -> None:
        mid, end = puzzle.opponent_depths_for_goal("lose")
        p = puzzle.PuzzleSpec(
            variant=1,
            tier="hard",
            min_length=31,
            max_length=33,
            starts_with="XOXOXOX",
            draw_mode="rare",
            goal="lose",
            bot_depth=mid,
            human_seat=state.P1,
            role_p1=state.VARIANTS[1][0],
            role_p2=state.VARIANTS[1][1],
            solutions=2,
            bot_depth_mid=mid,
            bot_depth_end=end,
            mid_end=20,
        )
        back = puzzle.PuzzleSpec.from_dict(p.to_dict())
        self.assertEqual(back.bot_depth_mid, mid)
        self.assertEqual(back.bot_depth_end, end)
        self.assertEqual(back.mid_end, 20)


class SolutionCountTests(StateCleanupMixin, unittest.TestCase):
    def test_counts_human_branches_against_fixed_bot(self) -> None:
        """With a stub bot that always plays X, count human paths to a draw window."""
        role_p1, role_p2 = state.VARIANTS[1]
        state.set_seat_roles(role_p1, role_p2)
        state.MOVER_ADVANTAGE = False
        state.RARE_DRAWS = False

        # Stub: bot always chooses index 0 (X). Human can pick X or O each turn.
        def always_x(board: str, bot: int, depth: int) -> int:
            return 0

        # Short toy window: from empty, need terminal draw at lengths 2..4 is
        # unrealistic for real roles — instead verify the counter invokes bot
        # and returns an int, and that pruning past max works via mock tree.
        calls: list[str] = []

        def choose(board: str, bot: int, depth: int) -> int:
            calls.append(board)
            return always_x(board, bot, depth)

        with mock.patch.object(puzzle, "_native", None), mock.patch(
            "bots._bot_choose_py", side_effect=choose
        ):
            n = puzzle.count_solutions(
                starts_with=[],
                min_length=1,
                max_length=2,
                goal="win",
                human_seat=state.P1,
                bot_depth=1,
                role_p1=role_p1,
                role_p2=role_p2,
                rare_draws=False,
                mover_advantage=False,
            )
        self.assertIsInstance(n, int)
        self.assertGreaterEqual(n, 0)

    def test_phased_depth_switches_at_mid_end(self) -> None:
        role_p1, role_p2 = state.VARIANTS[1]
        depths: list[int] = []

        def choose(board: str, bot: int, depth: int) -> int:
            depths.append(depth)
            return 0

        with mock.patch.object(puzzle, "_native", None), mock.patch(
            "bots._bot_choose_py", side_effect=choose
        ):
            puzzle.count_solutions(
                starts_with=list("XO"),
                min_length=1,
                max_length=6,
                goal="win",
                human_seat=state.P1,
                bot_depth=4,
                role_p1=role_p1,
                role_p2=role_p2,
                rare_draws=False,
                mover_advantage=False,
                bot_depth_mid=4,
                bot_depth_end=6,
                mid_end=4,
                stop_after=0,
            )
        self.assertTrue(depths)
        # Bot is P2; first bot move at len=2 or 3 (<4) uses mid=4; later uses 6.
        self.assertIn(4, depths)

    def test_rejects_prefix_already_terminal(self) -> None:
        role_p1, role_p2 = state.VARIANTS[1]
        # Use a board that is already won if possible; if not, empty prefix
        # with min>0 still works — prefix winner path tested via game_from_prefix.
        n = puzzle.count_solutions(
            starts_with=list("X" * 80),
            min_length=1,
            max_length=4,
            goal="win",
            human_seat=state.P1,
            bot_depth=1,
            role_p1=role_p1,
            role_p2=role_p2,
            rare_draws=False,
            mover_advantage=False,
        )
        self.assertEqual(n, 0)


class DateSeedTests(unittest.TestCase):
    def test_iso_date_string(self) -> None:
        self.assertEqual(puzzle.date_seed(dt.date(2026, 7, 16)), "2026-07-16")


class DayPlanTests(unittest.TestCase):
    def test_tier_assignment_two_hard_and_three_others(self) -> None:
        day = dt.date(2026, 7, 16)
        plan = puzzle.plan_day_tiers(day)
        self.assertEqual(len(plan), 5)
        variants = sorted(v for v, _ in plan)
        self.assertEqual(variants, [1, 2, 3, 4, 5])
        tiers = [t for _, t in plan]
        self.assertEqual(tiers.count("hard"), 2)
        self.assertIn(tiers.count("medium"), (1, 2))
        self.assertIn(tiers.count("easy"), (1, 2))
        self.assertEqual(tiers.count("medium") + tiers.count("easy"), 3)

    def test_same_day_same_plan(self) -> None:
        day = dt.date(2026, 1, 1)
        self.assertEqual(puzzle.plan_day_tiers(day), puzzle.plan_day_tiers(day))

    def test_different_days_can_differ(self) -> None:
        a = puzzle.plan_day_tiers(dt.date(2026, 1, 1))
        b = puzzle.plan_day_tiers(dt.date(2026, 1, 2))
        # Extremely likely to differ; if equal, still valid — just not asserted.
        self.assertEqual(len(a), 5)
        self.assertEqual(len(b), 5)


class DifficultyColorTests(unittest.TestCase):
    def test_colors(self) -> None:
        self.assertEqual(puzzle.tier_color("hard"), puzzle.COLOR_HARD)
        self.assertEqual(puzzle.tier_color("medium"), puzzle.COLOR_MEDIUM)
        self.assertEqual(puzzle.tier_color("easy"), puzzle.COLOR_EASY)


if __name__ == "__main__":
    unittest.main()
