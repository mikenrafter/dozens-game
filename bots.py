"""Bot search and move selection."""

from __future__ import annotations

from contextlib import contextmanager

import state
from win import player_wins, run_counts, winning_patterns

WIN_SCORE = 1_000_000


@contextmanager
def _ignored_branch(base: set[str]):
    """Run a search branch with `base` as IGNORED_PATTERNS; restore after."""
    saved = set(state.IGNORED_PATTERNS)
    state.IGNORED_PATTERNS.clear()
    state.IGNORED_PATTERNS.update(base)
    try:
        yield
    finally:
        state.IGNORED_PATTERNS.clear()
        state.IGNORED_PATTERNS.update(saved)


def _resolve_rare_simultaneous(board: str, bot: int) -> int | None:
    """Apply rare-draws blacklisting for a simultaneous-win board.

    Mutates `state.IGNORED_PATTERNS` like `apply_move`. Returns:
      WIN_SCORE / -WIN_SCORE  — resolved to a single seat
      0                       — robust draw (nothing left to ignore)
      None                    — safe pass-through; play continues
    """
    opp = state.other(bot)
    while player_wins(board, bot) and player_wins(board, opp):
        pats = set(winning_patterns(board, bot)) | set(winning_patterns(board, opp))
        new = pats - state.IGNORED_PATTERNS
        if not new:
            return 0
        state.IGNORED_PATTERNS.update(new)
    if player_wins(board, bot):
        return WIN_SCORE
    if player_wins(board, opp):
        return -WIN_SCORE
    return None


def outcome(board: str, bot: int) -> int | None:
    """Terminal score for `bot` at this board, or None if not terminal.

    Simultaneous wins:
      - mover advantage → win for whoever placed the last stone
      - rare draws → blacklist tied patterns and re-score; may pass through
        (None), resolve to a seat, or become a robust draw (0)
      - otherwise → draw (0)
    """
    opp = state.other(bot)
    bot_wins = player_wins(board, bot)
    opp_wins = player_wins(board, opp)
    if bot_wins and opp_wins:
        if state.MOVER_ADVANTAGE:
            last = state.P1 if len(board) % 2 == 1 else state.P2
            return WIN_SCORE if bot == last else -WIN_SCORE
        if state.RARE_DRAWS:
            return _resolve_rare_simultaneous(board, bot)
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


def _immediate_move_score(board: str, sym: str, bot: int, ply_after: int) -> int | None:
    """Terminal score after `sym` is appended, or None if the game continues.

    May extend `IGNORED_PATTERNS` when rare-draws passes through a simultaneous
    win on this stone.
    """
    term = outcome(board + sym, bot)
    if term is None:
        return None
    if term == WIN_SCORE:
        return WIN_SCORE - ply_after
    if term == -WIN_SCORE:
        return -WIN_SCORE + ply_after
    return 0


def _opp_has_immediate_win(board: str, bot: int) -> bool:
    """True if the opponent, to move on `board`, can win on this turn."""
    base = set(state.IGNORED_PATTERNS)
    # Settle rare-draws pass-through on `board` before probing replies.
    with _ignored_branch(base):
        if outcome(board, bot) is not None:
            return False
        settled = set(state.IGNORED_PATTERNS)
    for sym in state.SYMBOLS:
        with _ignored_branch(settled):
            if outcome(board + sym, bot) == -WIN_SCORE:
                return True
    return False


def _horizon_score(board: str, turn: int, bot: int, ply: int) -> int:
    """Depth-0 score: respect one-ply wins/losses before any heuristic.

    If the side to move can force an immediate loss for `bot`, that loss wins
    out over any optimistic run-count eval (and over wins that would only
    appear if the opponent declined to take the win).
    """
    base = set(state.IGNORED_PATTERNS)
    if turn != bot:
        saw_draw = False
        for sym in state.SYMBOLS:
            with _ignored_branch(base):
                scored = _immediate_move_score(board, sym, bot, ply + 1)
            if scored is None:
                continue
            if scored <= -WIN_SCORE // 2:
                return scored
            if scored == 0:
                saw_draw = True
        if saw_draw:
            return 0
        with _ignored_branch(base):
            return evaluate(board, bot)

    saw_loss = False
    saw_draw = False
    quiet: list[str] = []
    for sym in state.SYMBOLS:
        with _ignored_branch(base):
            scored = _immediate_move_score(board, sym, bot, ply + 1)
        if scored is None:
            quiet.append(sym)
            continue
        if scored >= WIN_SCORE // 2:
            return scored
        if scored <= -WIN_SCORE // 2:
            saw_loss = True
        elif scored == 0:
            saw_draw = True

    if quiet:
        if all(_opp_has_immediate_win(board + sym, bot) for sym in quiet):
            return -WIN_SCORE + ply + 2
        with _ignored_branch(base):
            return evaluate(board, bot)

    if saw_loss:
        return -WIN_SCORE + ply + 1
    if saw_draw:
        return 0
    with _ignored_branch(base):
        return evaluate(board, bot)


