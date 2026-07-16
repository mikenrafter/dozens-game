#!/usr/bin/env python3
"""Kissytape — local 2-player TUI run game."""

from __future__ import annotations

import argparse
import os
import random
import sys
import termios
import time
import tty
from dataclasses import dataclass

# Roles (win conditions). Seat order is configurable: P1 moves first, P2 second.
# Default order: O34-X43 then 34X-43O.
P1, P2 = 0, 1
ROLE_GOALS: dict[str, tuple[tuple[int, str, str], tuple[int, str, str]]] = {
    # start-anchored: 3× O**** or 4× X**
    "O34-X43": ((4, "O", "start"), (3, "X", "start")),
    # end-anchored: 3× ****X or 4× **O
    "34X-43O": ((4, "X", "end"), (3, "O", "end")),
}
ROLE_ALIASES = {
    "O34-X43": "O34-X43",
    "O": "O34-X43",
    "34O-43X": "O34-X43",
    "34X-43O": "34X-43O",
    "X": "34X-43O",
}
DEFAULT_ORDER = ("O34-X43", "34X-43O")
NAMES: tuple[str, str] = DEFAULT_ORDER
GOALS: tuple = (
    ROLE_GOALS[DEFAULT_ORDER[0]],
    ROLE_GOALS[DEFAULT_ORDER[1]],
)
SYMBOLS = ("X", "O")  # choice index 0 → X, 1 → O
NEED = {3: 4, 4: 3}  # run length -> identical non-overlapping copies to win
WIN_SCORE = 1_000_000
DEFAULT_BOT_VBOT_PAUSE_MS = 2000


def set_seat_roles(role_p1: str, role_p2: str) -> None:
    """Assign roles to turn-order seats (P1 first, P2 second)."""
    global NAMES, GOALS
    if role_p1 == role_p2:
        raise ValueError(f"both seats cannot be {role_p1}")
    if role_p1 not in ROLE_GOALS or role_p2 not in ROLE_GOALS:
        raise ValueError(f"unknown role(s): {role_p1}, {role_p2}")
    NAMES = (role_p1, role_p2)
    GOALS = (ROLE_GOALS[role_p1], ROLE_GOALS[role_p2])


def other_role(role: str) -> str:
    for name in ROLE_GOALS:
        if name != role:
            return name
    raise RuntimeError("no other role")


# Sample legend () [] {} <> → distinct run colors.
RUN_COLORS = (
    "\033[96m",  # cyan
    "\033[93m",  # yellow
    "\033[95m",  # magenta
    "\033[92m",  # green
)
RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
CLEAR = "\033[2J\033[H"
HIDE = "\033[?25l"
SHOW = "\033[?25h"

# Board grows left; thoughts then controls share fixed columns.
THOUGHT_COL = 28
CTRL_COL = 50


@dataclass
class BotSpec:
    role: str | None = None  # canonical role name, or None
    depth: int | None = None  # ply depth, or None → random 3..9


def random_depth() -> int:
    return random.randint(3, 9)


def other(player: int) -> int:
    return P2 if player == P1 else P1


def parse_bot_arg(raw: str | None) -> BotSpec:
    """Parse bot def [O34-X43|34X-43O|O|X][:depth] (either side may be omitted)."""
    if raw is None or raw == "":
        return BotSpec()

    text = raw.strip()
    if ":" in text:
        role_s, depth_s = text.split(":", 1)
    else:
        if text.isdigit():
            role_s, depth_s = "", text
        else:
            role_s, depth_s = text, ""

    role: str | None = None
    if role_s:
        key = role_s.upper()
        if key not in ROLE_ALIASES:
            raise ValueError(f"role must be O34-X43 or 34X-43O, got {role_s!r}")
        role = ROLE_ALIASES[key]

    depth: int | None = None
    if depth_s:
        depth = int(depth_s)
        if depth < 1:
            raise ValueError(f"depth must be >= 1, got {depth}")

    return BotSpec(role=role, depth=depth)


def resolve_p1_p2(
    p1_raw: str | None, p2_raw: str | None
) -> tuple[dict[int, int], int | None]:
    """Build bots/human from --p1/--p2. Omitted seat → human. Configures roles."""
    specs = (
        parse_bot_arg(p1_raw) if p1_raw is not None else None,
        parse_bot_arg(p2_raw) if p2_raw is not None else None,
    )
    roles: list[str | None] = [
        specs[0].role if specs[0] else None,
        specs[1].role if specs[1] else None,
    ]
    if roles[0] is None and roles[1] is None:
        roles = list(DEFAULT_ORDER)
    elif roles[0] is None:
        roles[0] = other_role(roles[1])  # type: ignore[arg-type]
    elif roles[1] is None:
        roles[1] = other_role(roles[0])
    set_seat_roles(roles[0], roles[1])  # type: ignore[arg-type]

    bots: dict[int, int] = {}
    if specs[0] is not None:
        bots[P1] = specs[0].depth if specs[0].depth is not None else random_depth()
    if specs[1] is not None:
        bots[P2] = specs[1].depth if specs[1].depth is not None else random_depth()
    human: int | None = other(next(iter(bots))) if len(bots) == 1 else None
    return bots, human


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


