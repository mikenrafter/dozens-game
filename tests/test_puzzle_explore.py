"""Parallel indexed path exploration with CSV cache + CPU-scaled pool."""

from __future__ import annotations

import csv
import datetime as dt
import multiprocessing as mp
import os
import time
import unittest
from pathlib import Path
from unittest import mock

import puzzle
import puzzle_explore
import state


class PathIndexTests(unittest.TestCase):
    def test_same_index_same_candidate(self) -> None:
        day = dt.date(2026, 7, 16)

        def fake_play(**kwargs):
            # Long enough for hard/medium/easy windows under phased sampler.
            board = list("XO" * 18)  # 36
            return board, state.P1

        with mock.patch("puzzle._play_bot_vs_bot", side_effect=fake_play):
            a = puzzle_explore.candidate_at(day, 1, "easy", 42)
            b = puzzle_explore.candidate_at(day, 1, "easy", 42)
        self.assertEqual(a.to_dict(), b.to_dict())

    def test_different_index_can_differ(self) -> None:
        day = dt.date(2026, 7, 16)
        seen: list[int] = []

        def fake_sample(rng, variant, tier):
            seen.append(rng.randint(0, 10**9))
            return _quick_cand(min_length=16 + len(seen), max_length=19)

        with mock.patch("puzzle._sample_candidate", side_effect=fake_sample):
            a = puzzle_explore.candidate_at(day, 1, "easy", 0)
            b = puzzle_explore.candidate_at(day, 1, "easy", 1)
        self.assertNotEqual(a.min_length, b.min_length)
        self.assertNotEqual(seen[0], seen[1])


def _quick_cand(**overrides) -> puzzle.PuzzleSpec:
    mid, end = puzzle.opponent_depths_for_goal("win")
    base = dict(
        variant=1,
        tier="easy",
        min_length=16,
        max_length=19,
        starts_with="XOX",
        draw_mode="rare",
        goal="win",
        bot_depth=mid,
        human_seat=0,
        role_p1=state.VARIANTS[1][0],
        role_p2=state.VARIANTS[1][1],
        solutions=puzzle._tier_solution_placeholder("easy"),
        bot_depth_mid=mid,
        bot_depth_end=end,
        mid_end=13,
        witness_suffix="XO",
    )
    base.update(overrides)
    return puzzle.PuzzleSpec(**base)  # type: ignore[arg-type]


class ExplorationCsvTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.id().replace(".", "_") + "_explore.csv")
        if self.tmp.exists():
            self.tmp.unlink()

    def tearDown(self) -> None:
        if self.tmp.exists():
            self.tmp.unlink()

    def test_ensure_creates_missing_file_with_header(self) -> None:
        nested = self.tmp.parent / "missing_dir" / "cache.csv"
        if nested.exists():
            nested.unlink()
        if nested.parent.exists():
            nested.parent.rmdir()
        puzzle_explore._ensure_header(nested)
        self.assertTrue(nested.is_file())
        self.assertIn("path_index", nested.read_text().splitlines()[0])
        nested.unlink()
        nested.parent.rmdir()

    def test_append_and_load_done_indices(self) -> None:
        rows = [
            puzzle_explore.PathResult(
                day="2026-07-16",
                variant=1,
                tier="easy",
                path_index=0,
                starts_with="XOX",
                min_length=10,
                max_length=14,
                draw_mode="neither",
                goal="win",
                bot_depth=4,
                human_seat=0,
                role_p1=state.VARIANTS[1][0],
                role_p2=state.VARIANTS[1][1],
                mc_hits=0,
                solutions=-1,
                elapsed_ms=1,
                status="skipped_no_witness",
            )
        ]
        puzzle_explore.append_results(rows, path=self.tmp)
        puzzle_explore.append_results(rows, path=self.tmp)  # second append
        done = puzzle_explore.loaded_indices(
            "2026-07-16", 1, "easy", path=self.tmp
        )
        self.assertEqual(done, {0})
        text = self.tmp.read_text()
        self.assertEqual(text.count("\n"), 3)  # header + 2 data

    def test_find_hit_in_csv(self) -> None:
        a, b = state.VARIANTS[2]
        row = puzzle_explore.PathResult(
            day="2026-07-16",
            variant=2,
            tier="medium",
            path_index=7,
            starts_with="XOXO",
            min_length=21,
            max_length=25,
            draw_mode="rare",
            goal="draw",
            bot_depth=6,
            human_seat=1,
            role_p1=a,
            role_p2=b,
            mc_hits=2,
            solutions=4,
            elapsed_ms=10,
            status="counted",
        )
        puzzle_explore.append_results([row], path=self.tmp)
        hit = puzzle_explore.find_cached_hit(
            "2026-07-16", 2, "medium", path=self.tmp
        )
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit.solutions, 4)
        self.assertEqual(hit.variant, 2)

    def _write_raw_csv(self, header: str, *data_rows: str) -> None:
        with open(self.tmp, "w", encoding="utf-8", newline="") as f:
            f.write(header + "\n")
            for row in data_rows:
                f.write(row + "\n")

    def test_migrate_old_17col_format(self) -> None:
        """Old format (no phased-depth fields) is migrated; cached hits remain findable."""
        a, b = state.VARIANTS[3]
        old_header = ",".join(puzzle_explore._OLD_CSV_FIELDS)
        # counted row in old format
        old_row = f"2026-07-16,3,easy,0,XOX,16,19,rare,win,4,0,{a},{b},2,5,1234,counted"
        self._write_raw_csv(old_header, old_row)
        puzzle_explore._ensure_header(self.tmp)
        hit = puzzle_explore.find_cached_hit("2026-07-16", 3, "easy", path=self.tmp)
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit.solutions, 5)
        self.assertEqual(hit.bot_depth_mid, 0)
        self.assertEqual(hit.human_seat, 0)
        self.assertEqual(hit.role_p1, a)

    def test_migrate_truncated_new_17col_format(self) -> None:
        """Truncated new format (solutions/elapsed_ms/status cut off) is recovered."""
        a, b = state.VARIANTS[4]
        new_header = ",".join(puzzle_explore._CSV_FIELDS)
        # 17-field row: bot_depth_mid/end/mid_end present but trailing 3 cols missing
        trunc_row = f"2026-07-16,4,hard,0,XOXOX,31,33,rare,win,4,4,6,21,0,{a},{b},2"
        self._write_raw_csv(new_header[:new_header.rfind(",solutions")], trunc_row)
        # Use the old 17-col header to simulate the on-disk state
        old_header = ",".join(puzzle_explore._OLD_CSV_FIELDS)
        self._write_raw_csv(old_header, trunc_row)
        puzzle_explore._ensure_header(self.tmp)
        # Row should be readable and NOT returned as a cached hit (solutions=-1)
        done = puzzle_explore.loaded_indices("2026-07-16", 4, "hard", path=self.tmp)
        self.assertIn(0, done)
        hit = puzzle_explore.find_cached_hit("2026-07-16", 4, "hard", path=self.tmp)
        self.assertIsNone(hit)

    def test_ensure_header_idempotent_on_current_schema(self) -> None:
        """Calling _ensure_header twice on a current-schema file does not alter it."""
        puzzle_explore._ensure_header(self.tmp)
        mtime1 = self.tmp.stat().st_mtime_ns
        puzzle_explore._ensure_header(self.tmp)
        mtime2 = self.tmp.stat().st_mtime_ns
        self.assertEqual(mtime1, mtime2)


