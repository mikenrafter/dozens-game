"""Win detection and run-pattern scoring."""

from __future__ import annotations

import state


def occurrences(board: str, pattern: str) -> list[tuple[int, int]]:
    """Greedy left-to-right non-overlapping matches."""
    out: list[tuple[int, int]] = []
    i, n, m = 0, len(board), len(pattern)
    while i + m <= n:
        if board[i : i + m] == pattern:
            out.append((i, i + m))
            i += m
        else:
            i += 1
    return out


def matches_goal(pattern: str, length: int, anchor: str, side: str) -> bool:
    """True if `pattern` satisfies this (length, anchor, side) goal."""
    if len(pattern) != length:
        return False
    key = pattern[0] if side == "start" else pattern[-1]
    return key == anchor


def pattern_owners(pattern: str) -> list[int]:
    """Seats whose current goals would score this exact pattern."""
    length = len(pattern)
    owners: list[int] = []
    for player in (state.P1, state.P2):
        for goal_len, anchor, side in state.GOALS[player]:
            if goal_len == length and matches_goal(pattern, goal_len, anchor, side):
                owners.append(player)
                break
    return owners


def is_contested(pattern: str) -> bool:
    """Patterns that both seats could claim count for neither (no shared wins)."""
    return len(pattern_owners(pattern)) >= 2


def all_patterns(
    board: str, length: int, anchor: str, side: str = "end"
) -> list[tuple[str, list[tuple[int, int]]]]:
    """Distinct patterns of `length` anchored on `side` ('start'|'end').

    Contested patterns (also claimable by the opponent) are omitted.
    """
    out: list[tuple[str, list[tuple[int, int]]]] = []
    seen: set[str] = set()
    for i in range(max(0, len(board) - length + 1)):
        p = board[i : i + length]
        key = p[0] if side == "start" else p[-1]
        if key != anchor or p in seen:
            continue
        seen.add(p)
        if p in state.IGNORED_PATTERNS:
            continue
        if is_contested(p):
            continue
        out.append((p, occurrences(board, p)))
    return out


def best_pattern(
    board: str, length: int, anchor: str, side: str = "end"
) -> tuple[str | None, list[tuple[int, int]]]:
    """Best identical pattern of `length` for the given anchor side."""
    best_p: str | None = None
    best_spans: list[tuple[int, int]] = []
    for p, spans in all_patterns(board, length, anchor, side):
        if len(spans) > len(best_spans):
            best_p, best_spans = p, spans
    return best_p, best_spans


def is_win(spans: list[tuple[int, int]], length: int) -> bool:
    return len(spans) >= state.NEED[length]


def player_wins(board: str, player: int) -> bool:
    for length, anchor, side in state.GOALS[player]:
        _, spans = best_pattern(board, length, anchor, side)
        if is_win(spans, length):
            return True
    return False


def winning_patterns(board: str, player: int) -> list[str]:
    """Pattern(s) currently satisfying this player's win (usually 0 or 1)."""
    out: list[str] = []
    for length, anchor, side in state.GOALS[player]:
        p, spans = best_pattern(board, length, anchor, side)
        if p is not None and is_win(spans, length):
            out.append(p)
    return out


def run_counts(board: str, player: int) -> tuple[int, int]:
    """Best identical-run copy counts for this player's two goals (len3, len4)."""
    counts = {3: 0, 4: 0}
    for length, anchor, side in state.GOALS[player]:
        _, spans = best_pattern(board, length, anchor, side)
        counts[length] = len(spans)
    return counts[3], counts[4]


def top_win_patterns(board: str, player: int, n: int = 3) -> list[str]:
    """Top `n` patterns this player is closest to winning with."""
    ranked: list[tuple[float, int, int, str]] = []
    for length, anchor, side in state.GOALS[player]:
        need = state.NEED[length]
        for p, spans in all_patterns(board, length, anchor, side):
            count = len(spans)
            if count <= 0:
                continue
            ranked.append((count / need, count, length, p))
    ranked.sort(reverse=True)
    return [p for _, _, _, p in ranked[:n]]


def winner_of(
    board: str, mover: int, *, mover_advantage: bool | None = None
) -> int | None:
    """Who won after mover's stone, if anyone.

    Contested patterns never create mutual wins on their own (a pattern claimable
    by both seats counts for neither). But if both seats independently satisfy
    their own win condition on the same move (via disjoint patterns), that is
    normally a simultaneous-win draw (`state.DRAW`). With mover advantage, the
    seat that just played is awarded the win instead.
    """
    adv = state.MOVER_ADVANTAGE if mover_advantage is None else mover_advantage
    mover_wins = player_wins(board, mover)
    other_p = state.other(mover)
    other_wins = player_wins(board, other_p)
    if mover_wins and other_wins:
        return mover if adv else state.DRAW
    if mover_wins:
        return mover
    if other_wins:
        return other_p
    return None