def all_patterns(
    board: str, length: int, anchor: str, side: str = "end"
) -> list[tuple[str, list[tuple[int, int]]]]:
    """Distinct patterns of `length` anchored on `side` ('start'|'end')."""
    out: list[tuple[str, list[tuple[int, int]]]] = []
    seen: set[str] = set()
    for i in range(max(0, len(board) - length + 1)):
        p = board[i : i + length]
        key = p[0] if side == "start" else p[-1]
        if key != anchor or p in seen:
            continue
        seen.add(p)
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


def top_win_patterns(board: str, player: int, n: int = 3) -> list[str]:
    """Top `n` patterns this player is closest to winning with."""
    ranked: list[tuple[float, int, int, str]] = []
    for length, anchor, side in GOALS[player]:
        need = NEED[length]
        for p, spans in all_patterns(board, length, anchor, side):
            count = len(spans)
            if count <= 0:
                continue
            ranked.append((count / need, count, length, p))
    ranked.sort(reverse=True)
    return [p for _, _, _, p in ranked[:n]]


def format_thoughts(board: str, player: int) -> str:
    pats = top_win_patterns(board, player, 3)
    if not pats:
        return ""
    return "(" + " ".join(pats) + ")"


def is_win(spans: list[tuple[int, int]], length: int) -> bool:
    return len(spans) >= NEED[length]


def player_wins(board: str, player: int) -> bool:
    for length, anchor, side in GOALS[player]:
        _, spans = best_pattern(board, length, anchor, side)
        if is_win(spans, length):
            return True
    return False


def run_counts(board: str, player: int) -> tuple[int, int]:
    """Best identical-run copy counts for this player's two goals (len3, len4)."""
    counts = {3: 0, 4: 0}
    for length, anchor, side in GOALS[player]:
        _, spans = best_pattern(board, length, anchor, side)
        counts[length] = len(spans)
    return counts[3], counts[4]


def evaluate(board: str, bot: int) -> int:
    """Higher is better for bot. Wins dominate; else prefer longer run sets."""
    opp = other(bot)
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


def winner_of(board: str, mover: int) -> int | None:
    """Who won after mover's stone, if anyone."""
    if player_wins(board, mover):
        return mover
    other_p = other(mover)
    if player_wins(board, other_p):
        return other_p
    return None


def bot_search(board: str, turn: int, bot: int, depth: int, ply: int) -> int:
    """Minimax for `bot`. Wins score WIN_SCORE - ply (shorter mates preferred)."""
    if player_wins(board, bot):
        return WIN_SCORE - ply
    opp = other(bot)
    if player_wins(board, opp):
        return -WIN_SCORE + ply  # later opponent wins are less bad
    if depth == 0:
        return evaluate(board, bot)

    maximizing = turn == bot
    best = -WIN_SCORE * 2 if maximizing else WIN_SCORE * 2
    for sym in SYMBOLS:
        nxt = board + sym
        val = bot_search(nxt, other(turn), bot, depth - 1, ply + 1)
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
    for i, sym in enumerate(SYMBOLS):
        nxt = board + sym
        if player_wins(nxt, bot):
            val = WIN_SCORE - 1  # mate in 1
        else:
            val = bot_search(nxt, other(bot), bot, depth - 1, ply=1)
        if val > best_val:
            best_val = val
            best_i = i
    return best_i


def seat_display_rows() -> list[tuple[int, str, int, int] | None]:
    """Rows for both seats: (player, symbol, length, choice_idx), blank between."""
    rows: list[tuple[int, str, int, int] | None] = []
    for player in (P1, P2):
        by_anchor = {anchor: (length, side) for length, anchor, side in GOALS[player]}
        for idx, sym in enumerate(SYMBOLS):
            length, _side = by_anchor[sym]
            rows.append((player, sym, length, idx))
        if player == P1:
            rows.append(None)
    return rows


