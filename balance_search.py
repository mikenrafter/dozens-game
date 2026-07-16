#!/usr/bin/env python3
"""Search role pairs for low draws and even wins (equal bot depths).

Games are independent, so they run in a process pool (one OS process per
worker; each game sets its own `state` role globals inside its own process,
so concurrent games never race).
"""

from __future__ import annotations

import argparse
import csv
import itertools
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field

import state
from parallel_games import run_game

DEPTH_LOCK = 4
EQUAL_DEPTHS = list(range(2, 10))  # expand phase: both bots at d
MAX_MOVES = 128
DRAW_MAX = 0.14
BALANCE_MAX = 0.07  # |win_a - win_b| / decisive <= 7%, or vs total games
RARE_DRAWS = False  # set via --rare-draws; configurable per-run setting
WORKERS = os.cpu_count() or 4


@dataclass
class PairStats:
    role_a: str
    role_b: str
    games: int = 0
    draws: int = 0
    wins_a: int = 0
    wins_b: int = 0
    by_depth: dict[int, dict[str, int]] = field(default_factory=dict)

    def add(self, depth: int, winner_role: str | None) -> None:
        self.games += 1
        bucket = self.by_depth.setdefault(depth, {"games": 0, "draws": 0, "a": 0, "b": 0})
        bucket["games"] += 1
        if winner_role is None:
            self.draws += 1
            bucket["draws"] += 1
        elif winner_role == self.role_a:
            self.wins_a += 1
            bucket["a"] += 1
        elif winner_role == self.role_b:
            self.wins_b += 1
            bucket["b"] += 1
        else:
            raise RuntimeError(f"unexpected winner {winner_role}")

    @property
    def draw_rate(self) -> float:
        return self.draws / self.games if self.games else 1.0

    @property
    def decisive(self) -> int:
        return self.wins_a + self.wins_b

    @property
    def balance_gap(self) -> float:
        """|share_a - share_b| among decisive games; 1.0 if none decisive."""
        d = self.decisive
        if d == 0:
            return 1.0
        return abs(self.wins_a - self.wins_b) / d

    def meets_targets(self) -> bool:
        return self.draw_rate < DRAW_MAX and self.balance_gap <= BALANCE_MAX and self.decisive > 0

    def score(self) -> tuple[float, float, int]:
        """Lower draw rate, lower imbalance, more games — for sorting."""
        return (self.draw_rate, self.balance_gap, -self.games)


def canonical_pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def run_jobs_parallel(
    executor: ProcessPoolExecutor,
    jobs: list[tuple[tuple[str, str], int, str, str]],
) -> list[tuple[tuple[str, str], int, str | None]]:
    """jobs: (pair_key, depth, first, second) -> (pair_key, depth, winner_role)."""
    futures = {
        executor.submit(run_game, first, second, depth, depth, RARE_DRAWS): (
            pair_key,
            depth,
        )
        for pair_key, depth, first, second in jobs
    }
    results: list[tuple[tuple[str, str], int, str | None]] = []
    for fut in as_completed(futures):
        pair_key, depth = futures[fut]
        _, _, _, _, winner_role, _ = fut.result()
        results.append((pair_key, depth, winner_role))
    return results


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--rare-draws",
        action="store_true",
        help="ignore tied leading patterns on a would-be draw and keep playing",
    )
    p.add_argument(
        "--workers",
        type=int,
        default=WORKERS,
        help=f"parallel worker processes (default {WORKERS})",
    )
    return p.parse_args()


