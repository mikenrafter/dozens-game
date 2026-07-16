#!/usr/bin/env python3
"""Cascaded balance search with skill-gap–scaled thresholds.

Ideal: stronger bot (higher depth) wins at 50% + 7%×skill_gap among decisive games.
Thresholds expand by +0.07 per skill-gap unit (draw and skew slack).

Stages (unordered role pairs; both seat orders always played):
  top 10 @ depths 3..5, max_gap 1
  top  8 @ depths 2..6, max_gap 2
  top  6 @ depths 2..7, max_gap 2
  top  5 @ depths 2..8, max_gap 2
  top  5 @ depths 2..9, max_gap 2
"""

from __future__ import annotations

import csv
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field

from parallel_games import run_game

MAX_MOVES = 128
WORKERS = os.cpu_count() or 4
BASE_DRAW = 0.14  # draw rate ceiling at equal depth
BASE_SKEW = 0.07  # allowed |actual - expected| at gap 0
PER_GAP = 0.07  # +7pp to thresholds and to ideal strong win rate per depth delta

# Top 10 unordered pairs from balance_search.csv (depth-4 equal; corrected
# engine — simultaneous wins now score as draws instead of mover-priority wins).
SEED_PAIRS: list[tuple[str, str]] = [
    ("3(4O)-4(3O)", "3(4X)-4(3X)"),
    ("3(4O)-4(3O)", "3(O4)-4(X3)"),
    ("3(4O)-4(O3)", "3(O4)-4(3X)"),
    ("3(4O)-4(3O)", "3(O4)-4(3X)"),
    ("3(4O)-4(3O)", "3(X4)-4(X3)"),
    ("3(4O)-4(O3)", "3(X4)-4(3X)"),
    ("3(4X)-4(3X)", "3(O4)-4(O3)"),
    ("3(4X)-4(3X)", "3(X4)-4(3O)"),
    ("3(4X)-4(X3)", "3(O4)-4(3O)"),
    ("3(4O)-4(3O)", "3(X4)-4(3X)"),
]

STAGES: list[tuple[int, int, int, int]] = [
    # keep_n, depth_lo, depth_hi, max_gap
    (10, 3, 5, 1),
    (8, 2, 6, 2),
    (6, 2, 7, 2),
    (5, 2, 8, 2),
    (5, 2, 9, 2),
]


def draw_max(gap: int) -> float:
    return BASE_DRAW + PER_GAP * gap


def skew_max(gap: int) -> float:
    return BASE_SKEW + PER_GAP * gap


def expected_strong_share(gap: int) -> float:
    """Stronger seat's ideal decisive win rate: 0.50 + 0.07×gap."""
    return 0.50 + PER_GAP * gap


def depth_modes(lo: int, hi: int, max_gap: int) -> list[tuple[int, int]]:
    modes: list[tuple[int, int]] = []
    for d in range(lo, hi + 1):
        modes.append((d, d))
    for g in range(1, max_gap + 1):
        for d in range(lo, hi + 1 - g):
            modes.append((d, d + g))
            modes.append((d + g, d))
    return modes