def paint(board: str, spans: list[tuple[int, int]]) -> tuple[str, int]:
    """Board cells as-is; each successive run gets a different color."""
    if not board:
        return DIM + "·" + RESET, 1

    run_at = [-1] * len(board)
    for ri, (a, b) in enumerate(sorted(spans)):
        for i in range(a, b):
            run_at[i] = ri

    parts: list[str] = []
    i = 0
    while i < len(board):
        ri = run_at[i]
        j = i
        while j < len(board) and run_at[j] == ri:
            j += 1
        chunk = board[i:j]
        if ri >= 0:
            parts.append(RUN_COLORS[ri % len(RUN_COLORS)] + chunk + RESET)
        else:
            parts.append(chunk)
        i = j
    return "".join(parts), len(board)


def read_key() -> str:
    ch = sys.stdin.read(1)
    if ch == "\x1b":
        rest = sys.stdin.read(2)
        if rest == "[A":
            return "up"
        if rest == "[B":
            return "down"
        if rest == "[C":
            return "right"
        if rest == "[D":
            return "left"
        return "esc"
    if ch in ("\r", "\n"):
        return "enter"
    if ch in ("q", "Q", "\x03"):
        return "quit"
    return ch


def format_row(
    board: str,
    symbol: str,
    length: int,
    player: int,
    selected: bool,
    active: bool,
    bot_dots: str = "",
    thoughts: bool = False,
    label: str = "",
) -> str:
    future = board + symbol
    # Look up goal by lookahead symbol (anchor), not by length alone.
    length_g, anchor, side = next(
        g for g in GOALS[player] if g[1] == symbol
    )
    assert length_g == length
    _, spans = best_pattern(future, length_g, anchor, side)
    won = is_win(spans, length_g)
    display = board + symbol.lower()
    left, width = paint(display, spans)

    thought = format_thoughts(future, player) if thoughts else ""
    pad_thought = max(0, THOUGHT_COL - width)
    mid = (" " * pad_thought) + thought
    mid_vis = pad_thought + len(thought)
    pad_ctrl = max(0, CTRL_COL - (width + mid_vis))

    mark = f"[{symbol.lower()}]"
    win = "(win)" if won else "     "
    cursor = "[*]" if selected else "[ ]"
    dots = bot_dots.ljust(3) if bot_dots else ""
    controls = f"{mark}  {win}  {cursor}{dots}"
    if not active:
        controls = DIM + controls + RESET
    elif selected:
        controls = BOLD + controls + RESET
    name = f"  {label}" if label else ""
    return left + mid + (" " * pad_ctrl) + controls + name


def seat_label(
    player: int,
    bots: dict[int, int],
    human: int | None = None,
) -> str:
    """Persistent seat tag: 'bot-n : ROLE' or 'player : ROLE'."""
    role = NAMES[player]
    if player in bots:
        return f"bot-{bots[player]} : {role}"
    return f"player : {role}"


def seat_name(
    player: int,
    bots: dict[int, int],
    human: int | None = None,
) -> str:
    return seat_label(player, bots, human)


def render(
    board: str,
    turn: int,
    choice: int,
    winner: int | None,
    bots: dict[int, int],
    human: int | None = None,
    active_bot: int | None = None,
    bot_dots: str = "",
) -> str:
    # Dynamic rows from current seat roles (P1 first, P2 second).
    rows = seat_display_rows()
    thinking = bool(bot_dots)
    lines: list[str] = []
    for spec in rows:
        if spec is None:
            lines.append("")
            continue
        player, symbol, length, idx = spec
        selected = winner is None and turn == player and choice == idx
        active = winner is None and turn == player
        dots = bot_dots if (thinking and player == active_bot) else ""
        # Persistent seat label on both of this player's rows.
        label = seat_label(player, bots, human)
        lines.append(
            format_row(
                board,
                symbol,
                length,
                player,
                selected,
                active,
                dots,
                thoughts=(player in bots),
                label=label,
            )
        )

    if winner is None:
        who = seat_name(turn, bots, human)
        if thinking:
            status = f"{who} thinking…"
        elif turn in bots:
            status = f"{who}'s turn"
        else:
            status = f"{who}'s turn — ↑/↓ select, enter play, q quit"
    else:
        who = seat_name(winner, bots, human)
        status = BOLD + f"{who} wins!" + RESET + "  (enter/q to exit)"
    lines.append("")
    lines.append(status)
    return CLEAR + HIDE + "\r\n".join(lines) + "\r\n"


def apply_move(
    board: list[str], turn: int, choice: int
) -> tuple[int, int | None]:
    """Append the chosen symbol. Returns (next_turn, winner_or_None)."""
    board.append(SYMBOLS[choice])
    state = "".join(board)
    w = winner_of(state, turn)
    if w is not None:
        return turn, w
    return other(turn), None


