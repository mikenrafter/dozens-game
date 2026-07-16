"""Bot search and move selection."""

from __future__ import annotations

import state
from win import player_wins, run_counts

WIN_SCORE = 1_000_000


def outcome(board: str, bot: int) -> int | None:
    """Terminal score for `bot` at this board, or None if not terminal.

    A simultaneous win (both seats satisfy their win condition here) is a
    draw — scores 0, not a win for either side — regardless of whose move
    it would be.
    """
    opp = state.other(bot)
    bot_wins = player_wins(board, bot)
    opp_wins = player_wins(board, opp)
    if bot_wins and opp_wins:
        return 0
    if bot_wins:
        return WIN_SCORE
    if opp_wins:
        return -WIN_SCORE
    return None


def evaluate(board: str, bot: int) -> int:
    """Higher is better for bot. Wins dominate; else prefer longer run sets."""
    term = outcome(board, bot)
    if term is not None:
        return term
    opp = state.other(bot)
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
    """Minimax for `bot`. Wins score WIN_SCORE - ply (shorter mates preferred);
    simultaneous wins are a draw (0), independent of ply."""
    term = outcome(board, bot)
    if term == WIN_SCORE:
        return WIN_SCORE - ply
    if term == -WIN_SCORE:
        return -WIN_SCORE + ply
    if term == 0:
        return 0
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
    """Pick choice index 0 (X) or 1 (O); prefer shortest forced win.

    Every (depth + 1)th move by this seat, play the opposite of the planned
    move (depth 2 → every 3rd turn; depth 9 → every 10th). Depths other than
    2 and 3 still take an immediate win on those turns. Depths above 3 also
    skip that blunder when the wrong stone would lose immediately.
    """
    best_i = 0
    best_val = -WIN_SCORE * 2
    for i, sym in enumerate(state.SYMBOLS):
        nxt = board + sym
        term = outcome(nxt, bot)
        if term == WIN_SCORE:
            val = WIN_SCORE - 1  # mate in 1
        elif term == -WIN_SCORE:
            val = -WIN_SCORE + 1
        elif term == 0:
            val = 0  # simultaneous win here = draw
        else:
            val = bot_search(nxt, state.other(bot), bot, depth - 1, ply=1)
        if val > best_val:
            best_val = val
            best_i = i
    # 1-indexed move count for this seat (P1/P2 each move on alternate plies).
    move_n = len(board) // 2 + 1
    if move_n % (depth + 1) == 0:
        wrong = 1 - best_i
        if depth not in (2, 3):
            nxt_best = board + state.SYMBOLS[best_i]
            if outcome(nxt_best, bot) == WIN_SCORE:
                return best_i
        if depth > 3:
            nxt = board + state.SYMBOLS[wrong]
            if outcome(nxt, bot) == -WIN_SCORE:
                return best_i
        return wrong
    return best_i