@dataclass
class GapBucket:
    gap: int
    games: int = 0
    draws: int = 0
    wins_strong: int = 0
    wins_weak: int = 0
    # equal-gap only: track by role for seat-agnostic balance
    wins_a: int = 0
    wins_b: int = 0

    def add_equal(self, winner_role: str | None, role_a: str, role_b: str) -> None:
        self.games += 1
        if winner_role is None:
            self.draws += 1
        elif winner_role == role_a:
            self.wins_a += 1
        elif winner_role == role_b:
            self.wins_b += 1
        else:
            raise RuntimeError(f"unexpected winner {winner_role}")

    def add_unequal(self, winner_role: str | None, strong_role: str, weak_role: str) -> None:
        self.games += 1
        if winner_role is None:
            self.draws += 1
        elif winner_role == strong_role:
            self.wins_strong += 1
        elif winner_role == weak_role:
            self.wins_weak += 1
        else:
            raise RuntimeError(f"unexpected winner {winner_role}")

    @property
    def decisive(self) -> int:
        if self.gap == 0:
            return self.wins_a + self.wins_b
        return self.wins_strong + self.wins_weak

    @property
    def draw_rate(self) -> float:
        return self.draws / self.games if self.games else 1.0

    @property
    def strong_share(self) -> float:
        d = self.decisive
        if d == 0:
            return 0.5
        if self.gap == 0:
            return max(self.wins_a, self.wins_b) / d
        return self.wins_strong / d

    @property
    def skew_error(self) -> float:
        """Distance from ideal on decisive games; 1.0 if none decisive.

        gap 0: |wins_a - wins_b| / decisive  (flat 50-50)
        gap>0: |strong_share - (0.50 + 0.07×gap)|
        """
        d = self.decisive
        if d == 0:
            return 1.0
        if self.gap == 0:
            return abs(self.wins_a - self.wins_b) / d
        return abs(self.wins_strong / d - expected_strong_share(self.gap))

    def meets(self) -> bool:
        if self.games == 0 or self.decisive == 0:
            return False
        return self.draw_rate < draw_max(self.gap) and self.skew_error <= skew_max(self.gap)


@dataclass
class PairStats:
    role_a: str
    role_b: str
    by_gap: dict[int, GapBucket] = field(default_factory=dict)
    by_seating: dict[tuple[str, str], dict[str, int]] = field(default_factory=dict)
    games: int = 0

    def bucket(self, gap: int) -> GapBucket:
        if gap not in self.by_gap:
            self.by_gap[gap] = GapBucket(gap=gap)
        return self.by_gap[gap]

    def add(
        self,
        first: str,
        second: str,
        d1: int,
        d2: int,
        winner_role: str | None,
    ) -> None:
        self.games += 1
        gap = abs(d1 - d2)
        b = self.bucket(gap)
        seat = self.by_seating.setdefault(
            (first, second), {"games": 0, "draws": 0, "wins_first": 0, "wins_second": 0}
        )
        seat["games"] += 1
        if winner_role is None:
            seat["draws"] += 1
        elif winner_role == first:
            seat["wins_first"] += 1
        elif winner_role == second:
            seat["wins_second"] += 1

        if gap == 0:
            b.add_equal(winner_role, self.role_a, self.role_b)
        else:
            if d1 > d2:
                strong_role, weak_role = first, second
            else:
                strong_role, weak_role = second, first
            b.add_unequal(winner_role, strong_role, weak_role)

    @property
    def draw_rate(self) -> float:
        draws = sum(b.draws for b in self.by_gap.values())
        return draws / self.games if self.games else 1.0

    @property
    def mean_skew_error(self) -> float:
        """Game-weighted mean skew error across gap buckets."""
        total = 0.0
        weight = 0
        for b in self.by_gap.values():
            if b.games == 0:
                continue
            total += b.skew_error * b.games
            weight += b.games
        return total / weight if weight else 1.0

    @property
    def mean_draw_rate(self) -> float:
        return self.draw_rate

    def all_gaps_meet(self) -> bool:
        buckets = [b for b in self.by_gap.values() if b.games > 0]
        return bool(buckets) and all(b.meets() for b in buckets)

    def score(self) -> tuple[float, float, int]:
        """Lower skew error, lower draws, more games."""
        return (self.mean_skew_error, self.mean_draw_rate, -self.games)

    def gap1_flatness(self) -> float:
        """Primary interest: skew error at skill gap 1 (ideal strong=57%)."""
        b = self.by_gap.get(1)
        if b is None or b.games == 0:
            return 1.0
        return b.skew_error