def run_bot_turn(
    board: list[str],
    turn: int,
    winner: int | None,
    bots: dict[int, int],
    human: int | None,
    animate: bool = True,
) -> tuple[int, int | None, int]:
    """Apply one bot move (optionally animated). Returns (next_turn, winner, choice)."""
    depth = bots[turn]
    real = bot_choose("".join(board), turn, depth)
    if animate:
        fake = 1 - real
        for n, shown in ((1, fake), (2, real), (3, real)):
            sys.stdout.write(
                render(
                    "".join(board),
                    turn,
                    shown,
                    winner,
                    bots,
                    human,
                    active_bot=turn,
                    bot_dots="." * n,
                )
            )
            sys.stdout.flush()
            time.sleep(random.uniform(0.2, 0.6))
    nturn, nwinner = apply_move(board, turn, real)
    return nturn, nwinner, real


def play_instant(bots: dict[int, int], max_moves: int = 10_000) -> tuple[str, int]:
    """Play bot vs bot with no UI/delays. Returns (board, winner)."""
    board: list[str] = []
    turn = P1
    for _ in range(max_moves):
        choice = bot_choose("".join(board), turn, bots[turn])
        turn, winner = apply_move(board, turn, choice)
        if winner is not None:
            return "".join(board), winner
    raise RuntimeError("game exceeded max moves without a winner")


def play(
    bots: dict[int, int],
    human: int | None = None,
    pause_ms: int = 0,
) -> None:
    board: list[str] = []
    turn = P1
    choice = 0
    winner: int | None = None
    bot_vbot = human is None and len(bots) == 2

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while True:
            if winner is None and turn in bots:
                turn, winner, _ = run_bot_turn(
                    board, turn, winner, bots, human, animate=True
                )
                choice = 0
                if bot_vbot and winner is None and pause_ms > 0:
                    time.sleep(pause_ms / 1000.0)
                continue

            sys.stdout.write(
                render("".join(board), turn, choice, winner, bots, human)
            )
            sys.stdout.flush()
            key = read_key()
            if key == "quit":
                break
            if winner is not None:
                if key == "enter":
                    break
                continue
            if key in ("up", "left"):
                choice = 0
            elif key in ("down", "right"):
                choice = 1
            elif key == "enter":
                turn, winner = apply_move(board, turn, choice)
                choice = 0
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write(SHOW + RESET + "\r\n")
        sys.stdout.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="Kissytape — run-building TUI")
    bot_meta = "[O34-X43|34X-43O][:depth]"
    parser.add_argument(
        "--p1",
        metavar=bot_meta,
        help="first-to-move bot def [ROLE][:depth]; ROLE selects who sits here",
    )
    parser.add_argument(
        "--p2",
        metavar=bot_meta,
        help="second-to-move bot def [ROLE][:depth]; ROLE selects who sits here",
    )
    parser.add_argument(
        "--pause",
        type=int,
        default=DEFAULT_BOT_VBOT_PAUSE_MS,
        metavar="MS",
        help=f"pause between moves in bot vs bot (default {DEFAULT_BOT_VBOT_PAUSE_MS} ms)",
    )
    parser.add_argument(
        "--instant",
        action="store_true",
        help="bot vs bot with no delays; print final sequence and winner",
    )
    args = parser.parse_args()

    bots: dict[int, int] = {}
    human: int | None = None
    pause_ms = 0

    if args.p1 is not None or args.p2 is not None:
        try:
            bots, human = resolve_p1_p2(args.p1, args.p2)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            sys.exit(1)
        if len(bots) == 2:
            pause_ms = args.pause

    if args.instant:
        if len(bots) != 2:
            print("error: --instant requires --p1 and --p2 bot definitions", file=sys.stderr)
            sys.exit(1)
        seq, winner = play_instant(bots)
        print(seq)
        print(f"{seat_label(winner, bots)} wins")
        return

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("kissytape needs a terminal", file=sys.stderr)
        sys.exit(1)
    try:
        cols = os.get_terminal_size().columns
        if cols < CTRL_COL + 28:
            print(f"warning: terminal is narrow ({cols} cols)", file=sys.stderr)
    except OSError:
        pass

    if len(bots) == 1:
        bp = next(iter(bots))
        print(
            f"bot is {seat_name(bp, bots)}; "
            f"you are {seat_name(human, bots, human)}",
            file=sys.stderr,
        )
    elif len(bots) == 2:
        for p in (P1, P2):
            print(f"  {seat_name(p, bots)}", file=sys.stderr)

    play(bots=bots, human=human, pause_ms=pause_ms)


if __name__ == "__main__":
    main()
