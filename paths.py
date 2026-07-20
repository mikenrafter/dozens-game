"""Package data and player progress locations.

Game assets (balance tables, puzzle catalog) live under ``output/`` next to the
source tree so ``dozens`` works from any cwd. Player progress lives under
XDG data home (default ``~/.local/share/dozens-game/``).
"""

from __future__ import annotations

import os
from pathlib import Path


def package_root() -> Path:
    """Directory containing this package (checkout or Nix store copy)."""
    return Path(__file__).resolve().parent


def output_dir() -> Path:
    return package_root() / "output"


def balance_cascade_csv() -> Path:
    return output_dir() / "balance_cascade.csv"


def balance_cascade_summary() -> Path:
    return output_dir() / "balance_cascade_summary.txt"


def puzzles_csv() -> Path:
    """Mined puzzle catalog consumed by the daily puzzle mode."""
    return output_dir() / "puzzles.csv"


def puzzle_path_catalog() -> Path:
    """Shared board/path repertoire used while searching for puzzles."""
    return output_dir() / "puzzle_path_catalog.csv"


def puzzle_search_hits() -> Path:
    return output_dir() / "puzzle_search_hits.jsonl"


def puzzle_search_log() -> Path:
    return output_dir() / "puzzle_search.log"


def player_data_dir() -> Path:
    """``~/.local/share/dozens-game`` (or ``$XDG_DATA_HOME/dozens-game``)."""
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        root = Path(xdg) / "dozens-game"
    else:
        root = Path.home() / ".local" / "share" / "dozens-game"
    root.mkdir(parents=True, exist_ok=True)
    return root


def puzzles_progress_path() -> Path:
    """Player puzzle progress (solved indices + daily offerings)."""
    return player_data_dir() / "puzzles.json"


def ensure_runtime_dirs() -> None:
    """Create player data dir (and ensure ``output/`` exists for searches)."""
    player_data_dir()
    output_dir().mkdir(parents=True, exist_ok=True)
