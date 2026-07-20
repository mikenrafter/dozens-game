"""Durable puzzle progress cache with crash-safe atomic writes.

Solved flags are keyed by catalog index into ``output/puzzles.csv``.
Daily offerings are selected by seeded index picks (see ``puzzle_pool``).

Progress is stored under XDG data home:
``~/.local/share/dozens-game/puzzles.json`` (or ``$XDG_DATA_HOME/...``).
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Callable

import paths
import puzzle
import puzzle_pool

CACHE_NAME = "puzzles.json"
STAGING_NAME = "puzzles.new.json"


def cache_paths(cache_path: Path | None = None) -> tuple[Path, Path]:
    final = cache_path if cache_path is not None else paths.puzzles_progress_path()
    staging = final.with_name(STAGING_NAME)
    return final, staging


def recover_staging(*, cache_path: Path | None = None) -> None:
    """If a staging file exists, finish the interrupted replace onto the cache."""
    final, staging = cache_paths(cache_path)
    if staging.is_file():
        os.replace(staging, final)


def load_cache(*, cache_path: Path | None = None) -> dict:
    """Return the raw cache mapping.

    Modern shape::
        {"solved_indices": [int, ...], "days": {"YYYY-MM-DD": [int, ...]}}

    Legacy shape (date → list of puzzle dicts) is accepted and migrated on write.
    """
    paths.ensure_runtime_dirs()
    recover_staging(cache_path=cache_path)
    final, _ = cache_paths(cache_path)
    if not final.is_file():
        return {"solved_indices": [], "days": {}}
    try:
        data = json.loads(final.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"solved_indices": [], "days": {}}
    if not isinstance(data, dict):
        return {"solved_indices": [], "days": {}}
    return _normalize_store(data)


def _normalize_store(data: dict) -> dict:
    if "solved_indices" in data or "days" in data:
        solved = [int(x) for x in data.get("solved_indices", [])]
        days: dict[str, list[int]] = {}
        for key, val in (data.get("days") or {}).items():
            if isinstance(val, list) and val and isinstance(val[0], dict):
                days[key] = [
                    int(p["catalog_index"])
                    for p in val
                    if isinstance(p, dict) and p.get("catalog_index") is not None
                ]
            elif isinstance(val, list):
                days[key] = [int(x) for x in val]
        return {"solved_indices": sorted(set(solved)), "days": days}

    # Legacy: date → list of puzzle dicts
    solved: list[int] = []
    days: dict[str, list[int]] = {}
    for key, raw in data.items():
        if not isinstance(raw, list):
            continue
        indices: list[int] = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            if entry.get("solved") and entry.get("catalog_index") is not None:
                solved.append(int(entry["catalog_index"]))
            if entry.get("catalog_index") is not None:
                indices.append(int(entry["catalog_index"]))
            elif "variant" in entry:
                # Pre-catalog cache: keep empty day slot; solved not recoverable by index.
                pass
        if indices:
            days[key] = indices
    return {"solved_indices": sorted(set(solved)), "days": days}


def write_cache(data: dict, *, cache_path: Path | None = None) -> None:
    """Atomically write the full cache via staging file + os.replace."""
    paths.ensure_runtime_dirs()
    final, staging = cache_paths(cache_path)
    normalized = _normalize_store(data)
    payload = json.dumps(normalized, indent=2, sort_keys=True) + "\n"
    staging.parent.mkdir(parents=True, exist_ok=True)
    with open(staging, "w", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(staging, final)


def solved_indices(*, cache_path: Path | None = None) -> set[int]:
    return set(load_cache(cache_path=cache_path).get("solved_indices", []))


def get_day(
    day: dt.date,
    *,
    cache_path: Path | None = None,
    catalog: list[puzzle.PuzzleSpec] | None = None,
    skip_solved: bool = False,
    list_path: Path | None = None,
) -> list[puzzle.PuzzleSpec] | None:
    """Return puzzles for ``day`` if the day was previously ensured, else None.

    When the modern cache only stores indices, rebuild specs from the catalog.
    """
    store = load_cache(cache_path=cache_path)
    raw = store.get("days", {}).get(day.isoformat())
    if raw is None:
        return None
    cat = catalog if catalog is not None else puzzle_pool.load_puzzle_list(path=list_path)
    solved = set(store.get("solved_indices", []))
    # Prefer live selection (honors skip_solved) but keep day marker present.
    return puzzle_pool.day_puzzles_from_catalog(
        day, cat, solved=solved, skip_solved=skip_solved
    )


def put_day(
    day: dt.date,
    puzzles: list[puzzle.PuzzleSpec],
    *,
    cache_path: Path | None = None,
) -> None:
    store = load_cache(cache_path=cache_path)
    indices: list[int] = []
    for p in puzzles:
        if p.catalog_index is not None:
            indices.append(int(p.catalog_index))
    store.setdefault("days", {})[day.isoformat()] = indices
    for p in puzzles:
        if p.solved and p.catalog_index is not None:
            solved = set(store.get("solved_indices", []))
            solved.add(int(p.catalog_index))
            store["solved_indices"] = sorted(solved)
    write_cache(store, cache_path=cache_path)


def mark_solved(
    day: dt.date | None,
    catalog_index: int,
    *,
    cache_path: Path | None = None,
    variant: int | None = None,
) -> None:
    """Mark a catalog puzzle solved. ``day`` / ``variant`` kept for call-site compat."""
    del variant  # legacy kw
    store = load_cache(cache_path=cache_path)
    solved = set(store.get("solved_indices", []))
    solved.add(int(catalog_index))
    store["solved_indices"] = sorted(solved)
    if day is not None:
        store.setdefault("days", {}).setdefault(day.isoformat(), [])
    write_cache(store, cache_path=cache_path)


def ensure_day(
    day: dt.date,
    *,
    cache_path: Path | None = None,
    progress: Callable[[str], None] | None = None,
    skip_solved: bool = False,
    list_path: Path | None = None,
    catalog: list[puzzle.PuzzleSpec] | None = None,
) -> list[puzzle.PuzzleSpec]:
    """Return today's catalog picks; no heavy generation."""
    if progress:
        progress(f"Loading puzzles for {day.isoformat()}…")
    cat = catalog if catalog is not None else puzzle_pool.load_puzzle_list(path=list_path)
    solved = solved_indices(cache_path=cache_path)
    puzzles = puzzle_pool.day_puzzles_from_catalog(
        day, cat, solved=solved, skip_solved=skip_solved
    )
    put_day(day, puzzles, cache_path=cache_path)
    if progress:
        progress("")
    return puzzles
