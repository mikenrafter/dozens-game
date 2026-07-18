#!/usr/bin/env python3
"""Full-day puzzle exploration across valid (non-overlapping) matchups.

Per variant, per tier: 8 minutes (catalog + parallel paths). Quotas are per-variant
(not global). Search order within each variant: easy → medium → hard.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from collections import Counter
from pathlib import Path

import puzzle
import puzzle_explore
import state

DAY = dt.date(2026, 7, 16)
TIER_SECONDS = 8 * 60
VARIANT_QUOTAS: dict[puzzle.Tier, int] = {"hard": 20, "medium": 40, "easy": 80}
CATALOG = Path(__file__).resolve().parent / "puzzle.state.catalog.csv"
CSV = Path(__file__).resolve().parent / "probe_day_explore.csv"
HITS = Path(__file__).resolve().parent / "probe_day_hits.jsonl"
LOG = Path(__file__).resolve().parent / "probe_day.log"


def _hit_matches_variant(h: dict, variant: int, role_p1: str, role_p2: str) -> bool:
    """Match prior hits by roles (stable) or legacy variant index."""
    ha, hb = h.get("role_p1"), h.get("role_p2")
    if ha is not None and hb is not None:
        return (ha, hb) == (role_p1, role_p2) or (ha, hb) == (role_p2, role_p1)
    return h.get("variant") == variant


def load_variant_quotas(variant: int) -> dict[puzzle.Tier, int]:
    """Subtract hits already recorded for this variant from per-variant quotas."""
    remaining: dict[puzzle.Tier, int] = dict(VARIANT_QUOTAS)
    if not HITS.exists():
        return remaining
    role_p1, role_p2 = state.variant_roles(variant)
    for line in HITS.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        h = json.loads(line)
        if not _hit_matches_variant(h, variant, role_p1, role_p2):
            continue
        t = h.get("tier")
        if t in remaining and remaining[t] > 0:
            remaining[t] -= 1
    return remaining


def main(reset_quotas: bool = False) -> None:
    t0 = time.time()
    all_hits: list[puzzle.PuzzleSpec] = []

    def progress(msg: str) -> None:
        line = f"[{time.time() - t0:7.1f}s] {msg}"
        print(line, flush=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    variants = {
        n: pair
        for n, pair in state.EXPLORATION_VARIANTS.items()
        if state.is_valid_pair(*pair)
    }
    if len(variants) != len(state.EXPLORATION_VARIANTS):
        raise SystemExit(
            f"EXPLORATION_VARIANTS has overlapping pairs: "
            f"{len(state.EXPLORATION_VARIANTS) - len(variants)} invalid"
        )

    progress(
        f"day explore start day={DAY} variants={len(variants)} "
        f"tier_budget={TIER_SECONDS}s per_variant_quotas={VARIANT_QUOTAS} "
        f"pool_max={puzzle_explore.POOL_MAX} "
        f"rules hard=len>30 any-sol medium=20± goal easy=16-19≥4sols "
        f"solution_cap={puzzle.SOLUTIONS_MANY}"
    )
    puzzle_explore.reset_pool_scale()
    progress(f"catalog={CATALOG} csv={CSV} hits={HITS}")

    for variant in sorted(variants):
        role_p1, role_p2 = variants[variant]
        if not state.is_valid_pair(role_p1, role_p2):
            progress(f"variant{variant}: overlapping roles — skip")
            continue
        variant_quotas = (
            dict(VARIANT_QUOTAS)
            if reset_quotas
            else load_variant_quotas(variant)
        )
        if all(variant_quotas[t] <= 0 for t in variant_quotas):
            progress(f"variant{variant}: quotas already filled — skip")
            continue
        progress(
            f"=== variant{variant} {role_p1} vs {role_p2} "
            f"quotas={dict(variant_quotas)} ==="
        )
        batch = puzzle_explore.explore_variant_session(
            DAY,
            variant,
            tier_seconds=TIER_SECONDS,
            catalog_path=CATALOG,
            csv_path=CSV,
            tier_remaining=variant_quotas,
            progress=progress,
            aggressive_pool=True,
        )
        all_hits.extend(batch)
        for hit in batch:
            with HITS.open("a", encoding="utf-8") as f:
                f.write(json.dumps(hit.to_dict()) + "\n")

    elapsed = time.time() - t0
    by_tier = Counter(h.tier for h in all_hits)
    by_variant = Counter(h.variant for h in all_hits)
    over30 = [h for h in all_hits if h.min_length > 30]

    progress("---")
    progress(f"elapsed_s={elapsed:.1f} session_hits={len(all_hits)}")
    progress(f"by_tier={dict(by_tier)}")
    progress(f"variants_touched={len(by_variant)} {dict(sorted(by_variant.items()))}")
    progress(f"over30_hits={len(over30)}")
    for h in over30[:15]:
        progress(
            f"  OVER30 v{h.variant} {h.tier} len={h.min_length}-{h.max_length} "
            f"sols={puzzle.format_solutions(h.solutions)} goal={h.goal} start={''.join(h.starts_with)}"
        )
    for h in all_hits[:30]:
        progress(f"  {h.tier} v{h.variant} sols={puzzle.format_solutions(h.solutions)} {h.to_dict()}")


if __name__ == "__main__":
    import sys
    main(reset_quotas="--reset-quotas" in sys.argv)
