"""Terminal UI: rendering, input, and interactive play loop."""

from __future__ import annotations

import random
import re
import select
import sys
import termios
import threading
import time
import tty

import state
from bots import bot_choose
from sequences import distance_to_win, pattern_census
from win import best_pattern, occurrences, player_wins, top_win_patterns, winner_of

# Run highlight colors (fg); backgrounds get a light blend toward these.
RUN_RGB: tuple[tuple[int, int, int], ...] = (
    (130, 210, 220),  # water / sky
    (210, 185, 95),   # sand trap
    (200, 150, 200),  # flag accent
    (115, 175, 125),  # fairway (muted, not lime)
)
RUN_TINT = 0.16  # how much run color bleeds into stone bg

# Golf palette: per-player fairway + matching panel fills.
TERMINAL_BASELINE_RGB = (24, 24, 24)
_FAIRWAY_P1_RGB = (82, 74, 58)   # sand fairway base
_FAIRWAY_P2_RGB = (46, 72, 48)   # green fairway base
FAIRWAY_MUTE = 0.3                # blend toward baseline before use
BOX_P1_FG_RGB = (238, 234, 222)  # light warm text on muted sand panel
BOX_P2_FG_RGB = (245, 242, 235)  # light text on muted green panel
STONE_FG_RGB = (228, 224, 214)   # warm off-white on tape stones

# Set after _blend below: STONE_P1_BG_RGB, STONE_P2_BG_RGB

TAPE_BASE = 40
TAPE_GAP = 6  # stripe pad + 1 box column before controls (>5 striped cols)
TAPE_EXPAND_STEP = 5
TAPE_EXPAND_MARGIN = 5  # expand when display reaches slots − this
CONTROLS_WIDTH = 22  # "[x] (win) [*] ..." reserve
MIN_TERMINAL_COLS = TAPE_BASE + TAPE_GAP + CONTROLS_WIDTH + 4

RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
CLEAR = "\033[2J\033[H"
HIDE = "\033[?25l"
SHOW = "\033[?25h"

# Census truecolor on each player's muted panel background.
_CENSUS_ON_P1: dict[str, tuple[int, int, int]] = {
    "green": (95, 205, 105),
    "yellow": (255, 215, 75),
    "red": (255, 115, 95),
    "gray": (178, 172, 158),
}
_CENSUS_ON_P2: dict[str, tuple[int, int, int]] = {
    "green": (155, 255, 168),
    "yellow": (255, 236, 132),
    "red": (255, 148, 138),
    "gray": (178, 198, 182),
}

CENSUS_COLS = 4  # patterns per row in the census grid
CENSUS_CELL_WIDTH = 6  # visible chars per cell
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_WILD = "\u22c5"  # ⋅ dot operator


def _rgb_fg(r: int, g: int, b: int) -> str:
    return f"\033[38;2;{r};{g};{b}m"


def _rgb_bg(r: int, g: int, b: int) -> str:
    return f"\033[48;2;{r};{g};{b}m"


