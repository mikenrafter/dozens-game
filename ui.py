"""Terminal UI: rendering, input, and interactive play loop."""

from __future__ import annotations

import random
import sys
import termios
import time
import tty

import state
from bots import bot_choose
from win import best_pattern, is_win, top_win_patterns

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

THOUGHT_COL = 28
CTRL_COL = 50


def seat_display_rows() -> list[tuple[int, str, int, int] | None]:
    """Rows for both seats: (player, symbol, length, choice_idx), blank between."""
    rows: list[tuple[int, str, int, int] | None] = []
    for player in (state.P1, state.P2):
        by_anchor = {
            anchor: (length, side) for length, anchor, side in state.GOALS[player]
        }
        for idx, sym in enumerate(state.SYMBOLS):
            length, _side = by_anchor[sym]
            rows.append((player, sym, length, idx))
        if player == state.P1:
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


def format_thoughts(board: str, player: int) -> str:
    pats = top_win_patterns(board, player, 3)
    if not pats:
        return ""
    return "(" + " ".join(pats) + ")"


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
    length_g, anchor, side = next(g for g in state.GOALS[player] if g[1] == symbol)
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
    role = state.NAMES[player]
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
    nturn, nwinner = state.apply_move(board, turn, real)
    return nturn, nwinner, real


def play(
    bots: dict[int, int],
    human: int | None = None,
    pause_ms: int = 0,
) -> None:
    board: list[str] = []
    turn = state.P1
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
                turn, winner = state.apply_move(board, turn, choice)
                choice = 0
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write(SHOW + RESET + "\r\n")
        sys.stdout.flush()
