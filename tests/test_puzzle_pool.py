"""Seeded daily index picks and catalog loading from output/puzzles.csv."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import puzzle
import puzzle_pool
import state


def _row(
    *,
    variant: int = 1,
    tier: str = "easy",
    starts: str = "XOX",
    min_l: int = 16,
    max_l: int = 19,
    goal: str = "win",
    sols: int = 4,
    status: str = "counted",
) -> dict:
    mid, end = puzzle.opponent_depths_for_goal(goal)  # type: ignore[arg-type]
    a, b = state.VARIANTS[variant]
    early = len(starts)
    return {
        "day": "2026-07-16",
        "variant": str(variant),
        "tier": tier,
        "path_index": "0",
        "starts_with": starts,
        "min_length": str(min_l),
        "max_length": str(max_l),
        "draw_mode": "neither",
        "goal": goal,
        "bot_depth": str(mid),
        "bot_depth_mid": str(mid),
        "bot_depth_end": str(end),
        "mid_end": str(early + (max_l - early) // 2),
        "human_seat": "0",
        "role_p1": a,
        "role_p2": b,
        "mc_hits": "1",
        "solutions": str(sols),
        "elapsed_ms": "1",
        "status": status,
    }


def _write_csv(path: Path, rows: list[dict]) -> None:
    import csv

    fields = list(rows[0].keys()) if rows else []
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)


class RerouteTests(unittest.TestCase):
    def test_example_from_spec(self) -> None:
        # puzzles [h,h,h,h,m,m,m,e,e,e]; solved [1,1,0,0,0,1,0,0,0,0]
        # raw [1,0,6,5,7,8] → [2,3,6,7,8,9]
        solved = {0, 1, 5}
        raw = [1, 0, 6, 5, 7, 8]
        got = puzzle_pool.reroute_indices(
            raw, 10, solved=solved, skip_solved=True
        )
        self.assertEqual(got, [2, 3, 6, 7, 8, 9])

    def test_collision_without_skip_solved(self) -> None:
        got = puzzle_pool.reroute_indices([1, 1, 1], 5, skip_solved=False)
        self.assertEqual(got, [1, 2, 3])


def _catalog_with_tiers(n_hard: int = 5, n_medium: int = 5, n_easy: int = 5) -> list:
    out: list[puzzle.PuzzleSpec] = []
    for tier, n, min_l, max_l, sols in (
        ("hard", n_hard, 31, 33, 1),
        ("medium", n_medium, 20, 24, 2),
        ("easy", n_easy, 16, 19, 4),
    ):
        for _ in range(n):
            a, b = state.VARIANTS[1]
            mid, end = puzzle.opponent_depths_for_goal("win")
            starts = "XOXOX" if tier == "hard" else ("XOXO" if tier == "medium" else "XOX")
            p = puzzle.PuzzleSpec(
                variant=1,
                tier=tier,  # type: ignore[arg-type]
                min_length=min_l,
                max_length=max_l,
                starts_with=starts,
                draw_mode="neither",
                goal="win",
                bot_depth=mid,
                human_seat=0,
                role_p1=a,
                role_p2=b,
                solutions=sols,
                bot_depth_mid=mid,
                bot_depth_end=end,
                mid_end=min_l - 2,
                catalog_index=len(out),
            )
            out.append(p)
    return out


class DailySlotTests(unittest.TestCase):
    def test_slot_tiers_shape(self) -> None:
        day = dt.date(2026, 7, 16)
        tiers = puzzle_pool.daily_slot_tiers(day)
        self.assertEqual(len(tiers), 5)
        self.assertEqual(tiers[0], "hard")
        self.assertEqual(tiers[1], "hard")
        self.assertEqual(tiers[2], "medium")
        self.assertIn(tiers[3], ("easy", "medium"))
        self.assertEqual(tiers[4], "easy")

    def test_slot4_deterministic_per_day(self) -> None:
        day = dt.date(2026, 7, 16)
        a = puzzle_pool.daily_slot_tiers(day)
        b = puzzle_pool.daily_slot_tiers(day)
        self.assertEqual(a, b)
        other = puzzle_pool.daily_slot_tiers(dt.date(2026, 7, 17))
        # Different days may still collide on slot4; only require determinism above.
        self.assertEqual(len(other), 5)

    def test_select_day_indices_honors_tiers(self) -> None:
        catalog = _catalog_with_tiers()
        day = dt.date(2026, 7, 16)
        indices = puzzle_pool.select_day_indices(day, catalog)
        self.assertEqual(len(indices), puzzle_pool.DAILY_COUNT)
        tiers = [catalog[i].tier for i in indices]
        expected = puzzle_pool.daily_slot_tiers(day)
        self.assertEqual(tiers, expected)
        self.assertEqual(len(set(indices)), len(indices))

    def test_select_day_indices_deterministic(self) -> None:
        catalog = _catalog_with_tiers()
        day = dt.date(2026, 7, 16)
        a = puzzle_pool.select_day_indices(day, catalog)
        b = puzzle_pool.select_day_indices(day, catalog)
        self.assertEqual(a, b)
        c = puzzle_pool.select_day_indices(dt.date(2026, 7, 17), catalog)
        self.assertNotEqual(a, c)

    def test_skip_solved_reroutes_within_tier(self) -> None:
        catalog = _catalog_with_tiers(n_hard=4, n_medium=3, n_easy=3)
        day = dt.date(2026, 7, 16)
        first = puzzle_pool.select_day_indices(day, catalog)
        solved = {first[0]}
        second = puzzle_pool.select_day_indices(
            day, catalog, solved=solved, skip_solved=True
        )
        self.assertEqual(len(second), 5)
        self.assertNotIn(first[0], second)
        self.assertEqual(
            [catalog[i].tier for i in second],
            puzzle_pool.daily_slot_tiers(day),
        )


class DemoEnvTests(unittest.TestCase):
    def test_today_uses_demo_date(self) -> None:
        with mock.patch.dict(
            os.environ, {puzzle_pool.ENV_DEMO_DATE: "2026-07-19"}, clear=False
        ):
            self.assertEqual(puzzle_pool.today(), dt.date(2026, 7, 19))
            self.assertEqual(puzzle_pool.demo_date(), dt.date(2026, 7, 19))

    def test_today_falls_back_without_demo_date(self) -> None:
        env = {
            k: v
            for k, v in os.environ.items()
            if k != puzzle_pool.ENV_DEMO_DATE
        }
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(puzzle_pool.demo_date())
            self.assertEqual(puzzle_pool.today(), dt.date.today())

    def test_demo_daily_puzzles_pins_indices_for_demo_day(self) -> None:
        catalog = _catalog_with_tiers()
        pinned = [0, 1, 5, 10, 11]
        day = dt.date(2026, 7, 19)
        with mock.patch.dict(
            os.environ,
            {
                puzzle_pool.ENV_DEMO_DATE: "2026-07-19",
                puzzle_pool.ENV_DEMO_DAILY_PUZZLES: "0,1,5,10,11",
            },
            clear=False,
        ):
            self.assertEqual(puzzle_pool.demo_daily_puzzles(), pinned)
            self.assertEqual(
                puzzle_pool.select_day_indices(day, catalog), pinned
            )
            # Other days still use seeded selection.
            other = puzzle_pool.select_day_indices(dt.date(2026, 7, 18), catalog)
            self.assertNotEqual(other, pinned)

    def test_demo_daily_puzzles_drops_out_of_range(self) -> None:
        catalog = _catalog_with_tiers()
        with mock.patch.dict(
            os.environ,
            {
                puzzle_pool.ENV_DEMO_DATE: "2026-07-19",
                puzzle_pool.ENV_DEMO_DAILY_PUZZLES: "0,9999,1",
            },
            clear=False,
        ):
            self.assertEqual(
                puzzle_pool.select_day_indices(dt.date(2026, 7, 19), catalog),
                [0, 1],
            )


class CatalogLoadTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.csv = Path(self._tmp.name) / "probe_day_explore.csv"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_loads_counted_shape_only(self) -> None:
        rows = [
            _row(tier="easy", sols=4, status="counted"),
            _row(tier="easy", sols=4, status="bad_shape", starts="XXXX"),
            _row(
                tier="hard",
                sols=1,
                status="counted",
                starts="XOXOX",
                min_l=31,
                max_l=33,
                goal="win",
            ),
            _row(tier="easy", sols=1, status="counted"),  # below easy min sols
        ]
        _write_csv(self.csv, rows)
        cat = puzzle_pool.load_puzzle_list(path=self.csv)
        self.assertEqual(len(cat), 2)
        self.assertEqual(cat[0].catalog_index, 0)
        self.assertEqual(cat[1].tier, "hard")
        self.assertEqual(cat[1].catalog_index, 1)

    def test_filter_and_goal_label(self) -> None:
        rows = [
            _row(tier="easy", goal="draw", sols=4),
            _row(
                tier="hard",
                sols=2,
                starts="XOXOX",
                min_l=31,
                max_l=33,
                goal="lose",
            ),
        ]
        _write_csv(self.csv, rows)
        cat = puzzle_pool.load_puzzle_list(path=self.csv)
        only_draw = puzzle_pool.filter_puzzles(cat, goal="draw")
        self.assertEqual(len(only_draw), 1)
        self.assertEqual(puzzle_pool.goal_label("draw"), "survive")
        depths = puzzle_pool.format_bot_depths(4, 6)
        self.assertIn("\u2192", depths)


if __name__ == "__main__":
    unittest.main()
