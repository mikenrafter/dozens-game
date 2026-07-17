"""Picklable single-game worker for running bot-vs-bot games in a process pool.

Each call runs in its own process (ProcessPoolExecutor), so mutating
`state`'s module-level globals (NAMES/GOALS/IGNORED_PATTERNS) inside a worker
never races with other concurrently-running games.
"""

from __future__ import annotations

import state
from state import P1, P2, play_instant


def run_game(
    first: str,
    second: str,
    d1: int,
    d2: int,
    rare_draws: bool = False,
    max_moves: int = 128,
    mover_advantage: bool = False,
) -> tuple[str, str, int, int, str | None, str]:
    """Play one game. Returns (first, second, d1, d2, winner_role_or_None, sequence)."""
    state.set_seat_roles(first, second)
    seq, winner = play_instant(
        {P1: d1, P2: d2},
        max_moves=max_moves,
        rare_draws=rare_draws,
        mover_advantage=mover_advantage,
    )
    winner_role = None if winner is None else state.NAMES[winner]
    return first, second, d1, d2, winner_role, seq
