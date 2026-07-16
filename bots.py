"""Bot search and move selection."""

from __future__ import annotations

import state
from win import player_wins, run_counts

WIN_SCORE = 1_000_000


def evaluate(board: str, bot: int) -> int:
    """Higher is better for bot. Wins dominate; else prefer longer run sets."""
    opp = state.other(bot)
    if player_wins(board, bot):
        return WIN_SCORE
    if player_wins(board, opp):
        return -WIN_SCORE
    b3, b4 = run_counts(board, bot)
    o3, o4 = run_counts(board, opp)
    return (
        max(b3, b4) * 100
        + b3 * 4
        + b4 * 5
        - max(o3, o4) * 80
        - o3 * 3
        - o4 * 4
    )


def bot_search(board: str, turn: int, bot: int, depth: int, ply: int) -> int:
    """Minimax for `bot`. Wins score WIN_SCORE - ply (shorter mates preferred)."""
    if player_wins(board, bot):
        return WIN_SCORE - ply
    opp = state.other(bot)
    if player_wins(board, opp):
        return -WIN_SCORE + ply
    if depth == 0:
        return evaluate(board, bot)

    maximizing = turn == bot
    best = -WIN_SCORE * 2 if maximizing else WIN_SCORE * 2
    for sym in state.SYMBOLS:
        nxt = board + sym
        val = bot_search(nxt, state.other(turn), bot, depth - 1, ply + 1)
        if maximizing:
            if val > best:
                best = val
        else:
            if val < best:
                best = val
    return best


def bot_choose(board: str, bot: int, depth: int) -> int:
    """Pick choice index 0 (X) or 1 (O); prefer shortest forced win."""
    best_i = 0
    best_val = -WIN_SCORE * 2
    for i, sym in enumerate(state.SYMBOLS):
        nxt = board + sym
        if player_wins(nxt, bot):
            val = WIN_SCORE - 1  # mate in 1
        else:
            val = bot_search(nxt, state.other(bot), bot, depth - 1, ply=1)
        if val > best_val:
            best_val = val
            best_i = i
    return best_i
