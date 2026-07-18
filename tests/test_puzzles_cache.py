"""Atomic puzzles-cache.json load/save/recovery (catalog-index based)."""

from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import puzzle
import puzzle_pool
import puzzles_cache
import state


def _sample_puzzle(
    variant: int = 1,
    *,
    solved: bool = False,
    catalog_index: int = 0,
    tier: str = "easy",
) -> puzzle.PuzzleSpec:
    a, b = state.VARIANTS[variant]
    mid, end = puzzle.opponent_depths_for_goal("win")
    if tier == "hard":
        min_l, max_l, sols, starts = 31, 33, 1, "XOXOX"
    elif tier == "medium":
        min_l, max_l, sols, starts = 20, 24, 2, "XOXO"
    else:
        min_l, max_l, sols, starts = 16, 19, 4, "XOX"
    return puzzle.PuzzleSpec(
        variant=variant,
        tier=tier,  # type: ignore[arg-type]
        min_length=min_l,
        max_length=max_l,
        starts_with=starts,
        draw_mode="neither",
        goal="win",
        bot_depth=mid,
        human_seat=state.P1,
        role_p1=a,
        role_p2=b,
        solutions=sols,
        solved=solved,
        bot_depth_mid=mid,
        bot_depth_end=end,
        mid_end=min_l - 2,
        catalog_index=catalog_index,
    )


def _mixed_catalog(n: int = 20) -> list[puzzle.PuzzleSpec]:
    tiers = ("hard", "hard", "medium", "easy", "medium")
    return [
        _sample_puzzle(catalog_index=i, tier=tiers[i % len(tiers)])
        for i in range(n)
    ]


class AtomicCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cache = self.root / "puzzles-cache.json"
        self.staging = self.root / "puzzles-cache.new.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_write_uses_staging_then_replace(self) -> None:
        data = {"solved_indices": [1], "days": {"2026-07-16": [0, 1, 2, 3, 4]}}
        puzzles_cache.write_cache(data, cache_path=self.cache)
        self.assertTrue(self.cache.is_file())
        self.assertFalse(self.staging.exists())
        loaded = json.loads(self.cache.read_text())
        self.assertIn("days", loaded)
        self.assertIn("2026-07-16", loaded["days"])

    def test_startup_recovers_orphan_staging(self) -> None:
        old = {"solved_indices": [], "days": {"2026-07-15": [1]}}
        self.cache.write_text(json.dumps(old))
        fresh = {"solved_indices": [2], "days": {"2026-07-16": [0, 1, 2, 3, 4]}}
        self.staging.write_text(json.dumps(fresh))
        puzzles_cache.recover_staging(cache_path=self.cache)
        self.assertFalse(self.staging.exists())
        loaded = json.loads(self.cache.read_text())
        self.assertIn("2026-07-16", loaded["days"])
        self.assertNotIn("2026-07-15", loaded["days"])

    def test_merge_never_clears_prior_days(self) -> None:
        day1 = dt.date(2026, 7, 15)
        day2 = dt.date(2026, 7, 16)
        puzzles = [_sample_puzzle(catalog_index=i) for i in range(5)]
        puzzles_cache.put_day(day1, puzzles, cache_path=self.cache)
        puzzles_cache.put_day(day2, puzzles, cache_path=self.cache)
        store = puzzles_cache.load_cache(cache_path=self.cache)
        self.assertIn(day1.isoformat(), store["days"])
        self.assertIn(day2.isoformat(), store["days"])

    def test_mark_solved_persists_by_index(self) -> None:
        day = dt.date(2026, 7, 16)
        puzzles = [_sample_puzzle(catalog_index=i) for i in range(5)]
        puzzles_cache.put_day(day, puzzles, cache_path=self.cache)
        puzzles_cache.mark_solved(day, 3, cache_path=self.cache)
        self.assertIn(3, puzzles_cache.solved_indices(cache_path=self.cache))

    def test_ensure_day_selects_from_catalog_no_generation(self) -> None:
        day = dt.date(2026, 7, 16)
        catalog = _mixed_catalog(20)
        with mock.patch(
            "puzzle.generate_day_puzzles", side_effect=AssertionError("should not run")
        ):
            got = puzzles_cache.ensure_day(
                day, cache_path=self.cache, catalog=catalog
            )
        self.assertEqual(len(got), puzzle_pool.DAILY_COUNT)
        self.assertTrue(all(p.catalog_index is not None for p in got))
        self.assertEqual(
            [p.tier for p in got],
            puzzle_pool.daily_slot_tiers(day),
        )


if __name__ == "__main__":
    unittest.main()
