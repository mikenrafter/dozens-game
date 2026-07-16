#!/usr/bin/env python3
"""Exhaustive bot tournament: C(16,2)×2 seat orders×8×8 depths = 15,360 games."""

from __future__ import annotations

import csv
import itertools
import time
from collections import Counter
from pathlib import Path

import state
from state import P1, P2, play_instant, set_seat_roles
from win import is_contested

ROOT = Path(__file__).resolve().parent
CSV_PATH = ROOT / "exhaustive_results.csv"
SUMMARY_PATH = ROOT / "exhaustive_results_summary.txt"
PROGRESS_PATH = ROOT / "exhaustive_progress.txt"
DEPTHS = list(range(2, 10))  # 2..9
PROGRESS_EVERY = 100


def main() -> None:
    # Sanity: contested filter must be active under default seat pair.
    set_seat_roles(*state.DEFAULT_ORDER)
    assert is_contested("XXO"), "contested filter inactive (XXO should be contested)"
    print("contested filter active: is_contested('XXO')=True", flush=True)

    roles = sorted(state.ROLE_GOALS)
    assert len(roles) == 16

    configs: list[tuple[str, str, int, int]] = []
    for a, b in itertools.combinations(roles, 2):
        for first, second in ((a, b), (b, a)):
            for d1, d2 in itertools.product(DEPTHS, DEPTHS):
                configs.append((first, second, d1, d2))
    assert len(configs) == 15_360, len(configs)

    t0 = time.perf_counter()
    role_wins: Counter[str] = Counter()
    seat_wins: Counter[int] = Counter()  # 1=first, 2=second

    with CSV_PATH.open("w", newline="", buffering=1) as f:
        w = csv.writer(f)
        w.writerow(
            [
                "first_role",
                "second_role",
                "depth1",
                "depth2",
                "sequence",
                "winner_role",
                "winner_seat",
                "length",
            ]
        )
        f.flush()
        for i, (first, second, d1, d2) in enumerate(configs, start=1):
            set_seat_roles(first, second)
            g0 = time.perf_counter()
            seq, winner = play_instant({P1: d1, P2: d2})
            gdt = time.perf_counter() - g0
            winner_role = state.NAMES[winner]
            winner_seat = winner + 1  # 1 or 2
            w.writerow(
                [first, second, d1, d2, seq, winner_role, winner_seat, len(seq)]
            )
            role_wins[winner_role] += 1
            seat_wins[winner_seat] += 1
            if gdt > 30:
                print(
                    f"SLOW {gdt:.1f}s  {first} vs {second} d={d1},{d2} "
                    f"len={len(seq)}",
                    flush=True,
                )
            if i % PROGRESS_EVERY == 0 or i == len(configs) or i == 1:
                elapsed = time.perf_counter() - t0
                rate = i / elapsed if elapsed else 0
                eta = (len(configs) - i) / rate if rate else 0
                msg = (
                    f"... {i}/{len(configs)}  {elapsed:.1f}s  "
                    f"{rate:.1f} g/s  ETA {eta:.0f}s  "
                    f"last={first} vs {second} d={d1},{d2} len={len(seq)}"
                )
                print(msg, flush=True)
                PROGRESS_PATH.write_text(msg + "\n")
                f.flush()

    elapsed = time.perf_counter() - t0
    total = sum(role_wins.values())
    assert total == 15_360

    top = role_wins.most_common(3)
    lines = [
        f"total_games: {total}",
        f"elapsed_seconds: {elapsed:.1f}",
        f"contested_filter: active (XXO contested under DEFAULT_ORDER)",
        f"seat1_wins (first to move): {seat_wins[1]}",
        f"seat2_wins (second to move): {seat_wins[2]}",
        "wins_by_role:",
    ]
    for role, n in role_wins.most_common():
        lines.append(f"  {role}: {n}")
    lines.append("top3_roles_by_wins:")
    for role, n in top:
        lines.append(f"  {role}: {n}")
    SUMMARY_PATH.write_text("\n".join(lines) + "\n")
    print(f"wrote {CSV_PATH} ({total} rows + header)")
    print(f"wrote {SUMMARY_PATH}")
    print(f"elapsed {elapsed:.1f}s  seat1={seat_wins[1]} seat2={seat_wins[2]}")
    print("top3:", top)


if __name__ == "__main__":
    main()
