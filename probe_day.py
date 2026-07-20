#!/usr/bin/env python3
"""Full-day puzzle exploration across valid (non-overlapping) matchups.

Per variant, per tier: ``--mins-per-variant`` minutes (catalog + parallel paths).
Quotas are per-variant (not global). Search order within each variant:
easy → medium → hard.

Live-game outputs (under ``output/``):
  puzzles.csv              mined puzzle catalog used by the game
  puzzle_path_catalog.csv  shared board/path repertoire

Search session scratch (under ``search/``):
  puzzle_search_hits.jsonl session hits (quota accounting)
  puzzle_search.log        progress log
  puzzle.exploration.cache.csv  (standalone explore default; probe uses puzzles.csv)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from collections import Counter

import paths
import puzzle
import puzzle_explore
import state

DAY = dt.date(2026, 7, 16)
DEFAULT_MINS_PER_VARIANT = 8.0
DEFAULT_QUOTAS: dict[puzzle.Tier, int] = {"hard": 20, "medium": 40, "easy": 80}


def _hit_matches_variant(h: dict, variant: int, role_p1: str, role_p2: str) -> bool:
    """Match prior hits by roles (stable) or legacy variant index."""
    ha, hb = h.get("role_p1"), h.get("role_p2")
    if ha is not None and hb is not None:
        return (ha, hb) == (role_p1, role_p2) or (ha, hb) == (role_p2, role_p1)
    return h.get("variant") == variant


def load_variant_quotas(
    variant: int,
    *,
    base: dict[puzzle.Tier, int],
    hits_path=None,
) -> dict[puzzle.Tier, int]:
    """Subtract hits already recorded for this variant from per-variant quotas."""
    remaining: dict[puzzle.Tier, int] = dict(base)
    hits = hits_path if hits_path is not None else paths.puzzle_search_hits()
    if not hits.exists():
        return remaining
    role_p1, role_p2 = state.variant_roles(variant)
    for line in hits.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        h = json.loads(line)
        if not _hit_matches_variant(h, variant, role_p1, role_p2):
            continue
        t = h.get("tier")
        if t in remaining and remaining[t] > 0:
            remaining[t] -= 1
    return remaining


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="search-puzzles",
        description=(
            "Search for new daily-mode puzzles across exploration variants "
            "and append them to output/puzzles.csv."
        ),
    )
    p.add_argument(
        "--mins-per-variant",
        type=float,
        default=DEFAULT_MINS_PER_VARIANT,
        metavar="MINS",
        help=(
            "minutes of search budget per difficulty tier within each variant "
            f"(default: {DEFAULT_MINS_PER_VARIANT:g})"
        ),
    )
    p.add_argument(
        "--hard-quota",
        type=int,
        default=DEFAULT_QUOTAS["hard"],
        metavar="N",
        help=f"target hard puzzles per variant (default: {DEFAULT_QUOTAS['hard']})",
    )
    p.add_argument(
        "--medium-quota",
        type=int,
        default=DEFAULT_QUOTAS["medium"],
        metavar="N",
        help=f"target medium puzzles per variant (default: {DEFAULT_QUOTAS['medium']})",
    )
    p.add_argument(
        "--easy-quota",
        type=int,
        default=DEFAULT_QUOTAS["easy"],
        metavar="N",
        help=f"target easy puzzles per variant (default: {DEFAULT_QUOTAS['easy']})",
    )
    p.add_argument(
        "--reset-quotas",
        action="store_true",
        help="ignore prior hits when computing remaining quotas",
    )
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.mins_per_variant <= 0:
        raise SystemExit("error: --mins-per-variant must be positive")
    for name, val in (
        ("--hard-quota", args.hard_quota),
        ("--medium-quota", args.medium_quota),
        ("--easy-quota", args.easy_quota),
    ):
        if val < 0:
            raise SystemExit(f"error: {name} must be >= 0")

    paths.ensure_runtime_dirs()
    catalog = paths.puzzle_path_catalog()
    csv_path = paths.puzzles_csv()
    hits_path = paths.puzzle_search_hits()
    log_path = paths.puzzle_search_log()
    tier_seconds = int(args.mins_per_variant * 60)
    variant_quotas_base: dict[puzzle.Tier, int] = {
        "hard": args.hard_quota,
        "medium": args.medium_quota,
        "easy": args.easy_quota,
    }

    t0 = time.time()
    all_hits: list[puzzle.PuzzleSpec] = []

    def progress(msg: str) -> None:
        line = f"[{time.time() - t0:7.1f}s] {msg}"
        print(line, flush=True)
        with log_path.open("a", encoding="utf-8") as f:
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
        f"tier_budget={tier_seconds}s per_variant_quotas={variant_quotas_base} "
        f"pool_max={puzzle_explore.POOL_MAX} "
        f"rules hard=len>30 any-sol medium=20± goal easy=16-19≥4sols "
        f"solution_cap={puzzle.SOLUTIONS_MANY}"
    )
    puzzle_explore.reset_pool_scale()
    progress(f"catalog={catalog} csv={csv_path} hits={hits_path}")

    for variant in sorted(variants):
        role_p1, role_p2 = variants[variant]
        if not state.is_valid_pair(role_p1, role_p2):
            progress(f"variant{variant}: overlapping roles — skip")
            continue
        variant_quotas = (
            dict(variant_quotas_base)
            if args.reset_quotas
            else load_variant_quotas(
                variant, base=variant_quotas_base, hits_path=hits_path
            )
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
            tier_seconds=tier_seconds,
            catalog_path=catalog,
            csv_path=csv_path,
            tier_remaining=variant_quotas,
            progress=progress,
            aggressive_pool=True,
        )
        all_hits.extend(batch)
        for hit in batch:
            with hits_path.open("a", encoding="utf-8") as f:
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
    main()