def bot_search(board: str, turn: int, bot: int, depth: int, ply: int) -> int:
    """Minimax for `bot`. Wins score WIN_SCORE - ply (shorter mates preferred).

    On the opponent's turn, an immediate winning reply ends the search for that
    node: quieter sibling lines (and any cooperative wins they contain) are
    ignored so the bot cannot plan on the opponent declining the win.

    Rare-draws simultaneous wins blacklist their patterns and continue (pass
    through) unless they resolve to a seat or a robust draw.
    """
    enter_ignored = set(state.IGNORED_PATTERNS)
    try:
        term = outcome(board, bot)
        if term == WIN_SCORE:
            return WIN_SCORE - ply
        if term == -WIN_SCORE:
            return -WIN_SCORE + ply
        if term == 0:
            return 0
        # `outcome` may have extended IGNORED under rare-draws; keep that for
        # every child of this node.
        node_ignored = set(state.IGNORED_PATTERNS)
        if depth == 0:
            with _ignored_branch(node_ignored):
                return _horizon_score(board, turn, bot, ply)

        maximizing = turn == bot
        if maximizing:
            best = -WIN_SCORE * 2
            for sym in state.SYMBOLS:
                with _ignored_branch(node_ignored):
                    scored = _immediate_move_score(board, sym, bot, ply + 1)
                    if scored is not None:
                        val = scored
                    else:
                        val = bot_search(
                            board + sym, state.other(turn), bot, depth - 1, ply + 1
                        )
                if val > best:
                    best = val
            return best

        best = WIN_SCORE * 2
        quiet: list[str] = []
        immediate_loss: int | None = None
        for sym in state.SYMBOLS:
            with _ignored_branch(node_ignored):
                scored = _immediate_move_score(board, sym, bot, ply + 1)
            if scored is None:
                quiet.append(sym)
                continue
            if scored <= -WIN_SCORE // 2:
                if immediate_loss is None or scored < immediate_loss:
                    immediate_loss = scored
            elif scored < best:
                best = scored
        if immediate_loss is not None:
            return immediate_loss

        for sym in quiet:
            with _ignored_branch(node_ignored):
                val = bot_search(
                    board + sym, state.other(turn), bot, depth - 1, ply + 1
                )
            if val < best:
                best = val
        return best
    finally:
        state.IGNORED_PATTERNS.clear()
        state.IGNORED_PATTERNS.update(enter_ignored)


def bot_choose(board: str, bot: int, depth: int) -> int:
    """Pick choice index 0 (X) or 1 (O); prefer shortest forced win.

    Every (depth + 1)th move by this seat, play the opposite of the planned
    move (depth 2 → every 3rd turn; depth 9 → every 10th). Depths other than
    2 and 3 still take an immediate win on those turns. Depths above 3 also
    skip that blunder when the wrong stone would lose immediately.
    """
    root_ignored = set(state.IGNORED_PATTERNS)
    best_i = 0
    best_val = -WIN_SCORE * 2
    for i, sym in enumerate(state.SYMBOLS):
        with _ignored_branch(root_ignored):
            nxt = board + sym
            term = outcome(nxt, bot)
            if term == WIN_SCORE:
                val = WIN_SCORE - 1  # mate in 1
            elif term == -WIN_SCORE:
                val = -WIN_SCORE + 1
            elif term == 0:
                val = 0  # robust draw (or non-rare simultaneous)
            else:
                # Pass-through under rare-draws lands here (term is None) as
                # well as ordinary quiet moves.
                if _opp_has_immediate_win(nxt, bot):
                    val = -WIN_SCORE + 2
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
            with _ignored_branch(root_ignored):
                nxt_best = board + state.SYMBOLS[best_i]
                if outcome(nxt_best, bot) == WIN_SCORE:
                    return best_i
        if depth > 3:
            with _ignored_branch(root_ignored):
                nxt = board + state.SYMBOLS[wrong]
                if outcome(nxt, bot) == -WIN_SCORE:
                    return best_i
                if _opp_has_immediate_win(nxt, bot):
                    return best_i
        return wrong
    return best_i
