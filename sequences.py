"""Enumerate and count winning-pattern families for the census UI.

Binary convention over free cells: O=0, X=1, counting upward with the
leftmost free cell as MSB. Anchor cell stays fixed (start- or end-side).
Example start-O len3: OOO, OOX, OXO, OXX.
"""

from __future__ import annotations

import state
from win import is_contested, occurrences

# Free-cell bit → stone (O=0, X=1).
_BIT_STONE = ("O", "X")


def enumerate_family(length: int, anchor: str, side: str) -> list[str]:
    """All length-`length` patterns for this anchor/side, binary counting order."""
    free = length - 1
    n = 1 << free
    out: list[str] = []
    for i in range(n):
        cells = [_BIT_STONE[(i >> (free - 1 - k)) & 1] for k in range(free)]
        if side == "start":
            out.append(anchor + "".join(cells))
        else:
            out.append("".join(cells) + anchor)
    return out


def family_census(
    board: str, length: int, anchor: str, side: str
) -> list[tuple[str, int]]:
    """(pattern, countable non-overlapping count) for one goal family.

    Contested patterns (also claimable by the opponent) count as 0.
    """
    out: list[tuple[str, int]] = []
    for p in enumerate_family(length, anchor, side):
        if is_contested(p) or p in state.IGNORED_PATTERNS:
            out.append((p, 0))
        else:
            out.append((p, len(occurrences(board, p))))
    return out


def pattern_census(
    board: str, player: int
) -> list[tuple[int, str, str, list[tuple[str, int]]]]:
    """Per-goal census for `player`, ordered by pattern length ascending.

    Each entry: (length, anchor, side, [(pattern, count), ...]).
    """
    goals = sorted(state.GOALS[player], key=lambda g: g[0])
    return [
        (length, anchor, side, family_census(board, length, anchor, side))
        for length, anchor, side in goals
    ]


def distance_to_win(length: int, count: int) -> int:
    """Copies still needed; 0 when already at/above NEED[length]."""
    return max(0, state.NEED[length] - count)