def _blend(
    base: tuple[int, int, int], tint: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return tuple(
        int(base[i] + (tint[i] - base[i]) * factor) for i in range(3)  # type: ignore[misc]
    )


def _muted_fairway(color: tuple[int, int, int]) -> tuple[int, int, int]:
    return _blend(TERMINAL_BASELINE_RGB, color, 1.0 - FAIRWAY_MUTE)


STONE_P1_BG_RGB = _muted_fairway(_FAIRWAY_P1_RGB)
STONE_P2_BG_RGB = _muted_fairway(_FAIRWAY_P2_RGB)


def _player_box_bg(player: int) -> tuple[int, int, int]:
    return STONE_P1_BG_RGB if player == state.P1 else STONE_P2_BG_RGB


def _player_box_fg(player: int) -> tuple[int, int, int]:
    return BOX_P1_FG_RGB if player == state.P1 else BOX_P2_FG_RGB


def _player_box_edge_bg(player: int) -> tuple[int, int, int]:
    return _blend(TERMINAL_BASELINE_RGB, _player_box_bg(player), 0.5)


def _box_style(player: int) -> str:
    return _rgb_bg(*_player_box_bg(player)) + _rgb_fg(*_player_box_fg(player))


def _box_edge_style(player: int) -> str:
    return _rgb_bg(*_player_box_edge_bg(player)) + _rgb_fg(*_player_box_fg(player))


def _box_dim_style(player: int) -> str:
    fg = _player_box_fg(player)
    dim_fg = tuple(int(c * 0.68) for c in fg)  # type: ignore[assignment]
    return _rgb_bg(*_player_box_bg(player)) + _rgb_fg(*dim_fg)


def _stone_bg_rgb(index: int) -> tuple[int, int, int]:
    return STONE_P1_BG_RGB if index % 2 == 0 else STONE_P2_BG_RGB


def _run_fg_rgb(run_ri: int) -> tuple[int, int, int]:
    r, g, b = RUN_RGB[run_ri % len(RUN_RGB)]
    return (min(255, r + 36), min(255, g + 36), min(255, b + 36))


def _box_fill(count: int, player: int) -> str:
    if count <= 0:
        return ""
    return _box_style(player) + (" " * count)


def _pad_line_box(line: str, width: int, player: int) -> str:
    pad = width - visible_width(line)
    if pad > 0:
        return line + _box_fill(pad, player)
    return line


def _finish_box_line(line: str, width: int, player: int) -> str:
    return _pad_line_box(line, width, player) + RESET


def _format_stone(
    ch: str,
    index: int,
    run_ri: int | None = None,
    *,
    dim: bool = False,
) -> str:
    bg = _stone_bg_rgb(index)
    if run_ri is not None:
        tint = RUN_RGB[run_ri % len(RUN_RGB)]
        bg = _blend(bg, tint, RUN_TINT)
        fg = _run_fg_rgb(run_ri)
    elif dim:
        fg = tuple(int(c * 0.58) for c in STONE_FG_RGB)  # type: ignore[assignment]
    else:
        fg = STONE_FG_RGB
    style = _rgb_bg(*bg) + _rgb_fg(*fg)
    if not dim and ch.upper() in state.SYMBOLS:
        style = BOLD + style
    return style + ch


def _format_empty_slot(index: int) -> str:
    bg = _stone_bg_rgb(index)
    fg = tuple(int(c * 0.32) for c in STONE_FG_RGB)  # type: ignore[assignment]
    return _rgb_bg(*bg) + _rgb_fg(*fg) + " "


def tape_slots_for(display_len: int) -> int:
    """Minimum tape width; grows by 5 once display fills within 5 of the edge."""
    slots = TAPE_BASE
    while display_len >= slots - TAPE_EXPAND_MARGIN:
        slots += TAPE_EXPAND_STEP
    return slots


def ctrl_col_for(tape_slots: int) -> int:
    return tape_slots + TAPE_GAP


def stripe_width_for(tape_slots: int) -> int:
    """Alternating fairway cells end one column before [x]/[o]."""
    return ctrl_col_for(tape_slots) - 1


def seat_display_rows() -> list[tuple[int, int, str, int] | None]:
    """Rows for both seats: (player, goal_length, symbol, choice_idx), blank between."""
    rows: list[tuple[int, int, str, int] | None] = []
    for player in (state.P1, state.P2):
        rows.append((player, 3, state.SYMBOLS[0], 0))
        rows.append((player, 4, state.SYMBOLS[1], 1))
        if player == state.P1:
            rows.append(None)
    return rows


def paint_tape(
    display: str,
    spans: list[tuple[int, int]],
    tape_slots: int,
) -> str:
    """Fixed-width tape with per-mover stripes and light run tinting."""
    run_at = [-1] * len(display)
    for ri, (a, b) in enumerate(sorted(spans)):
        for i in range(a, min(b, len(display))):
            run_at[i] = ri

    parts: list[str] = []
    for i in range(tape_slots):
        if i < len(display):
            ch = display[i]
            parts.append(
                _format_stone(
                    ch,
                    i,
                    run_at[i] if run_at[i] >= 0 else None,
                    dim=ch.islower(),
                )
            )
        else:
            parts.append(_format_empty_slot(i))
    return "".join(parts)


def paint(board: str, spans: list[tuple[int, int]], tape_slots: int) -> str:
    """Tape for the current board only (no lookahead), fixed width."""
    return paint_tape(board, spans, tape_slots)


def _decode_key(ch: str) -> str:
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
    if ch in ("\x7f", "\b"):
        return "backspace"
    return ch


def poll_key(timeout: float = 0.0) -> str | None:
    """Timed stdin poll; None when no key is ready."""
    ready, _, _ = select.select([sys.stdin], [], [], timeout)
    if not ready:
        return None
    return _decode_key(sys.stdin.read(1))


def interruptible_sleep(seconds: float) -> bool:
    """Sleep while polling for quit. Returns True if q was pressed."""
    end = time.monotonic() + seconds
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            return False
        if poll_key(min(remaining, 0.05)) == "quit":
            return True


def read_key() -> str:
    key = poll_key(None)
    assert key is not None
    return key


def visible_width(text: str) -> int:
    return len(_ANSI_RE.sub("", text))


def pad_visible(text: str, width: int) -> str:
    pad = width - visible_width(text)
    if pad <= 0:
        return text
    return text + (" " * pad)


def seat_short_name(player: int, bots: dict[int, int]) -> str:
    if player in bots:
        return f"bot-{bots[player]}"
    return f"player {player + 1}"


def seat_label(player: int, bots: dict[int, int], human: int | None = None) -> str:
    """Persistent seat tag: 'bot-n : goals' or 'player : goals'."""
    role = state.format_role_goals(state.NAMES[player])
    if player in bots:
        return f"bot-{bots[player]} : {role}"
    return f"player : {role}"


def seat_name(
    player: int,
    bots: dict[int, int],
    human: int | None = None,
) -> str:
    return seat_label(player, bots, human)


def census_fg_rgb(distance: int, player: int) -> tuple[int, int, int]:
    """Distance-to-win color tuned for each player's panel background."""
    palette = _CENSUS_ON_P1 if player == state.P1 else _CENSUS_ON_P2
    if distance <= 1:
        return palette["green"]
    if distance == 2:
        return palette["yellow"]
    if distance == 3:
        return palette["red"]
    return palette["gray"]


def goal_for_length(player: int, length: int) -> tuple[int, str, str]:
    return next(goal for goal in state.GOALS[player] if goal[0] == length)


def current_result_tag(board: str, future: str, player: int) -> str:
    other = state.other(player)
    if player_wins(board, player) and player_wins(board, other):
        return "(tie)"
    if player_wins(board, player):
        return "(won)"
    future_result = winner_of(future, player)
    if future_result == state.DRAW:
        return "(tie)"
    if future_result == player:
        return "(win)"
    return "     "


def selectable_patterns(entries: list[tuple[str, int]]) -> list[str]:
    return [pattern for pattern, count in entries if count > 0 and pattern not in state.IGNORED_PATTERNS]


def selected_pattern(
    entries: list[tuple[str, int]], view_index: int
) -> str | None:
    patterns = selectable_patterns(entries)
    if not patterns or view_index <= 0:
        return None
    return patterns[(view_index - 1) % len(patterns)]


def goal_summary(player: int, length: int) -> str:
    _length, anchor, side = goal_for_length(player, length)
    return state.format_goal(_length, anchor, side)


def label_summaries(player: int) -> tuple[str, str]:
    return goal_summary(player, 3), goal_summary(player, 4)


def format_row(
    board: str,
    player: int,
    length: int,
    symbol: str,
    selected: bool,
    active: bool,
    view_index: int,
    tape_slots: int,
    inner_width: int,
    bot_dots: str = "",
) -> str:
    future = board + symbol
    _goal_len, anchor, side = goal_for_length(player, length)
    entries = next(items for plen, _a, _s, items in pattern_census(board, player) if plen == length)
    manual_pattern = selected_pattern(entries, view_index)
    best_p, best_spans = best_pattern(future, length, anchor, side)
    chosen_pattern = manual_pattern or best_p
    spans = occurrences(future, chosen_pattern) if chosen_pattern else best_spans
    display = board + symbol.lower()
    stripe_w = stripe_width_for(tape_slots)
    seq = paint_tape(display, spans, stripe_w)

    mark = f"[{symbol.lower()}]"
    result_tag = current_result_tag(board, future, player)
    cursor = "[*]" if selected else "[ ]"
    dots = bot_dots.ljust(3) if bot_dots else "   "
    controls_text = f"{mark} {result_tag} {cursor} {dots}"
    if not active:
        controls = _box_dim_style(player) + controls_text
    elif selected:
        controls = _box_style(player) + BOLD + controls_text
    else:
        controls = _box_style(player) + controls_text
    controls += _box_fill(CONTROLS_WIDTH - visible_width(controls_text), player)

    line = seq + _box_fill(1, player) + controls
    return _finish_box_line(line, inner_width, player)


def format_spacer_row(tape_slots: int, inner_width: int, player: int) -> str:
    """Fairway stripe row between sequence rows and census (no controls)."""
    stripe_w = stripe_width_for(tape_slots)
    seq = paint_tape("", [], stripe_w)
    line = seq + _box_fill(1, player)
    return _finish_box_line(line, inner_width, player)


def census_cell_text(pattern: str, count_text: str, length: int, side: str) -> str:
    """Fixed-width visible census cell (6 chars)."""
    if length == 3:
        if side == "start":
            return f"{pattern}  {count_text}"
        return f" {pattern} {count_text}"
    return f"{pattern} {count_text}"


def format_census_cell(
    pattern: str,
    count: int,
    length: int,
    side: str,
    player: int,
    *,
    bolded: bool = False,
    highlighted: bool = False,
) -> str:
    """One colored `PATTERN count` cell, fixed width for grid alignment.

    `bolded` — bot thinking marks (top patterns). Independent of whose turn.
    `highlighted` — user ←/→ focus; shaded bg between census fg and panel bg.
    """
    ignored = pattern in state.IGNORED_PATTERNS
    count_text = "-" if ignored or count <= 0 else str(count)
    if ignored or count <= 0:
        fg = _CENSUS_ON_P1["gray"] if player == state.P1 else _CENSUS_ON_P2["gray"]
    else:
        dist = distance_to_win(length, count)
        if length == 4 and dist >= 3:
            fg = _CENSUS_ON_P1["gray"] if player == state.P1 else _CENSUS_ON_P2["gray"]
        else:
            fg = census_fg_rgb(dist, player)
    text = census_cell_text(pattern, count_text, length, side)
    style = ""
    if highlighted:
        bg = _blend(_player_box_bg(player), fg, 0.5)
        style += _rgb_bg(*bg)
    if bolded:
        style += BOLD
    return style + _rgb_fg(*fg) + text + RESET


def format_census_grid(
    entries: list[tuple[str, int]],
    length: int,
    side: str,
    inner_width: int,
    player: int,
    bolded: set[str] | None = None,
    highlighted: set[str] | None = None,
    cols: int = CENSUS_COLS,
) -> list[str]:
    """Wrap (pattern, count) entries into aligned multi-column rows."""
    bolded = bolded or set()
    highlighted = highlighted or set()
    box = _box_style(player)
    lines: list[str] = []
    for i in range(0, len(entries), cols):
        chunk = entries[i : i + cols]
        cells = [
            format_census_cell(
                p,
                c,
                length,
                side,
                player,
                bolded=p in bolded,
                highlighted=p in highlighted,
            )
            for p, c in chunk
        ]
        line = box + (RESET + box + "  ").join(cells)
        lines.append(_finish_box_line(line, inner_width, player))
    return lines


def format_player_census(
    board: str,
    player: int,
    inner_width: int,
    bolded: set[str] | None = None,
    highlighted: set[str] | None = None,
) -> list[str]:
    """Len3/len4 census grids for one seat."""
    lines: list[str] = []
    for length, _anchor, side, entries in pattern_census(board, player):
        lines.extend(
            format_census_grid(
                entries,
                length,
                side,
                inner_width,
                player,
                bolded=bolded,
                highlighted=highlighted,
            )
        )
    return lines


def max_view_index(board: str, player: int | None = None) -> int:
    """Highest ←/→ index. With `player` omitted, use the max across both seats."""
    if player is None:
        return max(max_view_index(board, state.P1), max_view_index(board, state.P2))
    counts: list[int] = []
    for length, _anchor, _side, entries in pattern_census(board, player):
        counts.append(len(selectable_patterns(entries)))
    return max(counts, default=0)


def status_line(
    turn: int,
    winner: int | None,
    bots: dict[int, int],
    thinking: bool,
) -> str:
    who = seat_short_name(turn, bots)
    if winner is None:
        if thinking:
            return f"{who} thinking"
        return f"{who}'s turn"
    if winner == state.DRAW:
        p1 = seat_short_name(state.P1, bots)
        p2 = seat_short_name(state.P2, bots)
        return BOLD + f"{p1} DREW with {p2}" + RESET + "  enter setup, q quit"
    return BOLD + f"{seat_short_name(winner, bots)} won" + RESET + "  enter setup, q quit"


def control_lines(
    turn: int,
    winner: int | None,
    bots: dict[int, int],
    thinking: bool,
) -> list[str]:
    status = status_line(turn, winner, bots, thinking)
    if winner is not None:
        return [
            status,
            "  enter            return to setup",
            "  q                quit",
        ]
    if turn in bots:
        if thinking:
            return [status, "  q                quit"]
        return [status]
    return [
        status,
        "  ↑/↓              select X or O",
        "  ←/→              cycle runs (both players)",
        "  enter            play selected stone",
        "  q                quit",
    ]


def format_player_header(
    player: int, bots: dict[int, int], inner_width: int, human: int | None = None
) -> str:
    three_desc, four_desc = label_summaries(player)
    text = f"{seat_short_name(player, bots)} : {three_desc} {four_desc}"
    return _finish_box_line(_box_style(player) + text, inner_width, player)


def section_inner_width(
    board: str,
    player: int,
    bots: dict[int, int],
    human: int | None,
) -> tuple[int, int]:
    """Return (tape_slots, inner_width) for one player panel."""
    display_len = len(board) + 1
    tape_slots = tape_slots_for(display_len)
    row_w = ctrl_col_for(tape_slots) + CONTROLS_WIDTH
    header_w = visible_width(
        f"{seat_short_name(player, bots)} : {label_summaries(player)[0]} {label_summaries(player)[1]}"
    )
    census_w = 0
    for length, _anchor, side, entries in pattern_census(board, player):
        for i in range(0, len(entries), CENSUS_COLS):
            chunk = entries[i : i + CENSUS_COLS]
            cells = [
                census_cell_text(
                    p,
                    "-" if p in state.IGNORED_PATTERNS or c <= 0 else str(c),
                    length,
                    side,
                )
                for p, c in chunk
            ]
            census_w = max(census_w, len("  ".join(cells)))
    return tape_slots, max(row_w, header_w, census_w)


def _box_row_inner(line: str, width: int, player: int) -> str:
    """Pad a panel row; keep box bg on trailing fill after any RESET."""
    pad = width - visible_width(line)
    if pad > 0:
        return line + _box_fill(pad, player)
    return line


def box_lines(lines: list[str], player: int) -> list[str]:
    width = max((visible_width(line) for line in lines), default=0)
    rule = "─" * (width + 2)
    edge = _box_edge_style(player)
    inner = _box_style(player)
    top = edge + "┌" + rule + "┐" + RESET
    body = [
        edge
        + "│"
        + inner
        + " "
        + _box_row_inner(line, width, player)
        + inner
        + " "
        + edge
        + "│"
        + RESET
        for line in lines
    ]
    bottom = edge + "└" + rule + "┘" + RESET
    return [top, *body, bottom]


def render(
    board: str,
    turn: int,
    choice: int,
    winner: int | None,
    bots: dict[int, int],
    human: int | None = None,
    active_bot: int | None = None,
    bot_dots: str = "",
    view_index: int = 0,
) -> str:
    thinking = bool(bot_dots)
    lines: list[str] = []
    for player in (state.P1, state.P2):
        # Bot thinking marks stay bold on every bot seat, regardless of turn.
        bolded = set(top_win_patterns(board, player, 3)) if player in bots else set()
        # User ←/→ focus shades both players' matching census cells.
        highlighted: set[str] = set()
        if winner is None and view_index > 0:
            for length, _anchor, _side, entries in pattern_census(board, player):
                picked = selected_pattern(entries, view_index)
                if picked is not None:
                    highlighted.add(picked)
        tape_slots, inner_width = section_inner_width(board, player, bots, human)
        section_lines = [format_player_header(player, bots, inner_width, human)]
        active = winner is None and turn == player
        active_view = view_index if winner is None else 0
        row_specs = ((3, state.SYMBOLS[0], 0), (4, state.SYMBOLS[1], 1))
        for row_n, (length, symbol, idx) in enumerate(row_specs):
            selected = active and choice == idx
            dots = bot_dots if (thinking and player == active_bot and row_n == 0) else ""
            section_lines.append(
                format_row(
                    board,
                    player,
                    length,
                    symbol,
                    selected,
                    active,
                    view_index=active_view,
                    tape_slots=tape_slots,
                    inner_width=inner_width,
                    bot_dots=dots,
                )
            )
        section_lines.append(format_spacer_row(tape_slots, inner_width, player))
        section_lines.extend(
            format_player_census(
                board,
                player,
                inner_width,
                bolded=bolded,
                highlighted=highlighted,
            )
        )
        lines.extend(box_lines(section_lines, player))

    lines.append("")
    lines.extend(control_lines(turn, winner, bots, thinking))

    return CLEAR + HIDE + "\r\n".join(" " + line for line in lines) + "\r\n"


def run_bot_turn(
    board: list[str],
    turn: int,
    winner: int | None,
    bots: dict[int, int],
    human: int | None,
    animate: bool = True,
    rare_draws: bool = False,
) -> tuple[int, int | None, int] | None:
    """Apply one bot move (optionally animated). None if the user quit."""
    depth = bots[turn]
    board_s = "".join(board)

    def show_thinking(dots: str, choice: int) -> None:
        sys.stdout.write(
            render(
                board_s,
                turn,
                choice,
                winner,
                bots,
                human,
                active_bot=turn,
                bot_dots=dots,
                view_index=0,
            )
        )
        sys.stdout.flush()

    if animate:
        show_thinking(".", 0)

    choice_result: list[int] = []
    error: list[BaseException] = []

    def compute() -> None:
        try:
            choice_result.append(bot_choose(board_s, turn, depth))
        except BaseException as exc:
            error.append(exc)

    thread = threading.Thread(target=compute, daemon=True)
    thread.start()
    dot_n = 1
    while thread.is_alive():
        if poll_key(0.05) == "quit":
            return None
        if animate:
            show_thinking("." * dot_n, 0)
            dot_n = 1 if dot_n >= 3 else dot_n + 1

    if error:
        raise error[0]
    real = choice_result[0]

    if animate:
        fake = 1 - real
        for n, shown in ((1, fake), (2, real), (3, real)):
            show_thinking("." * n, shown)
            if interruptible_sleep(random.uniform(0.2, 0.6)):
                return None

    nturn, nwinner = state.apply_move(board, turn, real, rare_draws=rare_draws)
    return nturn, nwinner, real


def new_game(start_with: list[str] | None = None) -> tuple[list[str], int, int, int, int | None]:
    state.IGNORED_PATTERNS.clear()
    if start_with:
        board, turn, winner = state.game_from_prefix(start_with)
        return board, turn, 0, 0, winner
    return [], state.P1, 0, 0, None


_REMATCH_DEPTHS = tuple(range(1, 10))


def play(
    initial_setup: "GameSetup | None" = None,
    pause_ms: int = 0,
) -> None:
    """Run games via the setup menu until the user quits."""
    from setup_menu import GameSetup, prompt_game_setup, setup_to_bots

    setup: GameSetup | None = initial_setup
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while True:
            setup = prompt_game_setup(setup)
            if setup is None:
                break

            # Resolve ? stones once per game so rematches can reshuffle.
            prefix: list[str] = []
            for ch in setup.start_with:
                if ch == "?":
                    prefix.append(random.choice(state.SYMBOLS))
                else:
                    prefix.append(ch)

            state.set_seat_roles(setup.role_p1, setup.role_p2)
            bots, human = setup_to_bots(setup)
            rare_draws = setup.rare_draws
            bot_vbot = human is None and len(bots) == 2

            board, turn, choice, view_index, winner = new_game(prefix or None)

            while True:
                if winner is None and turn in bots:
                    result = run_bot_turn(
                        board,
                        turn,
                        winner,
                        bots,
                        human,
                        animate=True,
                        rare_draws=rare_draws,
                    )
                    if result is None:
                        return
                    turn, winner, _ = result
                    choice = 0
                    if bot_vbot and winner is None and pause_ms > 0:
                        if interruptible_sleep(pause_ms / 1000.0):
                            return
                    continue

                sys.stdout.write(
                    render(
                        "".join(board),
                        turn,
                        choice,
                        winner,
                        bots,
                        human,
                        view_index=view_index,
                    )
                )
                sys.stdout.flush()
                key = read_key()
                if key == "quit":
                    return
                if winner is not None:
                    if key == "enter":
                        break  # back to setup menu
                    continue
                if key == "up":
                    choice = 0
                elif key == "down":
                    choice = 1
                elif key == "left":
                    view_index = max(0, view_index - 1)
                elif key == "right":
                    view_index = min(
                        max_view_index("".join(board)), view_index + 1
                    )
                elif key == "enter":
                    # Only humans play stones; bots are handled above.
                    if turn in bots:
                        continue
                    turn, winner = state.apply_move(
                        board, turn, choice, rare_draws=rare_draws
                    )
                    choice = 0
                    view_index = 0
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write(SHOW + RESET + "\r\n")
        sys.stdout.flush()