class EvaluatePathTests(unittest.TestCase):
    def test_skips_full_count_without_witness(self) -> None:
        day = dt.date(2026, 7, 16)
        with mock.patch(
            "puzzle_explore.candidate_at", return_value=_quick_cand()
        ), mock.patch(
            "puzzle_explore.mc_witness_hits", return_value=0
        ) as mc, mock.patch("puzzle.count_solutions") as count:
            row = puzzle_explore.evaluate_path(day, 1, "easy", 0)
        mc.assert_called()
        count.assert_not_called()
        self.assertEqual(row.status, "skipped_no_witness")
        self.assertEqual(row.solutions, -1)

    def test_counts_when_witness_exists(self) -> None:
        day = dt.date(2026, 7, 16)
        with mock.patch(
            "puzzle_explore.candidate_at", return_value=_quick_cand()
        ), mock.patch(
            "puzzle_explore.mc_witness_hits", return_value=2
        ), mock.patch("puzzle.count_solutions", return_value=3) as count:
            row = puzzle_explore.evaluate_path(day, 1, "easy", 3)
        count.assert_called_once()
        self.assertEqual(row.status, "counted")
        self.assertEqual(row.solutions, 3)


class CpuScaleTests(unittest.TestCase):
    def test_cpu_percent_in_range(self) -> None:
        pct = puzzle_explore.cpu_percent(0.05)
        self.assertGreaterEqual(pct, 0.0)
        self.assertLessEqual(pct, 100.0)

    def test_autoscale_starts_at_three_tightens_limit_no_downscale(self) -> None:
        """Start at 3; on ≥80% hold and drop limit to 70%; grow only below limit, cap 8."""
        samples = [10.0, 85.0, 60.0, 65.0]
        size = puzzle_explore.POOL_START
        limit = puzzle_explore.CPU_TARGET_INITIAL
        for pct in samples:
            grow_after = pct < limit
            if pct >= limit and limit > puzzle_explore.CPU_TARGET_AFTER_HIT:
                limit = puzzle_explore.CPU_TARGET_AFTER_HIT
            if grow_after and size < puzzle_explore.POOL_MAX:
                size += 1
        self.assertEqual(size, 6)  # 3→4 on 10%, hold on 85%, 4→5→6 on 60/65
        self.assertEqual(limit, puzzle_explore.CPU_TARGET_AFTER_HIT)
        self.assertLessEqual(size, puzzle_explore.POOL_MAX)


class BatchWorkerTests(unittest.TestCase):
    def test_batch_respects_skip_set(self) -> None:
        day = dt.date(2026, 7, 16)
        with mock.patch(
            "puzzle_explore.evaluate_path",
            side_effect=lambda d, v, t, i: puzzle_explore.PathResult(
                day=d.isoformat(),
                variant=v,
                tier=t,
                path_index=i,
                starts_with="X",
                min_length=1,
                max_length=5,
                draw_mode="neither",
                goal="win",
                bot_depth=4,
                human_seat=0,
                role_p1=state.VARIANTS[1][0],
                role_p2=state.VARIANTS[1][1],
                mc_hits=0,
                solutions=-1,
                elapsed_ms=0,
                status="skipped_no_witness",
            ),
        ):
            rows = puzzle_explore.evaluate_batch(
                (
                    day.isoformat(),
                    1,
                    "easy",
                    10,
                    5,
                    [11, 12],  # skip these
                )
            )
        indices = [r.path_index for r in rows]
        self.assertEqual(indices, [10, 13, 14, 15, 16])


if __name__ == "__main__":
    unittest.main()
