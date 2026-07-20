"""Catalog of mined puzzles (``output/puzzles.csv``) and seeded daily picks."""

from __future__ import annotations

import csv
import datetime as dt
import os
import random
from pathlib import Path

import paths
import puzzle
import state

DAILY_COUNT = 5
# Slots 1–5: hard, hard, medium, easy|medium (seeded), easy.
GOAL_LABELS = {"win": "win", "lose": "lose", "draw": "survive"}

# Demo / VHS overrides: pin calendar day and/or exact daily catalog indices.
ENV_DEMO_DATE = "DEMO_DATE"
ENV_DEMO_DAILY_PUZZLES = "DEMO_DAILY_PUZZLES"


def demo_date() -> dt.date | None:
    """Parse ``$DEMO_DATE`` (``YYYY-MM-DD``), or ``None`` if unset."""
    raw = os.environ.get(ENV_DEMO_DATE)
    if raw is None or not raw.strip():
        return None
    return dt.date.fromisoformat(raw.strip())


def today() -> dt.date:
    """Calendar day for puzzle UI: ``$DEMO_DATE`` when set, else system today."""
    pinned = demo_date()
    return pinned if pinned is not None else dt.date.today()


def demo_daily_puzzles() -> list[int] | None:
    """Parse ``$DEMO_DAILY_PUZZLES`` (comma-separated catalog indices), or ``None``."""
    raw = os.environ.get(ENV_DEMO_DAILY_PUZZLES)
    if raw is None or not raw.strip():
        return None
    return [int(part.strip()) for part in raw.split(",") if part.strip()]


def puzzle_list_path(path: Path | None = None) -> Path:
    return Path(path) if path is not None else paths.puzzles_csv()

