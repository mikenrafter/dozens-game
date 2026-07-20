#!/usr/bin/env python3
"""Search role pairs for low draws and even wins (equal bot depths).

By default each candidate is tested under all three draw-resolution modes
(neither / rare-draws / mover-advantage). Use --draw-mode to restrict.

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

import paths
import state
from parallel_games import run_game

DEPTH_LOCK = 4
EQUAL_DEPTHS = list(range(2, 10))  # expand phase: both bots at d
MAX_MOVES = 128
DRAW_MAX = 0.14
BALANCE_MAX = 0.07  # |win_a - win_b| / decisive <= 7%, or vs total games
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


def unique_search_pairs() -> list[tuple[str, str]]:
    """Canonical role pairs with distinct contested-filtered win conditions."""
    return state.unique_effective_pairs()


def run_jobs_parallel(
    executor: ProcessPoolExecutor,
    jobs: list[tuple[tuple[str, str], int, str, str]],
    *,
    rare_draws: bool = False,
    mover_advantage: bool = False,
) -> list[tuple[tuple[str, str], int, str | None]]:
    """jobs: (pair_key, depth, first, second) -> (pair_key, depth, winner_role)."""
    futures = {
        executor.submit(
            run_game,
            first,
            second,
            depth,
            depth,
            rare_draws,
            MAX_MOVES,
            mover_advantage,
        ): (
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
        "--draw-mode",
        choices=[*state.DRAW_MODES, "all"],
        default="all",
        help=(
            "draw-resolution mode to test (default: all = neither, rare, and mover)"
        ),
    )
    p.add_argument(
        "--rare-draws",
        action="store_true",
        help="alias for --draw-mode rare (overrides --draw-mode)",
    )
    p.add_argument(
        "--mover-advantage",
        action="store_true",
        help="alias for --draw-mode mover (overrides --draw-mode)",
    )
    p.add_argument(
        "--workers",
        type=int,
        default=WORKERS,
        help=f"parallel worker processes (default {WORKERS})",
    )
    return p.parse_args()


def _resolve_draw_modes(args: argparse.Namespace) -> list[str]:
    if args.rare_draws and args.mover_advantage:
        raise SystemExit("error: --rare-draws and --mover-advantage are mutually exclusive")
    if args.rare_draws:
        return ["rare"]
    if args.mover_advantage:
        return ["mover"]
    if args.draw_mode == "all":
        return list(state.DRAW_MODES)
    return [args.draw_mode]


def main() -> None:
    global WORKERS
    args = parse_args()
    WORKERS = args.workers
    draw_modes = _resolve_draw_modes(args)

    roles = sorted(state.ROLE_GOALS)
    pairs = unique_search_pairs()

    t0 = time.perf_counter()
    all_csv_rows: list[list] = []
    summary_blocks: list[str] = []
    total_games = 0

    print(
        f"balance_search: {len(pairs)} unique effective pairs "
        f"(of {len(list(itertools.combinations(roles, 2)))} raw) "
        f"× draw modes {draw_modes} ({WORKERS} workers)",
        flush=True,
    )

    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        for draw_mode in draw_modes:
            rare, mover = state.draw_mode_flags(draw_mode)
            print(f"\n######## draw_mode={draw_mode} ########", flush=True)
            stats: dict[tuple[str, str], PairStats] = {
                p: PairStats(role_a=p[0], role_b=p[1]) for p in pairs
            }
            n = 0
            total_phase1 = len(pairs) * 2

            print(
                f"phase1: {len(pairs)} pairs × 2 orders @ depth {DEPTH_LOCK} "
                f"= {total_phase1} games",
                flush=True,
            )
            jobs = [
                (pair, DEPTH_LOCK, first, second)
                for pair in pairs
                for first, second in ((pair[0], pair[1]), (pair[1], pair[0]))
            ]
            for pair_key, depth, winner_role in run_jobs_parallel(
                ex, jobs, rare_draws=rare, mover_advantage=mover
            ):
                stats[pair_key].add(depth, winner_role)
                n += 1
                if n % 40 == 0:
                    print(f"... phase1 {n}/{total_phase1}", flush=True)

            phase1_draws = sum(s.draws for s in stats.values())
            print(
                f"phase1 done: {n} games, draws={phase1_draws} "
                f"({phase1_draws / n:.1%}) in {time.perf_counter() - t0:.1f}s",
                flush=True,
            )

            ranked = sorted(stats.values(), key=lambda s: s.score())
            print(
                "\nphase1 top 10 (draw_rate, balance_gap, wins_a:wins_b:draws):",
                flush=True,
            )
            for s in ranked[:10]:
                print(
                    f"  {s.role_a} vs {s.role_b}: "
                    f"{state.format_role_goals(s.role_a, s.role_b)} vs "
                    f"{state.format_role_goals(s.role_b, s.role_a)} | "
                    f"draw={s.draw_rate:.0%} gap={s.balance_gap:.0%} "
                    f"{s.wins_a}:{s.wins_b}:{s.draws}",
                    flush=True,
                )

            promising = [
                s for s in ranked if s.draws == 0 and s.wins_a == s.wins_b == 1
            ]
            if not promising:
                promising = ranked[:12]
            else:
                for s in ranked:
                    if s not in promising and s.draw_rate <= 0.5:
                        promising.append(s)
                    if len(promising) >= 20:
                        break

            print(
                f"\nphase2: expand {len(promising)} pairs across equal depths "
                f"{EQUAL_DEPTHS}",
                flush=True,
            )
            jobs = [
                ((s.role_a, s.role_b), d, first, second)
                for s in promising
                for d in EQUAL_DEPTHS
                if d != DEPTH_LOCK
                for first, second in ((s.role_a, s.role_b), (s.role_b, s.role_a))
            ]
            by_pair = {(s.role_a, s.role_b): s for s in promising}
            for pair_key, depth, winner_role in run_jobs_parallel(
                ex, jobs, rare_draws=rare, mover_advantage=mover
            ):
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

            candidates = [s for s in promising if s.meets_targets()]
            if not candidates:
                extra = [s for s in ranked if s not in promising][:15]
                print(
                    f"\nphase3: no hits yet; expanding {len(extra)} more pairs",
                    flush=True,
                )
                jobs = []
                for s in extra:
                    for d in EQUAL_DEPTHS:
                        have = s.by_depth.get(d, {}).get("games", 0)
                        if 2 - have <= 0:
                            continue
                        for first, second in (
                            (s.role_a, s.role_b),
                            (s.role_b, s.role_a),
                        ):
                            jobs.append(((s.role_a, s.role_b), d, first, second))
                by_pair = {(s.role_a, s.role_b): s for s in extra}
                for pair_key, depth, winner_role in run_jobs_parallel(
                    ex, jobs, rare_draws=rare, mover_advantage=mover
                ):
                    by_pair[pair_key].add(depth, winner_role)
                    n += 1
                for s in extra:
                    print(
                        f"  {s.role_a} vs {s.role_b}: "
                        f"n={s.games} draw={s.draw_rate:.1%} "
                        f"gap={s.balance_gap:.1%} "
                        f"{s.wins_a}:{s.wins_b}:{s.draws} "
                        f"{'OK' if s.meets_targets() else ''}",
                        flush=True,
                    )
                    promising.append(s)
                candidates = [s for s in promising if s.meets_targets()]

            total_games += n
            for s in sorted(promising, key=lambda x: x.score()):
                all_csv_rows.append(
                    [
                        draw_mode,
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

            block = [
                f"=== draw_mode={draw_mode} ===",
                f"games: {n}",
                f"phase1_draws: {phase1_draws}/{total_phase1} "
                f"({phase1_draws / total_phase1:.1%})",
                f"candidates_meeting_targets: {len(candidates)}",
                "",
            ]
            if candidates:
                block.append("MEETING TARGETS:")
                for s in sorted(candidates, key=lambda x: x.score()):
                    block.append(
                        f"  {s.role_a} vs {s.role_b}: "
                        f"n={s.games} draw={s.draw_rate:.1%} "
                        f"gap={s.balance_gap:.1%} "
                        f"wins {s.wins_a}:{s.wins_b} draws={s.draws}"
                    )
            else:
                block.append("NO PAIR MET TARGETS. Best efforts:")
                for s in sorted(promising, key=lambda x: x.score())[:10]:
                    block.append(
                        f"  {s.role_a} vs {s.role_b}: "
                        f"n={s.games} draw={s.draw_rate:.1%} "
                        f"gap={s.balance_gap:.1%} "
                        f"wins {s.wins_a}:{s.wins_b} draws={s.draws}"
                    )
            summary_blocks.append("\n".join(block))

    elapsed = time.perf_counter() - t0
    suffix = ""
    if draw_modes == ["rare"]:
        suffix = "_rare"
    elif draw_modes == ["mover"]:
        suffix = "_mover"
    elif draw_modes == list(state.DRAW_MODES):
        suffix = "_all"
    paths.ensure_runtime_dirs()
    out_csv = paths.balance_search_csv(suffix)
    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "draw_mode",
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
        for row in all_csv_rows:
            w.writerow(row)

    summary_path = paths.balance_search_summary(suffix)
    lines = [
        f"games_played: {total_games}",
        f"elapsed_s: {elapsed:.2f}",
        f"workers: {WORKERS}",
        f"draw_modes: {', '.join(draw_modes)}",
        f"draw_threshold: {DRAW_MAX}",
        f"balance_gap_threshold: {BALANCE_MAX}",
        f"max_moves_draw: {MAX_MOVES}",
        f"phase1_depth: {DEPTH_LOCK}",
        "",
        *summary_blocks,
    ]
    summary_path.write_text("\n".join(lines) + "\n")
    print("\n" + "\n".join(lines), flush=True)
    print(f"\nwrote {out_csv} and {summary_path}", flush=True)


if __name__ == "__main__":
    main()