def main() -> None:
    global RARE_DRAWS, WORKERS
    args = parse_args()
    RARE_DRAWS = args.rare_draws
    WORKERS = args.workers

    roles = sorted(state.ROLE_GOALS)
    pairs = [canonical_pair(a, b) for a, b in itertools.combinations(roles, 2)]
    stats: dict[tuple[str, str], PairStats] = {
        p: PairStats(role_a=p[0], role_b=p[1]) for p in pairs
    }

    t0 = time.perf_counter()
    n = 0
    total_phase1 = len(pairs) * 2  # both seat orders

    print(
        f"phase1: {len(pairs)} unordered pairs × 2 orders @ depth {DEPTH_LOCK} "
        f"= {total_phase1} games ({WORKERS} workers)",
        flush=True,
    )

    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        # --- Phase 1: depth 4 vs 4, all role permutations, fully parallel ---
        jobs = [
            (pair, DEPTH_LOCK, first, second)
            for pair in pairs
            for first, second in ((pair[0], pair[1]), (pair[1], pair[0]))
        ]
        for pair_key, depth, winner_role in run_jobs_parallel(ex, jobs):
            stats[pair_key].add(depth, winner_role)
            n += 1
            if n % 40 == 0:
                print(f"... phase1 {n}/{total_phase1}", flush=True)

        phase1_draws = sum(s.draws for s in stats.values())
        print(
            f"phase1 done: {n} games, draws={phase1_draws} ({phase1_draws/n:.1%}) "
            f"in {time.perf_counter()-t0:.1f}s",
            flush=True,
        )

        # Rank pairs: prefer low draws then balance at depth 4
        ranked = sorted(stats.values(), key=lambda s: s.score())
        print("\nphase1 top 10 (draw_rate, balance_gap, wins_a:wins_b:draws):", flush=True)
        for s in ranked[:10]:
            print(
                f"  {s.role_a} vs {s.role_b}: "
                f"draw={s.draw_rate:.0%} gap={s.balance_gap:.0%} "
                f"{s.wins_a}:{s.wins_b}:{s.draws}",
                flush=True,
            )

        # Promising: any with 0 draws and perfect 1-1 at depth 4, else top by score
        promising = [s for s in ranked if s.draws == 0 and s.wins_a == s.wins_b == 1]
        if not promising:
            promising = ranked[:12]
        else:
            # Also keep a few near-misses
            for s in ranked:
                if s not in promising and s.draw_rate <= 0.5:
                    promising.append(s)
                if len(promising) >= 20:
                    break

        print(
            f"\nphase2: expand {len(promising)} pairs across equal depths {EQUAL_DEPTHS}",
            flush=True,
        )

        # --- Phase 2: equal-depth sweep on promising pairs, fully parallel ---
        jobs = [
            ((s.role_a, s.role_b), d, first, second)
            for s in promising
            for d in EQUAL_DEPTHS
            if d != DEPTH_LOCK
            for first, second in ((s.role_a, s.role_b), (s.role_b, s.role_a))
        ]
        by_pair = {(s.role_a, s.role_b): s for s in promising}
        for pair_key, depth, winner_role in run_jobs_parallel(ex, jobs):
            by_pair[pair_key].add(depth, winner_role)
            n += 1
        for s in promising:
            print(
                f"  {s.role_a} vs {s.role_b}: "
                f"n={s.games} draw={s.draw_rate:.1%} gap={s.balance_gap:.1%} "
                f"{s.wins_a}:{s.wins_b}:{s.draws} "
                f"{'OK' if s.meets_targets() else ''}",
                flush=True,
            )

        # --- Phase 3: if needed, deepen further on near-misses ---
        candidates = [s for s in promising if s.meets_targets()]
        if not candidates:
            extra = [s for s in ranked if s not in promising][:15]
            print(f"\nphase3: no hits yet; expanding {len(extra)} more pairs", flush=True)
            jobs = []
            for s in extra:
                for d in EQUAL_DEPTHS:
                    have = s.by_depth.get(d, {}).get("games", 0)
                    need = 2 - have
                    if need <= 0:
                        continue
                    for first, second in ((s.role_a, s.role_b), (s.role_b, s.role_a)):
                        jobs.append(((s.role_a, s.role_b), d, first, second))
            by_pair = {(s.role_a, s.role_b): s for s in extra}
            for pair_key, depth, winner_role in run_jobs_parallel(ex, jobs):
                by_pair[pair_key].add(depth, winner_role)
                n += 1
            for s in extra:
                print(
                    f"  {s.role_a} vs {s.role_b}: "
                    f"n={s.games} draw={s.draw_rate:.1%} gap={s.balance_gap:.1%} "
                    f"{s.wins_a}:{s.wins_b}:{s.draws} "
                    f"{'OK' if s.meets_targets() else ''}",
                    flush=True,
                )
                promising.append(s)
            candidates = [s for s in promising if s.meets_targets()]

    elapsed = time.perf_counter() - t0
    suffix = "_rare" if RARE_DRAWS else ""
    out_csv = f"balance_search{suffix}.csv"
    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "role_a",
                "role_b",
                "games",
                "wins_a",
                "wins_b",
                "draws",
                "draw_rate",
                "balance_gap",
                "meets_targets",
            ]
        )
        for s in sorted(promising, key=lambda x: x.score()):
            w.writerow(
                [
                    s.role_a,
                    s.role_b,
                    s.games,
                    s.wins_a,
                    s.wins_b,
                    s.draws,
                    f"{s.draw_rate:.4f}",
                    f"{s.balance_gap:.4f}",
                    s.meets_targets(),
                ]
            )

    summary_path = f"balance_search{suffix}_summary.txt"
    lines = [
        f"games_played: {n}",
        f"elapsed_s: {elapsed:.2f}",
        f"workers: {WORKERS}",
        f"rare_draws: {RARE_DRAWS}",
        f"draw_threshold: {DRAW_MAX}",
        f"balance_gap_threshold: {BALANCE_MAX}",
        f"max_moves_draw: {MAX_MOVES}",
        f"phase1_depth: {DEPTH_LOCK}",
        f"candidates_meeting_targets: {len(candidates)}",
        "",
    ]
    if candidates:
        lines.append("MEETING TARGETS:")
        for s in sorted(candidates, key=lambda x: x.score()):
            lines.append(
                f"  {s.role_a} vs {s.role_b}: "
                f"n={s.games} draw={s.draw_rate:.1%} gap={s.balance_gap:.1%} "
                f"wins {s.wins_a}:{s.wins_b} draws={s.draws}"
            )
    else:
        lines.append("NO PAIR MET TARGETS. Best efforts:")
        for s in sorted(promising, key=lambda x: x.score())[:10]:
            lines.append(
                f"  {s.role_a} vs {s.role_b}: "
                f"n={s.games} draw={s.draw_rate:.1%} gap={s.balance_gap:.1%} "
                f"wins {s.wins_a}:{s.wins_b} draws={s.draws}"
            )

    # Global draw count across phase1 alone
    lines.append("")
    lines.append(
        f"phase1_global_draws: {phase1_draws}/{total_phase1} ({phase1_draws/total_phase1:.1%})"
    )

    open(summary_path, "w").write("\n".join(lines) + "\n")
    print("\n" + "\n".join(lines), flush=True)
    print(f"\nwrote {out_csv} and {summary_path}", flush=True)


if __name__ == "__main__":
    main()
