#!/usr/bin/env python3
"""Deeper balance probe: top pairs at depths 3/6, equal and crossed."""

from __future__ import annotations

import csv
import os
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field

import paths
from parallel_games import run_game

MAX_MOVES = 128
DRAW_MAX = 0.14
BALANCE_MAX = 0.07
WORKERS = os.cpu_count() or 4

# Unique-effective representatives from balance_search (corrected engine).
PAIRS: list[tuple[str, str]] = [
    ("3(4O)-4(3O)", "3(4X)-4(3X)"),
    ("3(4O)-4(3O)", "3(O4)-4(X3)"),
    ("3(4O)-4(3O)", "3(O4)-4(3X)"),
    ("3(4O)-4(3O)", "3(X4)-4(X3)"),
    ("3(4O)-4(3O)", "3(X4)-4(3X)"),
]

# (depth_first, depth_second)
DEPTH_MODES: list[tuple[int, int]] = [
    (3, 3),
    (6, 6),
    (3, 6),
    (6, 3),
]


def depth_bucket(d1: int, d2: int) -> str:
    if d1 == 3 and d2 == 3:
        return "eq3"
    if d1 == 6 and d2 == 6:
        return "eq6"
    return "cross"


@dataclass
class ModeBucket:
    games: int = 0
    draws: int = 0
    wins_a: int = 0
    wins_b: int = 0

    def add(self, winner_role: str | None, role_a: str, role_b: str) -> None:
        self.games += 1
        if winner_role is None:
            self.draws += 1
        elif winner_role == role_a:
            self.wins_a += 1
        elif winner_role == role_b:
            self.wins_b += 1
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
        d = self.decisive
        if d == 0:
            return 1.0
        return abs(self.wins_a - self.wins_b) / d


@dataclass
class PairStats:
    role_a: str
    role_b: str
    games: int = 0
    draws: int = 0
    wins_a: int = 0
    wins_b: int = 0
    by_mode: dict[str, ModeBucket] = field(
        default_factory=lambda: defaultdict(ModeBucket)
    )

    def add(self, mode: str, winner_role: str | None) -> None:
        self.games += 1
        self.by_mode[mode].add(winner_role, self.role_a, self.role_b)
        if winner_role is None:
            self.draws += 1
        elif winner_role == self.role_a:
            self.wins_a += 1
        elif winner_role == self.role_b:
            self.wins_b += 1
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
        d = self.decisive
        if d == 0:
            return 1.0
        return abs(self.wins_a - self.wins_b) / d

    def meets_targets(self) -> bool:
        return (
            self.draw_rate < DRAW_MAX
            and self.balance_gap <= BALANCE_MAX
            and self.decisive > 0
        )

    def score(self) -> tuple[float, float, int]:
        return (self.draw_rate, self.balance_gap, -self.games)