def run_stage(
    executor: ProcessPoolExecutor,
    pairs: list[tuple[str, str]],
    lo: int,
    hi: int,
    max_gap: int,
    stage_idx: int,
    rows: list[dict],
) -> dict[tuple[str, str], PairStats]:
    modes = depth_modes(lo, hi, max_gap)
    stats: dict[tuple[str, str], PairStats] = {
        p: PairStats(role_a=p[0], role_b=p[1]) for p in pairs
    }
    total = len(pairs) * 2 * len(modes)
    print(
        f"\n=== stage {stage_idx}: {len(pairs)} pairs × 2 orders × "
        f"{len(modes)} depth modes (d={lo}..{hi}, max_gap={max_gap}) "
        f"= {total} games ({WORKERS} workers) ===",
        flush=True,
    )
    n = 0
    t0 = time.perf_counter()

    futures = {}
    for role_a, role_b in pairs:
        for first, second in ((role_a, role_b), (role_b, role_a)):
            for d1, d2 in modes:
                fut = executor.submit(run_game, first, second, d1, d2, False, MAX_MOVES)
                futures[fut] = (role_a, role_b, first, second, d1, d2)

    for fut in as_completed(futures):
        role_a, role_b, first, second, d1, d2 = futures[fut]
        _, _, _, _, wrole, seq = fut.result()
        length = len(seq)
        s = stats[(role_a, role_b)]
        s.add(first, second, d1, d2, wrole)
        rows.append(
            {
                "stage": stage_idx,
                "depth_lo": lo,
                "depth_hi": hi,
                "max_gap": max_gap,
                "role_a": role_a,
                "role_b": role_b,
                "first_role": first,
                "second_role": second,
                "depth1": d1,
                "depth2": d2,
                "skill_gap": abs(d1 - d2),
                "sequence": seq,
                "winner_role": wrole or "",
                "length": length,
                "draw": wrole is None,
            }
        )
        n += 1
        if n % 20 == 0 or n == total:
            print(
                f"  [{n}/{total}] {first} vs {second} d={d1}/{d2} "
                f"→ {'draw' if wrole is None else wrole} "
                f"({time.perf_counter()-t0:.0f}s)",
                flush=True,
            )
    print(
        f"stage {stage_idx} done: {n} games in {time.perf_counter()-t0:.1f}s",
        flush=True,
    )
    return stats


def fmt_pair(s: PairStats) -> str:
    return f"{s.role_a} vs {s.role_b}"


def summarize_pair(s: PairStats) -> str:
    parts = [
        f"{fmt_pair(s)}: skew={s.mean_skew_error:.3f} draw={s.mean_draw_rate:.1%} "
        f"gap1_err={s.gap1_flatness():.3f} {'OK' if s.all_gaps_meet() else ''}"
    ]
    for gap in sorted(s.by_gap):
        b = s.by_gap[gap]
        exp = expected_strong_share(gap)
        if gap == 0:
            detail = f"a:b={b.wins_a}:{b.wins_b}"
        else:
            detail = f"strong:weak={b.wins_strong}:{b.wins_weak} (exp {exp:.0%})"
        parts.append(
            f"    gap{gap}: n={b.games} draw={b.draw_rate:.1%} "
            f"skew_err={b.skew_error:.3f} thr={skew_max(gap):.2f} "
            f"{detail} {'✓' if b.meets() else '✗'}"
        )
    for (first, second), seat in sorted(s.by_seating.items()):
        parts.append(
            f"    seat {first}→{second}: "
            f"n={seat['games']} W {seat['wins_first']}:{seat['wins_second']} "
            f"D={seat['draws']}"
        )
    return "\n".join(parts)