def load_puzzle_list(*, path: Path | None = None) -> list[puzzle.PuzzleSpec]:
    """Load acceptable counted puzzles in stable CSV order (append-only safe)."""
    dest = puzzle_list_path(path)
    if not dest.is_file():
        return []
    out: list[puzzle.PuzzleSpec] = []
    with open(dest, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("status") != "counted":
                continue
            try:
                sols = int(row["solutions"])
                tier = row["tier"]
            except (KeyError, ValueError, TypeError):
                continue
            if not puzzle.solutions_acceptable(sols, tier):  # type: ignore[arg-type]
                continue
            mid = row.get("bot_depth_mid")
            end = row.get("bot_depth_end")
            boundary = row.get("mid_end")
            spec = puzzle.PuzzleSpec(
                variant=int(row["variant"]),
                tier=tier,  # type: ignore[arg-type]
                min_length=int(row["min_length"]),
                max_length=int(row["max_length"]),
                starts_with=row["starts_with"],
                draw_mode=row["draw_mode"],  # type: ignore[arg-type]
                goal=row["goal"],  # type: ignore[arg-type]
                bot_depth=int(row["bot_depth"]),
                human_seat=int(row["human_seat"]),
                role_p1=row["role_p1"],
                role_p2=row["role_p2"],
                solutions=sols,
                bot_depth_mid=int(mid) if mid not in (None, "") else None,
                bot_depth_end=int(end) if end not in (None, "") else None,
                mid_end=int(boundary) if boundary not in (None, "") else None,
            )
            if not puzzle.matches_tier_shape(spec):
                continue
            spec.catalog_index = len(out)
            out.append(spec)
    return out


def daily_slot_tiers(day: dt.date) -> list[puzzle.Tier]:
    """Tier for each of the five daily slots (slot 4 is seeded easy|medium)."""
    rng = random.Random(f"{puzzle.date_seed(day)}:daily-slot4")
    slot4: puzzle.Tier = rng.choice(("easy", "medium"))
    return ["hard", "hard", "medium", slot4, "easy"]


def reroute_indices(
    raw: list[int],
    catalog_len: int,
    *,
    solved: set[int] | frozenset[int] | None = None,
    skip_solved: bool = False,
) -> list[int]:
    """Advance past taken (and optionally solved) indices in list order."""
    if catalog_len <= 0 or not raw:
        return []
    solved_set = set(solved or ())
    taken: set[int] = set()
    out: list[int] = []
    for start in raw:
        i = start % catalog_len
        first = i
        while True:
            blocked = i in taken or (skip_solved and i in solved_set)
            if not blocked:
                taken.add(i)
                out.append(i)
                break
            i = (i + 1) % catalog_len
            if i == first:
                # Catalog exhausted under skip_solved — accept first free slot.
                while i in taken and len(taken) < catalog_len:
                    i = (i + 1) % catalog_len
                if i not in taken:
                    taken.add(i)
                    out.append(i)
                break
    return out


def _pick_from_tier_pool(
    pool: list[int],
    rng: random.Random,
    *,
    taken: set[int],
    solved: set[int],
    skip_solved: bool,
) -> int | None:
    """Seeded pick from a sorted tier pool, skipping taken / optionally solved."""
    if not pool:
        return None
    start = rng.randrange(len(pool))
    for offset in range(len(pool)):
        idx = pool[(start + offset) % len(pool)]
        if idx in taken:
            continue
        if skip_solved and idx in solved:
            continue
        return idx
    for offset in range(len(pool)):
        idx = pool[(start + offset) % len(pool)]
        if idx not in taken:
            return idx
    return None


def select_day_indices(
    day: dt.date,
    catalog: list[puzzle.PuzzleSpec],
    *,
    solved: set[int] | frozenset[int] | None = None,
    skip_solved: bool = False,
) -> list[int]:
    """Five catalog indices: hard, hard, medium, easy|medium, easy.

    When ``$DEMO_DAILY_PUZZLES`` is set and ``day`` matches ``today()`` (so a
    pinned ``$DEMO_DATE`` selects that offering), return those catalog indices
    instead of seeded picks — keeps VHS tapes stable as the catalog grows.
    """
    if not catalog:
        return []
    pinned = demo_daily_puzzles()
    if pinned is not None and day == today():
        return [i for i in pinned if 0 <= i < len(catalog)]
    solved_set = set(solved or ())
    by_tier: dict[str, list[int]] = {"hard": [], "medium": [], "easy": []}
    for p in catalog:
        idx = p.catalog_index
        if idx is None:
            continue
        by_tier.setdefault(p.tier, []).append(int(idx))
    for tier_indices in by_tier.values():
        tier_indices.sort()

    taken: set[int] = set()
    out: list[int] = []
    for slot, tier in enumerate(daily_slot_tiers(day)):
        rng = random.Random(f"{puzzle.date_seed(day)}:daily{slot}")
        pick = _pick_from_tier_pool(
            by_tier.get(tier, []),
            rng,
            taken=taken,
            solved=solved_set,
            skip_solved=skip_solved,
        )
        if pick is None:
            continue
        taken.add(pick)
        out.append(pick)
    return out


def day_puzzles_from_catalog(
    day: dt.date,
    catalog: list[puzzle.PuzzleSpec],
    *,
    solved: set[int] | frozenset[int] | None = None,
    skip_solved: bool = False,
) -> list[puzzle.PuzzleSpec]:
    """Return the day's puzzles (copies) with solved flags applied."""
    solved_set = set(solved or ())
    indices = select_day_indices(
        day, catalog, solved=solved_set, skip_solved=skip_solved
    )
    out: list[puzzle.PuzzleSpec] = []
    for idx in indices:
        p = catalog[idx]
        d = p.to_dict()
        d["solved"] = idx in solved_set
        d["catalog_index"] = idx
        out.append(puzzle.PuzzleSpec.from_dict(d))
    return out


def filter_puzzles(
    catalog: list[puzzle.PuzzleSpec],
    *,
    tier: puzzle.Tier | None = None,
    variant: int | None = None,
    goal: puzzle.Goal | None = None,
    skip_solved: bool = False,
    solved: set[int] | frozenset[int] | None = None,
) -> list[puzzle.PuzzleSpec]:
    solved_set = set(solved or ())
    out: list[puzzle.PuzzleSpec] = []
    for p in catalog:
        idx = p.catalog_index if p.catalog_index is not None else -1
        if skip_solved and idx in solved_set:
            continue
        if tier is not None and p.tier != tier:
            continue
        if variant is not None and p.variant != variant:
            continue
        if goal is not None and p.goal != goal:
            continue
        out.append(p)
    return out


def pick_random_index(
    catalog: list[puzzle.PuzzleSpec],
    *,
    tier: puzzle.Tier | None = None,
    skip_solved: bool = False,
    solved: set[int] | frozenset[int] | None = None,
    rng: random.Random | None = None,
) -> int | None:
    """Random catalog index matching filters, or None if empty."""
    pool = filter_puzzles(
        catalog,
        tier=tier,
        skip_solved=skip_solved,
        solved=solved,
    )
    if not pool:
        return None
    pick = (rng or random.Random()).choice(pool)
    return pick.catalog_index


def daily_indices_in_window(
    today: dt.date,
    catalog: list[puzzle.PuzzleSpec],
    *,
    days: int = 10,
    solved: set[int] | frozenset[int] | None = None,
    skip_solved: bool = False,
) -> set[int]:
    """Union of resolved daily indices for ``today`` and the prior ``days-1`` days."""
    found: set[int] = set()
    for offset in range(days):
        day = today - dt.timedelta(days=offset)
        found.update(
            select_day_indices(
                day, catalog, solved=solved, skip_solved=skip_solved
            )
        )
    return found


def goal_label(goal: str) -> str:
    return GOAL_LABELS.get(goal, goal)


def format_variant_roles(role_p1: str, role_p2: str) -> str:
    """Formatted role text (not compact 3(4O) notation)."""
    return (
        f"{state.format_role_goals(role_p1, role_p2)}  vs  "
        f"{state.format_role_goals(role_p2, role_p1)}"
    )


def format_bot_depths(mid: int | None, end: int | None) -> str:
    m = mid if mid is not None else 0
    e = end if end is not None else 0
    return f"{m} \u2192 {e}"