def main() -> None:
    rows: list[dict] = []
    stats: dict[tuple[str, str], PairStats] = {
        p: PairStats(role_a=p[0], role_b=p[1]) for p in PAIRS
    }

    total = len(PAIRS) * 2 * len(DEPTH_MODES)
    print(
        f"deep 3/6: {len(PAIRS)} pairs × 2 orders × {len(DEPTH_MODES)} depth modes "
        f"= {total} games ({WORKERS} workers)",
        flush=True,
    )

    t0 = time.perf_counter()
    n = 0
    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        futures = {}
        for role_a, role_b in PAIRS:
            for first, second in ((role_a, role_b), (role_b, role_a)):
                for d1, d2 in DEPTH_MODES:
                    fut = ex.submit(run_game, first, second, d1, d2, False, MAX_MOVES)
                    futures[fut] = (role_a, role_b, first, second, d1, d2)

        for fut in as_completed(futures):
            role_a, role_b, first, second, d1, d2 = futures[fut]
            _, _, _, _, wrole, seq = fut.result()
            length = len(seq)
            draw = wrole is None
            mode = depth_bucket(d1, d2)
            s = stats[(role_a, role_b)]
            s.add(mode, wrole)
            rows.append(
                {
                    "role_a": role_a,
                    "role_b": role_b,
                    "first_role": first,
                    "second_role": second,
                    "depth1": d1,
                    "depth2": d2,
                    "sequence": seq,
                    "winner_role": wrole or "",
                    "winner_seat": "",
                    "length": length,
                    "draw": draw,
                }
            )
            n += 1
            print(
                f"  [{n}/{total}] {first} vs {second} "
                f"d={d1}/{d2} → "
                f"{'draw' if draw else wrole} len={length}",
                flush=True,
            )

    elapsed = time.perf_counter() - t0

    paths.ensure_runtime_dirs()
    out_csv = paths.balance_deep_csv()
    fieldnames = [
        "role_a",
        "role_b",
        "first_role",
        "second_role",
        "depth1",
        "depth2",
        "sequence",
        "winner_role",
        "winner_seat",
        "length",
        "draw",
    ]
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for row in rows:
            w.writerow(row)

    ranked = sorted(stats.values(), key=lambda x: x.score())
    candidates = [s for s in ranked if s.meets_targets()]

    lines = [
        f"games_played: {n}",
        f"elapsed_s: {elapsed:.2f}",
        f"draw_threshold: {DRAW_MAX}",
        f"balance_gap_threshold: {BALANCE_MAX}",
        f"max_moves_draw: {MAX_MOVES}",
        f"depths: equal 3/3, 6/6; cross 3/6, 6/3",
        f"pairs: {len(PAIRS)}",
        f"candidates_meeting_targets: {len(candidates)}",
        "",
        "RANKED (draw_rate, balance_gap, wins_a:wins_b:draws):",
    ]
    for s in ranked:
        ok = " OK" if s.meets_targets() else ""
        lines.append(
            f"  {s.role_a} vs {s.role_b}: "
            f"n={s.games} draw={s.draw_rate:.1%} gap={s.balance_gap:.1%} "
            f"wins {s.wins_a}:{s.wins_b} draws={s.draws}{ok}"
        )
        for mode in ("eq3", "eq6", "cross"):
            b = s.by_mode[mode]
            lines.append(
                f"    {mode}: n={b.games} draw={b.draw_rate:.1%} "
                f"gap={b.balance_gap:.1%} wins {b.wins_a}:{b.wins_b} draws={b.draws}"
            )

    lines.append("")
    if candidates:
        lines.append("MEETING TARGETS (draw_rate < 0.14 and balance_gap <= 0.07):")
        for s in candidates:
            lines.append(
                f"  {s.role_a} vs {s.role_b}: "
                f"n={s.games} draw={s.draw_rate:.1%} gap={s.balance_gap:.1%} "
                f"wins {s.wins_a}:{s.wins_b} draws={s.draws}"
            )
    else:
        lines.append("NO PAIR MET TARGETS.")

    summary_path = paths.balance_deep_summary()
    summary_path.write_text("\n".join(lines) + "\n")

    # Short ranked table to stdout
    print("\n" + "=" * 72, flush=True)
    print(
        f"{'pair':<48} {'draw':>6} {'gap':>6} {'a:b:d':>10} {'ok':>4}",
        flush=True,
    )
    print("-" * 72, flush=True)
    for s in ranked:
        pair = f"{s.role_a} vs {s.role_b}"
        if len(pair) > 48:
            pair = pair[:45] + "..."
        print(
            f"{pair:<48} {s.draw_rate:6.1%} {s.balance_gap:6.1%} "
            f"{s.wins_a}:{s.wins_b}:{s.draws:>2} "
            f"{'YES' if s.meets_targets() else 'no':>4}",
            flush=True,
        )
    print("=" * 72, flush=True)
    print(f"\nelapsed {elapsed:.1f}s; wrote {out_csv} and {summary_path}", flush=True)
    if candidates:
        print(f"meeting targets: {len(candidates)}", flush=True)
        for s in candidates:
            print(f"  {s.role_a} vs {s.role_b}", flush=True)
    else:
        print("meeting targets: none", flush=True)


if __name__ == "__main__":
    main()