def main() -> None:
    t_all = time.perf_counter()
    rows: list[dict] = []
    summary_lines: list[str] = [
        "balance_cascade",
        f"ideal_strong_share: 0.50 + {PER_GAP}*gap",
        f"draw_max: {BASE_DRAW} + {PER_GAP}*gap",
        f"skew_max: {BASE_SKEW} + {PER_GAP}*gap",
        f"max_moves_draw: {MAX_MOVES}",
        "",
    ]

    current = list(SEED_PAIRS)
    stage_rankings: list[list[PairStats]] = []

    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        for stage_idx, (keep_n, lo, hi, max_gap) in enumerate(STAGES, start=1):
            pairs = current[:keep_n]

            stats = run_stage(ex, pairs, lo, hi, max_gap, stage_idx, rows)
            ranked = sorted(stats.values(), key=lambda s: (s.gap1_flatness(), s.score()))
            stage_rankings.append(ranked)

            summary_lines.append(
                f"STAGE {stage_idx}: keep={keep_n} depths={lo}..{hi} max_gap={max_gap}"
            )
            summary_lines.append(
                f"  modes: {depth_modes(lo, hi, max_gap)}"
            )
            for i, s in enumerate(ranked, 1):
                summary_lines.append(f"  #{i} " + summarize_pair(s).replace("\n", "\n     "))
            meeting = [s for s in ranked if s.all_gaps_meet()]
            summary_lines.append(f"  meeting_all_gap_thresholds: {len(meeting)}")
            summary_lines.append("")

            # Advance: best keep_n by gap-1 flatness then overall score
            if stage_idx < len(STAGES):
                next_keep = STAGES[stage_idx][0]
                current = [(s.role_a, s.role_b) for s in ranked[:next_keep]]
                print(
                    f"→ advancing top {next_keep} pairs to next stage:",
                    flush=True,
                )
                for s in ranked[:next_keep]:
                    print(
                        f"   {fmt_pair(s)} gap1_err={s.gap1_flatness():.3f} "
                        f"skew={s.mean_skew_error:.3f}",
                        flush=True,
                    )

    elapsed = time.perf_counter() - t_all

    out_csv = "balance_cascade.csv"
    fieldnames = [
        "stage",
        "depth_lo",
        "depth_hi",
        "max_gap",
        "role_a",
        "role_b",
        "first_role",
        "second_role",
        "depth1",
        "depth2",
        "skill_gap",
        "sequence",
        "winner_role",
        "length",
        "draw",
    ]
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for row in rows:
            w.writerow(row)

    # Final ranking from last stage
    final = stage_rankings[-1]
    summary_lines.append("=" * 72)
    summary_lines.append("FINAL (stage 5 / top 5 @ 2..9, max_gap=2)")
    summary_lines.append(
        f"ranked by gap-1 skew error "
        f"(ideal strong={expected_strong_share(1):.0%}), then mean skew:"
    )
    for i, s in enumerate(final, 1):
        summary_lines.append(f"#{i} " + summarize_pair(s).replace("\n", "\n   "))
    summary_lines.append("")
    summary_lines.append(f"games_played: {len(rows)}")
    summary_lines.append(f"elapsed_s: {elapsed:.2f}")

    # Best gap-1 across all stages (flattest 1-depth-apart)
    best_gap1: PairStats | None = None
    best_err = 2.0
    for ranked in stage_rankings:
        for s in ranked:
            err = s.gap1_flatness()
            if err < best_err:
                best_err = err
                best_gap1 = s
    if best_gap1 is not None:
        b = best_gap1.by_gap.get(1)
        summary_lines.append("")
        summary_lines.append(
            f"BEST GAP-1 (flattest vs ideal {expected_strong_share(1):.0%} strong):"
        )
        summary_lines.append(
            f"  {fmt_pair(best_gap1)} skew_err={best_err:.3f} "
            f"strong:weak="
            f"{b.wins_strong if b else '?'}:{b.wins_weak if b else '?'} "
            f"draw={b.draw_rate if b else float('nan'):.1%}"
        )

    summary_path = "balance_cascade_summary.txt"
    text = "\n".join(summary_lines) + "\n"
    open(summary_path, "w").write(text)
    print("\n" + text, flush=True)
    print(f"wrote {out_csv} and {summary_path}", flush=True)


if __name__ == "__main__":
    main()
