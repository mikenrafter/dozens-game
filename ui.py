"""Terminal UI: rendering, input, and interactive play loop."""

from __future__ import annotations

import hashlib
import random
import re
import select
import sys
import termios
import threading
import time
import tty
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from net import NetSession

import state
import theme
from bots import bot_choose
from sequences import distance_to_win, pattern_census
from win import (
    best_pattern,
    is_contested,
    occurrences,
    player_wins,
    top_win_patterns,
    winner_of,
)

RUN_TINT = 0.16  # how much run color bleeds into stone bg

# Re-export baseline sizing constants (theme-independent).
TERMINAL_BASELINE_RGB = theme.TERMINAL_BASELINE_RGB
FAIRWAY_MUTE = theme.FAIRWAY_MUTE

TAPE_BASE = 40
TAPE_GAP = 6  # stripe pad + 1 box column before controls (>5 striped cols)
TAPE_EXPAND_STEP = 5
TAPE_EXPAND_MARGIN = 5  # expand when display reaches slots − this
CONTROLS_WIDTH = 24  # "[x] (smooch) [*] ..." reserve (fits golf + kissy tags)
MIN_TERMINAL_COLS = TAPE_BASE + TAPE_GAP + CONTROLS_WIDTH + 4

# Puzzle finish-zone checkerboard and survive marker (~30% softened toward mid-gray).
def _soften_finish_rgb(
    rgb: tuple[int, int, int], *, amount: float = 0.3, mid: int = 128
) -> tuple[int, int, int]:
    """Pull finish-zone colors toward mid-gray (dimmer / less stark)."""
    return tuple(int(round(c + (mid - c) * amount)) for c in rgb)


CHECKER_BLACK = _soften_finish_rgb((18, 18, 18))
CHECKER_WHITE = _soften_finish_rgb((236, 236, 236))
SURVIVE_GRAY = _soften_finish_rgb((118, 118, 118))
SURVIVE_WHITE = _soften_finish_rgb((220, 220, 220))

RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
STRIKE = "\033[9m"
CLEAR = "\033[2J\033[H"
HIDE = "\033[?25l"
SHOW = "\033[?25h"

CENSUS_COLS = 4  # patterns per row in the census grid
CENSUS_CELL_WIDTH = 6  # visible chars per cell
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_WILD = "\u22c5"  # ⋅ dot operator
_HEART = "\u2665"  # ♥ — depth markers + kissy run wilds (not art hearts)

# Unicode block-art heart: ~7 wide × 3 tall (no ♥ glyph).
_HEART_ART = (
    " ██ ██ ",
    "███████",
    " ▀███▀ ",
)
_HEART_ART_COUNT = 3
_HEART_ART_GAP = " "


# ---------------------------------------------------------------------------
# Net helpers (no import of net at module scope)
# ---------------------------------------------------------------------------

def _board_hash(board: list[str]) -> str:
    """Short SHA-256 digest of the current board for desync detection."""
    return hashlib.sha256("".join(board).encode()).hexdigest()[:8]


def _show_net_connecting_overlay(setup: "GameSetup") -> None:  # type: ignore[name-defined]
    if setup.net_mode == "host":
        msg = f"Waiting for opponent on port {setup.net_port}…\n(press Ctrl-C to cancel)"
    else:
        msg = f"Connecting to {setup.net_host_addr}…"
    sys.stdout.write(CLEAR + HIDE + msg + "\n")
    sys.stdout.flush()


def _show_net_error(msg: str) -> None:
    sys.stdout.write(
        CLEAR + HIDE + f"Network error: {msg}\n\nPress any key to return to menu."
    )
    sys.stdout.flush()
    read_key()


def _show_fingerprint_screen(fp: str, *, is_host: bool) -> bool:
    sys.stdout.write(
        CLEAR
        + HIDE
        + f"Security fingerprint: {fp}\n\n"
        "Verbally confirm this matches your opponent's display.\n"
        "Press Enter to continue, q to abort.\n"
    )
    sys.stdout.flush()
    while True:
        key = read_key()
        if key in ("enter", "space"):
            return True
        if key in ("q", "Q", "quit"):
            return False


def _teardown_net_session(setup: "GameSetup", recv_thread=None) -> None:  # type: ignore[name-defined]
    from net import Phase  # lazy
    session = setup.net_session
    if session is None or session._closed:
        return
    try:
        session.send("BYE", fields={})
    except Exception:
        pass
    session.close()
    if recv_thread is not None and recv_thread.is_alive():
        recv_thread.join(timeout=2.0)
    try:
        session._sock.close()
    except Exception:
        pass


def _attention_burst(seat: int, redraw_fn) -> None:
    """BEL + border flash on ``seat`` (``redraw_fn(flash: bool)`` hides that panel border)."""
    sys.stdout.write("\a")
    sys.stdout.flush()
    for border_hidden in (True, False, True, False):
        redraw_fn(border_hidden)
        time.sleep(0.15)


def _alert_local_turn(seat: int, redraw_fn) -> None:
    """BEL + border flash on the seat that should play now."""
    _attention_burst(seat, redraw_fn)


def run_remote_turn(
    board: list[str],
    turn: int,
    winner: int | None,
    session: "NetSession",
    setup: "GameSetup",  # type: ignore[name-defined]
    bots: dict[int, int],
    human: int | None,
    rare_draws: bool,
    mover_advantage: bool,
    prefix_len: int,
    save_header: str,
    view_box: list[int],
    ff_box: list[bool],
    finish_zone: "FinishZone | None" = None,
) -> tuple[int, int | None, int] | None:
    """Wait for the remote player's move. Returns (turn, winner, choice) or None.

    Online think UX (not bots — see ``run_bot_turn``): continuous ``.``/``..``/``...``
    while waiting, random ``[*]`` flips every 300–3000ms, then a short reveal
    (200ms if already on the right stone, else 100ms decoy + 100ms real).

    Attention: if the remote seat took ``ATTENTION_TIMEOUT_S`` or longer to send
    MOVE (clocked from wait start; PINGs ignored), BEL + border-flash the local
    seat when that MOVE arrives — not mid-wait.
    """
    from net import ATTENTION_TIMEOUT_S  # lazy

    board_s = "".join(board)

    def show_thinking(dots: str, stone_choice: int, *, flash: bool = False) -> None:
        sys.stdout.write(
            render(
                board_s,
                turn,
                stone_choice,
                winner,
                bots,
                human,
                active_bot=turn,
                bot_dots=dots,
                view_index=view_box[0],
                prefix_len=prefix_len,
                save_header=save_header,
                bot_vbot=False,
                fast_forward=ff_box[0],
                finish_zone=finish_zone,
                net_border_flash=flash,
                net_border_flash_seat=turn if flash else None,
            )
        )
        sys.stdout.flush()

    toggle_choice = random.choice((0, 1))
    toggle_deadline = time.monotonic() + random.uniform(0.3, 3.0)
    dot_n = 1
    dot_deadline = time.monotonic() + 0.4
    show_thinking("." * dot_n, toggle_choice)

    move_result: list[dict] = []
    recv_error: list[BaseException] = []
    # Slow-move clock: wait start → MOVE arrival (PINGs must not reset it).
    wait_started = time.monotonic()

    def recv_loop() -> None:
        while True:
            try:
                msg = session.recv(timeout_s=None)
            except Exception as exc:
                recv_error.append(exc)
                break
            if msg is None:
                break
            if msg.get("type") == "PING":
                continue
            if msg.get("type") == "MOVE":
                move_result.append(msg)
                break
            # Unknown/unexpected type — stop
            break

    recv_thread = threading.Thread(target=recv_loop, daemon=True)
    recv_thread.start()

    while recv_thread.is_alive():
        key = poll_key(0.05)
        if key == "quit":
            recv_thread.join(timeout=2.0)
            return None
        view_changed = False
        if key == "left":
            view_box[0] = max(0, view_box[0] - 1)
            view_changed = True
        elif key == "right":
            view_box[0] = min(max_view_index(board_s), view_box[0] + 1)
            view_changed = True

        now = time.monotonic()

        redraw = view_changed
        if now >= toggle_deadline:
            toggle_choice = 1 - toggle_choice
            toggle_deadline = now + random.uniform(0.3, 3.0)
            redraw = True
        if now >= dot_deadline:
            dot_n = 1 if dot_n >= 3 else dot_n + 1
            dot_deadline = now + 0.4
            redraw = True
        if redraw:
            show_thinking("." * dot_n, toggle_choice)

    recv_thread.join(timeout=2.0)

    if recv_error:
        _show_net_error(f"Connection lost: {recv_error[0]}")
        return None

    if not move_result:
        _show_net_error("Connection lost (no MOVE received)")
        return None

    slow_opponent = (time.monotonic() - wait_started) >= ATTENTION_TIMEOUT_S
    msg = move_result[0]

    # Desync check
    if msg.get("board_hash") != _board_hash(board):
        _show_net_error("Board desync detected")
        return None

    import state as _state
    try:
        choice = list(_state.SYMBOLS).index(msg["stone"])
    except (ValueError, KeyError):
        _show_net_error(f"Invalid stone in MOVE: {msg.get('stone')!r}")
        return None

    displayed_choice = toggle_choice
    if displayed_choice == choice:
        if sleep_poll(0.2, frozenset({"quit"})) == "quit":
            return None
    else:
        show_thinking("", 1 - choice)
        if sleep_poll(0.1, frozenset({"quit"})) == "quit":
            return None
        show_thinking("", choice)
        if sleep_poll(0.1, frozenset({"quit"})) == "quit":
            return None

    nturn, nwinner = _state.apply_move(
        board,
        turn,
        choice,
        rare_draws=rare_draws,
        mover_advantage=mover_advantage,
    )

    # Slow opponent finally moved — wake the local player for their turn.
    if slow_opponent and nwinner is None:
        board_s = "".join(board)

        def show_local_turn(flash: bool) -> None:
            sys.stdout.write(
                render(
                    board_s,
                    nturn,
                    0,
                    nwinner,
                    bots,
                    human,
                    view_index=view_box[0],
                    prefix_len=prefix_len,
                    save_header=save_header,
                    bot_vbot=False,
                    fast_forward=ff_box[0],
                    finish_zone=finish_zone,
                    net_border_flash=flash,
                    net_border_flash_seat=nturn if flash else None,
                )
            )
            sys.stdout.flush()

        _alert_local_turn(nturn, show_local_turn)

    return nturn, nwinner, choice


@dataclass(frozen=True)
class FinishZone:
    """Puzzle length window painted onto the tape.

    ``lo``/``hi`` are inclusive 0-based column indices (stone slots).
    ``checker``: b/w on ``seat``'s panel only. ``survive``: gray/white, one col.
    """

    lo: int
    hi: int
    style: Literal["checker", "survive"]
    seat: int | None = None


def puzzle_finish_zone(
    *,
    goal: str,
    min_length: int,
    max_length: int,
    human_seat: int,
) -> FinishZone:
    """Map puzzle goal + length window to a tape finish zone.

    Win: checker on the human seat. Lose: checker on the opponent (bot) seat —
    the seat that must win inside the window. Survive: one gray/white column
    at ``min_length``.
    """
    if goal == "draw":
        col = max(0, min_length - 1)
        return FinishZone(lo=col, hi=col, style="survive", seat=None)
    seat = human_seat if goal == "win" else state.other(human_seat)
    lo = max(0, min_length - 1)
    hi = max(lo, max_length - 1)
    return FinishZone(lo=lo, hi=hi, style="checker", seat=seat)


@dataclass(frozen=True)
class PuzzleStatusCtx:
    """Puzzle context needed to render a puzzle-aware end-of-game status."""

    goal: str
    human_seat: int
    length: int
    min_length: int
    max_length: int


def puzzle_result_text(
    *,
    goal: str,
    human_seat: int,
    winner: int | None,
    length: int,
    min_length: int,
    max_length: int,
) -> str:
    """Puzzle-aware end-of-game headline (win / lose / survive-draw goals)."""
    import puzzle as puzzle_mod

    solved = puzzle_mod.is_puzzle_solved(
        goal=goal,
        human_seat=human_seat,
        winner=winner,
        length=length,
        min_length=min_length,
        max_length=max_length,
    )
    if goal == "draw":
        return (
            "Puzzle solved — survived to the goal length!"
            if solved
            else "Puzzle failed — did not survive to the goal length."
        )
    if goal == "win":
        return (
            "Puzzle solved — you won!"
            if solved
            else "Puzzle failed — you did not win in the goal window."
        )
    # lose
    return (
        "Puzzle solved — you lost as required!"
        if solved
        else "Puzzle failed — you did not lose in the goal window."
    )


def finish_zone_bg(
    col: int,
    row: int,
    zone: FinishZone | None,
    panel_player: int,
) -> tuple[int, int, int] | None:
    """Background for a tape cell inside the finish zone, else None."""
    if zone is None or col < zone.lo or col > zone.hi:
        return None
    light = (col + row) % 2 == 0
    if zone.style == "survive":
        return SURVIVE_WHITE if light else SURVIVE_GRAY
    if zone.seat is not None and panel_player != zone.seat:
        return None
    return CHECKER_WHITE if light else CHECKER_BLACK


def _contrast_fg(bg: tuple[int, int, int]) -> tuple[int, int, int]:
    return (245, 245, 245) if sum(bg) / 3 < 140 else (22, 22, 22)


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


def _player_box_bg(player: int) -> tuple[int, int, int]:
    t = theme.get()
    return t.stone_p1_bg if player == state.P1 else t.stone_p2_bg


def _player_box_fg(player: int) -> tuple[int, int, int]:
    t = theme.get()
    return t.box_p1_fg if player == state.P1 else t.box_p2_fg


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


def _stone_bg_rgb(index: int, prefix_len: int = 0) -> tuple[int, int, int]:
    """Seat fairway by mover parity; gray under start-with (unowned) stones."""
    t = theme.get()
    if index < prefix_len:
        return t.stone_prefix_bg
    return t.stone_p1_bg if index % 2 == 0 else t.stone_p2_bg


def _run_fg_rgb(run_ri: int) -> tuple[int, int, int]:
    runs = theme.get().run_rgb
    r, g, b = runs[run_ri % len(runs)]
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
    prefix_len: int = 0,
    finish_bg: tuple[int, int, int] | None = None,
) -> str:
    t = theme.get()
    if finish_bg is not None:
        bg = finish_bg
        fg = _contrast_fg(bg)
        if run_ri is not None:
            tint = t.run_rgb[run_ri % len(t.run_rgb)]
            bg = _blend(bg, tint, RUN_TINT * 0.5)
            fg = _run_fg_rgb(run_ri)
    else:
        bg = _stone_bg_rgb(index, prefix_len)
        if run_ri is not None:
            tint = t.run_rgb[run_ri % len(t.run_rgb)]
            bg = _blend(bg, tint, RUN_TINT)
            fg = _run_fg_rgb(run_ri)
        elif dim:
            fg = tuple(int(c * 0.58) for c in t.stone_fg)  # type: ignore[assignment]
        else:
            fg = t.stone_fg
    style = _rgb_bg(*bg) + _rgb_fg(*fg)
    if not dim and ch.upper() in state.SYMBOLS:
        style = BOLD + style
    return style + ch


def _format_empty_slot(
    index: int,
    prefix_len: int = 0,
    *,
    finish_bg: tuple[int, int, int] | None = None,
) -> str:
    t = theme.get()
    if finish_bg is not None:
        bg = finish_bg
        fg = _contrast_fg(bg)
        return _rgb_bg(*bg) + _rgb_fg(*fg) + " "
    bg = _stone_bg_rgb(index, prefix_len)
    fg = tuple(int(c * 0.32) for c in t.stone_fg)  # type: ignore[assignment]
    return _rgb_bg(*bg) + _rgb_fg(*fg) + " "


def tape_slots_for(
    display_len: int, *, zone_hi: int | None = None
) -> int:
    """Minimum tape width; grows by 5 once display fills within 5 of the edge."""
    need = display_len
    if zone_hi is not None:
        need = max(need, zone_hi + 1)
    slots = TAPE_BASE
    while need >= slots - TAPE_EXPAND_MARGIN:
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
    prefix_len: int = 0,
    *,
    finish_zone: FinishZone | None = None,
    tape_row: int = 0,
    panel_player: int = state.P1,
) -> str:
    """Fixed-width tape with per-mover stripes and light run tinting.

    Columns in ``[0, prefix_len)`` use gray fairway (start-with / unowned).
    Puzzle finish zones override fairway with checkerboard / survive markers.
    """
    run_at = [-1] * len(display)
    for ri, (a, b) in enumerate(sorted(spans)):
        for i in range(a, min(b, len(display))):
            run_at[i] = ri

    parts: list[str] = []
    for i in range(tape_slots):
        zone_bg = finish_zone_bg(i, tape_row, finish_zone, panel_player)
        if i < len(display) and display[i] != " ":
            ch = display[i]
            parts.append(
                _format_stone(
                    ch,
                    i,
                    run_at[i] if run_at[i] >= 0 else None,
                    dim=ch.islower(),
                    prefix_len=prefix_len,
                    finish_bg=zone_bg,
                )
            )
        else:
            parts.append(
                _format_empty_slot(i, prefix_len, finish_bg=zone_bg)
            )
    return "".join(parts)


def paint(
    board: str,
    spans: list[tuple[int, int]],
    tape_slots: int,
    prefix_len: int = 0,
    *,
    finish_zone: FinishZone | None = None,
    tape_row: int = 0,
    panel_player: int = state.P1,
) -> str:
    """Tape for the current board only (no lookahead), fixed width."""
    return paint_tape(
        board,
        spans,
        tape_slots,
        prefix_len=prefix_len,
        finish_zone=finish_zone,
        tape_row=tape_row,
        panel_player=panel_player,
    )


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
        if rest == "[3":
            more = sys.stdin.read(1)
            if more == "~":
                return "delete"
        if rest == "[Z":
            return "shift_tab"
        return "esc"
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\t":
        return "tab"
    if ch == " ":
        return "space"
    if ch in ("q", "Q", "\x03"):
        return "quit"
    if ch in ("\x7f", "\b"):
        return "backspace"
    return ch


_PLAY_X_KEYS = frozenset({"x", "X", "1", "!"})
_PLAY_O_KEYS = frozenset({"o", "O", "2", "0", ")", "@"})
_PLAY_NOW_KEYS = _PLAY_X_KEYS | _PLAY_O_KEYS
_CONFIRM_KEYS = frozenset({"enter", "space"})


def poll_key(timeout: float = 0.0) -> str | None:
    """Timed stdin poll; None when no key is ready."""
    ready, _, _ = select.select([sys.stdin], [], [], timeout)
    if not ready:
        return None
    return _decode_key(sys.stdin.read(1))


def interruptible_sleep(seconds: float) -> bool:
    """Sleep while polling for quit. Returns True if q was pressed."""
    return sleep_poll(seconds, frozenset({"quit"})) == "quit"


def sleep_poll(seconds: float, watch: frozenset[str] | None = None) -> str | None:
    """Sleep while polling stdin. Return first watched key (default: quit), else None."""
    wanted = watch if watch is not None else frozenset({"quit"})
    end = time.monotonic() + seconds
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            return None
        key = poll_key(min(remaining, 0.05))
        if key is not None and key in wanted:
            return key


def read_key() -> str:
    key = poll_key(None)
    assert key is not None
    return key


def _is_text_key(key: str) -> bool:
    return key == "space" or (len(key) == 1 and key.isprintable())


# Single-key menu / play bindings — don't delay these waiting for a paste tail.
_NO_PASTE_GRACE = frozenset(
    {
        "x",
        "X",
        "o",
        "O",
        "1",
        "2",
        "0",
        ")",
        "!",
        "@",
        "c",
        "C",
        "?",
        "q",
        "Q",
        "space",
    }
)


def read_key_burst(
    first: str | None = None,
    window_s: float = 0.12,
    *,
    paste_grace_s: float = 0.22,
) -> list[str]:
    """Read keys, coalescing a paste that arrives as a rapid stream.

    After the first key, peek longer when it looks printable so the leading
    character of a paste is not handled alone before the rest arrives. If that
    peek still only yields one text key, wait ``paste_grace_s`` more — many
    terminals deliver the first paste byte well ahead of the rest.
    """
    keys: list[str] = []
    if first is not None:
        keys.append(first)
    else:
        keys.append(read_key())
    first_key = keys[0]
    # Paste streams often deliver the first glyph slightly ahead of the rest.
    peek = 0.1 if _is_text_key(first_key) else 0.02
    nxt = poll_key(peek)
    if (
        nxt is None
        and paste_grace_s > 0
        and _is_text_key(first_key)
        and first_key not in _NO_PASTE_GRACE
    ):
        # Second chance: leading paste byte can land alone for 100–200ms.
        nxt = poll_key(paste_grace_s)
    if nxt is None:
        return keys
    keys.append(nxt)
    end = time.monotonic() + window_s
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            break
        nxt = poll_key(remaining)
        if nxt is None:
            break
        keys.append(nxt)
        # Keep extending while the stream is hot.
        end = time.monotonic() + window_s
    return keys


def copy_to_clipboard(text: str) -> bool:
    """Best-effort clipboard copy. Returns True on success."""
    import subprocess

    payloads = (
        (["wl-copy"], text),
        (["xclip", "-selection", "clipboard"], text),
        (["pbcopy"], text),
    )
    for cmd, payload in payloads:
        try:
            subprocess.run(
                cmd,
                input=payload.encode(),
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except (FileNotFoundError, subprocess.CalledProcessError, OSError):
            continue
    return False


def visible_width(text: str) -> int:
    return len(_ANSI_RE.sub("", text))


def pad_visible(text: str, width: int) -> str:
    pad = width - visible_width(text)
    if pad <= 0:
        return text
    return text + (" " * pad)


def seat_short_name(
    player: int, bots: dict[int, int], *, restore: str = RESET
) -> str:
    t = theme.get()
    if player in bots:
        return f"{t.bot_noun}{_bot_depth_suffix(bots[player], restore=restore)}"
    return f"{t.human_noun} {player + 1}"


def _bot_depth_suffix(depth: int, *, restore: str = RESET) -> str:
    """Golf: '-4'. Kissy: ' ♥ ♥ ♥ ♥' alternating pink/red.

    `restore` is re-applied after every heart (and before inter-heart spaces)
    so panel backgrounds survive — never leave a bare RESET that punches a
    hole in the box fill.
    """
    t = theme.get()
    if not t.show_hearts:
        return f"-{depth}"
    out: list[str] = [restore, " "]
    for i in range(depth):
        if i:
            out.append(" ")
        color = t.depth_heart_a if i % 2 == 0 else t.depth_heart_b
        out.append(BOLD + _rgb_fg(*color) + _HEART + restore)
    return "".join(out)


def seat_label(
    player: int,
    bots: dict[int, int],
    human: int | None = None,
    *,
    restore: str = RESET,
) -> str:
    """Persistent seat tag: 'bot-n : goals' or 'player : goals'."""
    t = theme.get()
    role = state.format_role_goals(
        state.NAMES[player], state.NAMES[state.other(player)]
    )
    if player in bots:
        return (
            f"{t.bot_noun}{_bot_depth_suffix(bots[player], restore=restore)} : {role}"
        )
    return f"{t.human_noun} : {role}"


def seat_name(
    player: int,
    bots: dict[int, int],
    human: int | None = None,
    *,
    restore: str = RESET,
) -> str:
    return seat_label(player, bots, human, restore=restore)


def census_fg_rgb(distance: int, player: int) -> tuple[int, int, int]:
    """Distance-to-win color tuned for each player's panel background."""
    t = theme.get()
    palette = t.census_p1 if player == state.P1 else t.census_p2
    if distance <= 1:
        return palette["green"]
    if distance == 2:
        return palette["yellow"]
    if distance == 3:
        return palette["red"]
    return palette["gray"]


def goal_for_length(player: int, length: int) -> tuple[int, str, str]:
    return next(goal for goal in state.GOALS[player] if goal[0] == length)


def ghost_slot(board_len: int, player: int) -> int:
    """Nearest unoccupied index this seat can play (P1 even, P2 odd).

    Columns are 0-indexed: P1 owns 1st/3rd/… (odd 1-based), P2 owns 2nd/4th/….
    """
    parity = 0 if player == state.P1 else 1
    slot = board_len
    if slot % 2 != parity:
        slot += 1
    return slot


def lookahead_display(board: str, player: int, symbol: str) -> str:
    """Board with a lowercase ghost on this seat's next playable column."""
    slot = ghost_slot(len(board), player)
    return board + (" " * (slot - len(board))) + symbol.lower()


def lookahead_future(board: str, player: int, symbol: str) -> str:
    """Uppercase ghost board used for run/win scoring (spaces = skipped slots)."""
    slot = ghost_slot(len(board), player)
    return board + (" " * (slot - len(board))) + symbol


def current_result_tag(board: str, symbol: str, player: int, turn: int) -> str:
    """Result tag for `player` if `turn` plays `symbol` on the turn's next slot."""
    t = theme.get()
    other = state.other(player)
    if player_wins(board, player) and player_wins(board, other):
        return t.tag_tie
    if player_wins(board, player):
        return t.tag_won
    # Contemplated stone is always placed on the seat-to-move's next column.
    future = lookahead_future(board, turn, symbol)
    future_result = winner_of(future, turn)
    if future_result == state.DRAW:
        return t.tag_tie
    if future_result == player:
        return t.tag_win
    # Pad to longest result tag so controls stay aligned across themes.
    width = max(len(t.tag_win), len(t.tag_won), len(t.tag_tie))
    return " " * width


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
    return state.format_goal(
        _length, anchor, side, other_goals=state.GOALS[state.other(player)]
    )


def label_summaries(player: int) -> tuple[str, str]:
    return goal_summary(player, 3), goal_summary(player, 4)


def format_row(
    board: str,
    player: int,
    length: int,
    symbol: str,
    selected: bool,
    active: bool,
    turn: int,
    view_index: int,
    tape_slots: int,
    inner_width: int,
    bot_dots: str = "",
    prefix_len: int = 0,
    *,
    finish_zone: FinishZone | None = None,
    tape_row: int = 0,
) -> str:
    # Pattern highlight: this seat's own next ghost (parity).
    future = lookahead_future(board, player, symbol)
    _goal_len, anchor, side = goal_for_length(player, length)
    entries = next(items for plen, _a, _s, items in pattern_census(board, player) if plen == length)
    manual_pattern = selected_pattern(entries, view_index)
    best_p, best_spans = best_pattern(future, length, anchor, side)
    chosen_pattern = manual_pattern or best_p
    spans = occurrences(future, chosen_pattern) if chosen_pattern else best_spans
    display = lookahead_display(board, player, symbol)
    stripe_w = stripe_width_for(tape_slots)
    seq = paint_tape(
        display,
        spans,
        stripe_w,
        prefix_len=prefix_len,
        finish_zone=finish_zone,
        tape_row=tape_row,
        panel_player=player,
    )

    mark = f"[{symbol.lower()}]"
    result_tag = current_result_tag(board, symbol, player, turn)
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


def format_spacer_row(
    tape_slots: int,
    inner_width: int,
    player: int,
    prefix_len: int = 0,
    *,
    finish_zone: FinishZone | None = None,
    tape_row: int = 2,
) -> str:
    """Fairway stripe row between sequence rows and census (no controls)."""
    stripe_w = stripe_width_for(tape_slots)
    seq = paint_tape(
        "",
        [],
        stripe_w,
        prefix_len=prefix_len,
        finish_zone=finish_zone,
        tape_row=tape_row,
        panel_player=player,
    )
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
    Contested patterns (claimable by both seats) are struck through.
    """
    ignored = pattern in state.IGNORED_PATTERNS
    contested = is_contested(pattern)
    count_text = "-" if ignored or contested or count <= 0 else str(count)
    t = theme.get()
    palette = t.census_p1 if player == state.P1 else t.census_p2
    if ignored or contested or count <= 0:
        fg = palette["gray"]
    else:
        dist = distance_to_win(length, count)
        if length == 4 and dist >= 3:
            fg = palette["gray"]
        else:
            fg = census_fg_rgb(dist, player)
    text = census_cell_text(pattern, count_text, length, side)
    style = ""
    if highlighted:
        bg = _blend(_player_box_bg(player), fg, 0.5)
        style += _rgb_bg(*bg)
    if bolded:
        style += BOLD
    if contested:
        style += STRIKE
    return style + _rgb_fg(*fg) + text + RESET


def _heart_art_banner() -> tuple[str, str, str]:
    """Three block-art hearts side by side (3 rows), for kissy census decor."""
    return tuple(
        _HEART_ART_GAP.join(_HEART_ART[r] for _ in range(_HEART_ART_COUNT))
        for r in range(3)
    )


def _heart_art_width() -> int:
    return len(_heart_art_banner()[0])


def _style_heart_art_row(row: str, player: int) -> str:
    """Color block-art glyphs; spaces keep panel background."""
    t = theme.get()
    color = t.accent if player == state.P1 else t.census_p2["green"]
    box = _box_style(player)
    parts: list[str] = [box]
    for ch in row:
        if ch == " ":
            parts.append(box + " ")
        else:
            parts.append(box + BOLD + _rgb_fg(*color) + ch)
    return "".join(parts) + RESET + box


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
        lines.append(line)
    return lines


def format_player_census(
    board: str,
    player: int,
    inner_width: int,
    bolded: set[str] | None = None,
    highlighted: set[str] | None = None,
) -> list[str]:
    """Len3/len4 census grids for one seat.

    Under --kissy, three 3-tall unicode-art hearts sit horizontally on the
    first three census rows, right-aligned to the panel's inner edge.
    """
    raw: list[str] = []
    for length, _anchor, side, entries in pattern_census(board, player):
        raw.extend(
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

    if not theme.get().show_hearts:
        return [_finish_box_line(line, inner_width, player) for line in raw]

    banner = _heart_art_banner()
    art_w = _heart_art_width()
    # Ensure at least 3 rows so the full 3-tall art can paint.
    while len(raw) < 3:
        raw.append(_box_style(player))

    out: list[str] = []
    for i, line in enumerate(raw):
        if i < 3:
            art = _style_heart_art_row(banner[i], player)
            # Gap so art ends flush with the right edge of the inner box.
            used = visible_width(line) + art_w
            gap = max(1, inner_width - used)
            line = line + _box_fill(gap, player) + art
        out.append(_finish_box_line(line, inner_width, player))
    return out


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
    *,
    puzzle_ctx: PuzzleStatusCtx | None = None,
) -> str:
    t = theme.get()
    # Status sits on the default terminal bg; restore BOLD after depth hearts
    # so the rest of the line stays bold when wrapped below.
    who = seat_short_name(turn, bots, restore=BOLD)
    if winner is None:
        if thinking:
            return BOLD + f"{who} thinking" + RESET
        return BOLD + f"{who}'s turn" + RESET
    if puzzle_ctx is not None:
        text = puzzle_result_text(
            goal=puzzle_ctx.goal,
            human_seat=puzzle_ctx.human_seat,
            winner=winner,
            length=puzzle_ctx.length,
            min_length=puzzle_ctx.min_length,
            max_length=puzzle_ctx.max_length,
        )
        return BOLD + text + RESET
    if winner == state.DRAW:
        p1 = seat_short_name(state.P1, bots, restore=BOLD)
        p2 = seat_short_name(state.P2, bots, restore=BOLD)
        return BOLD + t.draw_status(p1, p2) + RESET
    other = seat_short_name(state.other(winner), bots, restore=BOLD)
    return (
        BOLD
        + t.win_status(seat_short_name(winner, bots, restore=BOLD), other)
        + RESET
    )


def _dim_ctrl(text: str) -> str:
    t = theme.get()
    return _rgb_fg(*t.fg_dim) + text + RESET


def control_lines(
    turn: int,
    winner: int | None,
    bots: dict[int, int],
    thinking: bool,
    *,
    human: int | None = None,
    bot_vbot: bool = False,
    fast_forward: bool = False,
    reviewing: bool = False,
    puzzle_ctx: PuzzleStatusCtx | None = None,
) -> list[str]:
    t = theme.get()
    status = status_line(turn, winner, bots, thinking, puzzle_ctx=puzzle_ctx)
    human_vs_bot = human is not None and len(bots) == 1

    if winner is not None or reviewing:
        return [
            status,
            "  ↑/↓              tape forward / back",
            f"  ←/→              cycle runs (both {t.human_noun}s)",
            "  enter/space      return to setup",
            "",
            "  C                copy game state",
            "  q                quit",
        ]

    if bot_vbot:
        ff = "on (50ms)" if fast_forward else "off"
        return [
            status,
            f"  enter/space      toggle fast-forward ({ff})",
            f"  ←/→              cycle runs (both {t.human_noun}s)",
            "",
            "  C                copy game state",
            "  q                quit",
        ]

    # Human turn, or human-vs-bot on the bot's turn (dim play keys only).
    bot_turn = turn in bots
    dim_play = human_vs_bot and bot_turn

    def play_line(text: str) -> str:
        return _dim_ctrl(text) if dim_play else text

    return [
        status,
        play_line("  ↑/↓              select X or O"),
        play_line(f"  enter/space      play selected {t.stone_noun}"),
        "",
        f"  ←/→              cycle runs (both {t.human_noun}s)",
        play_line("  x/1              play X now"),
        play_line("  o/2              play O now"),
        "",
        "  C                copy game state",
        "  q                quit",
    ]


def format_player_header(
    player: int, bots: dict[int, int], inner_width: int, human: int | None = None
) -> str:
    three_desc, four_desc = label_summaries(player)
    style = _box_style(player)
    name = seat_short_name(player, bots, restore=style)
    text = f"{name} : {three_desc} {four_desc}"
    return _finish_box_line(style + text, inner_width, player)


def section_inner_width(
    board: str,
    player: int,
    bots: dict[int, int],
    human: int | None,
    *,
    finish_zone: FinishZone | None = None,
) -> tuple[int, int]:
    """Return (tape_slots, inner_width) for one player panel."""
    # Ghost may sit one column past the append point (off-turn seat).
    display_len = max(
        ghost_slot(len(board), state.P1),
        ghost_slot(len(board), state.P2),
    ) + 1
    zone_hi = finish_zone.hi if finish_zone is not None else None
    tape_slots = tape_slots_for(display_len, zone_hi=zone_hi)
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
    # Kissy: three 3-tall block-art hearts, right-aligned beside the census.
    if theme.get().show_hearts:
        census_w += 1 + _heart_art_width()
    return tape_slots, max(row_w, header_w, census_w)


def _box_row_inner(line: str, width: int, player: int) -> str:
    """Pad a panel row; keep box bg on trailing fill after any RESET."""
    pad = width - visible_width(line)
    if pad > 0:
        return line + _box_fill(pad, player)
    return line


def box_lines(lines: list[str], player: int, *, hide_border: bool = False) -> list[str]:
    width = max((visible_width(line) for line in lines), default=0)
    rule = "─" * (width + 2)
    # hide_border: outline matches terminal so the box rim vanishes (attention flash).
    if hide_border:
        edge = _rgb_bg(*TERMINAL_BASELINE_RGB) + _rgb_fg(*TERMINAL_BASELINE_RGB)
    else:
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
    prefix_len: int = 0,
    save_header: str = "",
    *,
    bot_vbot: bool = False,
    fast_forward: bool = False,
    reviewing: bool = False,
    finish_zone: FinishZone | None = None,
    puzzle_ctx: PuzzleStatusCtx | None = None,
    net_border_flash: bool = False,
    net_border_flash_seat: int | None = None,
) -> str:
    thinking = bool(bot_dots)
    lines: list[str] = []
    if save_header:
        t = theme.get()
        lines.append(_rgb_fg(*t.fg_dim) + save_header + RESET)
    for player in (state.P1, state.P2):
        # Bot thinking marks stay bold on every bot seat, regardless of turn.
        bolded = set(top_win_patterns(board, player, 3)) if player in bots else set()
        # User ←/→ focus shades both players' matching census cells.
        highlighted: set[str] = set()
        if view_index > 0:
            for length, _anchor, _side, entries in pattern_census(board, player):
                picked = selected_pattern(entries, view_index)
                if picked is not None:
                    highlighted.add(picked)
        tape_slots, inner_width = section_inner_width(
            board, player, bots, human, finish_zone=finish_zone
        )
        section_lines = [format_player_header(player, bots, inner_width, human)]
        active = (
            winner is None
            and not reviewing
            and turn == player
        )
        active_view = view_index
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
                    active or (winner is None and turn == player),
                    turn=turn if winner is None and not reviewing else turn,
                    view_index=active_view,
                    tape_slots=tape_slots,
                    inner_width=inner_width,
                    bot_dots=dots,
                    prefix_len=prefix_len,
                    finish_zone=finish_zone,
                    tape_row=row_n,
                )
            )
        section_lines.append(
            format_spacer_row(
                tape_slots,
                inner_width,
                player,
                prefix_len=prefix_len,
                finish_zone=finish_zone,
                tape_row=2,
            )
        )
        section_lines.extend(
            format_player_census(
                board,
                player,
                inner_width,
                bolded=bolded,
                highlighted=highlighted,
            )
        )
        lines.extend(
            box_lines(
                section_lines,
                player,
                hide_border=net_border_flash and player == net_border_flash_seat,
            )
        )

    lines.append("")
    lines.extend(
        control_lines(
            turn,
            winner,
            bots,
            thinking,
            human=human,
            bot_vbot=bot_vbot,
            fast_forward=fast_forward,
            reviewing=reviewing or winner is not None,
            puzzle_ctx=puzzle_ctx,
        )
    )

    return CLEAR + HIDE + "\r\n".join(" " + line for line in lines) + "\r\n"


def run_bot_turn(
    board: list[str],
    turn: int,
    winner: int | None,
    bots: dict[int, int],
    human: int | None,
    animate: bool = True,
    rare_draws: bool = False,
    mover_advantage: bool = False,
    prefix_len: int = 0,
    save_header: str = "",
    view_index: int = 0,
    *,
    bot_vbot: bool = False,
    fast_forward: bool = False,
    view_box: list[int] | None = None,
    ff_box: list[bool] | None = None,
    finish_zone: FinishZone | None = None,
) -> tuple[int, int | None, int] | None:
    """Apply one bot move (optionally animated). None if the user quit.

    Bot think UX (distinct from online ``run_remote_turn``):
    After compute, dots and decoy→real start together:
      t=0.0s  ``.`` + decoy ``[*]``
      t≈0.2–0.4s  real ``[*]`` (often before ``..`` — expected)
      t=0.4s  ``..``
      t=0.8s  ``...``
      t=1.1s  apply move (300ms after last dot)
    Online instead cycles dots indefinitely and flips ``[*]`` every 300–3000ms.
    """
    depth = bots[turn]
    board_s = "".join(board)
    if view_box is None:
        view_box = [view_index]
    if ff_box is None:
        ff_box = [fast_forward]

    _BOT_DOT_S = 0.4
    _BOT_POST_DOT_S = 0.3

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
                view_index=view_box[0],
                prefix_len=prefix_len,
                save_header=save_header,
                bot_vbot=bot_vbot,
                fast_forward=ff_box[0],
                finish_zone=finish_zone,
            )
        )
        sys.stdout.flush()

    def handle_think_key(key: str | None) -> bool:
        """Apply a think-phase key. Returns True if the user quit."""
        if key == "quit":
            return True
        if key == "left":
            view_box[0] = max(0, view_box[0] - 1)
        elif key == "right":
            view_box[0] = min(max_view_index(board_s), view_box[0] + 1)
        elif bot_vbot and key in _CONFIRM_KEYS:
            ff_box[0] = not ff_box[0]
        elif key in ("c", "C"):
            copy_to_clipboard(save_header)
        return False

    # Interim display while compute runs (no decoy yet — real choice unknown).
    think_choice = 0
    if animate:
        show_thinking(".", think_choice)

    choice_result: list[int] = []
    error: list[BaseException] = []

    def compute() -> None:
        try:
            choice_result.append(bot_choose(board_s, turn, depth))
        except BaseException as exc:
            error.append(exc)

    thread = threading.Thread(target=compute, daemon=True)
    thread.start()
    while thread.is_alive():
        key = poll_key(0.05)
        if handle_think_key(key):
            return None
        if animate and key in ("left", "right"):
            show_thinking(".", think_choice)

    if error:
        raise error[0]
    real = choice_result[0]

    if animate and not ff_box[0]:
        # Parallel timelines from the same t0: dots .→..→... and decoy→real.
        fake = 1 - real
        t0 = time.monotonic()
        reveal_at = t0 + random.uniform(0.2, 0.4)
        dot2_at = t0 + _BOT_DOT_S
        dot3_at = t0 + 2 * _BOT_DOT_S
        play_at = t0 + 2 * _BOT_DOT_S + _BOT_POST_DOT_S
        dot_n = 1
        shown_choice = fake
        revealed = False
        show_thinking(".", fake)

        while True:
            now = time.monotonic()
            if now >= play_at:
                break
            next_at = play_at
            if not revealed:
                next_at = min(next_at, reveal_at)
            if dot_n < 2:
                next_at = min(next_at, dot2_at)
            elif dot_n < 3:
                next_at = min(next_at, dot3_at)
            key = poll_key(min(0.05, max(0.0, next_at - now)))
            if handle_think_key(key):
                return None
            now = time.monotonic()
            redraw = key in ("left", "right")
            if not revealed and now >= reveal_at:
                shown_choice = real
                revealed = True
                redraw = True
            if dot_n < 2 and now >= dot2_at:
                dot_n = 2
                redraw = True
            if dot_n < 3 and now >= dot3_at:
                dot_n = 3
                redraw = True
            if redraw:
                show_thinking("." * dot_n, shown_choice)
        if not revealed:
            shown_choice = real
        show_thinking("." * 3, shown_choice)
    elif animate and ff_box[0]:
        show_thinking("", real)

    nturn, nwinner = state.apply_move(
        board,
        turn,
        real,
        rare_draws=rare_draws,
        mover_advantage=mover_advantage,
    )
    return nturn, nwinner, real


def new_game(
    start_with: list[str] | None = None,
    resume_board: str | None = None,
) -> tuple[list[str], int, int, int, int | None]:
    state.IGNORED_PATTERNS.clear()
    if resume_board is not None:
        board, turn, winner = state.game_from_prefix(list(resume_board))
        return board, turn, 0, 0, winner
    if start_with:
        board, turn, winner = state.game_from_prefix(start_with)
        return board, turn, 0, 0, winner
    return [], state.P1, 0, 0, None


_REMATCH_DEPTHS = tuple(range(1, 10))
_END_GRACE_S = 0.4
_FF_PAUSE_MS = 50


def play(
    initial_setup: "GameSetup | None" = None,
    pause_ms: int = 0,
) -> None:
    """Run games via the setup menu until the user quits."""
    from dataclasses import replace as dc_replace

    from save_state import encode_save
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

            # ----------------------------------------------------------------
            # A. Connection phase (net only, runs once per new session)
            # ----------------------------------------------------------------
            if setup.net_mode != "off" and setup.net_session is None:
                _show_net_connecting_overlay(setup)
                try:
                    from net import host_session, join_session
                    if setup.net_mode == "host":
                        session, fp = host_session(setup.net_port)
                    else:
                        raw = setup.net_host_addr.strip()
                        if ":" in raw:
                            host_part, _, port_s = raw.rpartition(":")
                            port_num = int(port_s) if port_s.isdigit() else setup.net_port
                        else:
                            host_part, port_num = raw, setup.net_port
                        session, fp = join_session(host_part, port_num)
                except Exception as exc:
                    _show_net_error(str(exc))
                    continue  # back to setup menu
                confirmed = _show_fingerprint_screen(fp, is_host=(setup.net_mode == "host"))
                if not confirmed:
                    _teardown_net_session(dc_replace(setup, net_session=session))
                    try:
                        session._sock.close()
                    except Exception:
                        pass
                    continue
                setup = dc_replace(setup, net_session=session)

            # ----------------------------------------------------------------
            # B. HELLO/WELCOME exchange
            # ----------------------------------------------------------------
            if setup.net_session is not None:
                from net import Phase, PROTO_VERSION, validate_hello, HANDSHAKE_TIMEOUT_S
                session = setup.net_session
                if setup.net_mode == "host":
                    hello_fields = {
                        "version": PROTO_VERSION,
                        "role_p1": setup.role_p1,
                        "role_p2": setup.role_p2,
                        "rare_draws": setup.rare_draws,
                        "mover_advantage": setup.mover_advantage,
                        "start_with": list(setup.start_with),
                        "p1_depth": setup.p1_depth,
                        "p2_depth": setup.p2_depth,
                    }
                    session.send("HELLO", fields=hello_fields)
                    welcome = session.recv(timeout_s=HANDSHAKE_TIMEOUT_S)
                    if welcome is None or welcome.get("type") != "WELCOME":
                        _show_net_error("No WELCOME from client")
                        _teardown_net_session(setup)
                        try:
                            session._sock.close()
                        except Exception:
                            pass
                        setup = dc_replace(setup, net_session=None, net_mode="off")
                        continue
                    setup = dc_replace(setup, net_remote_seat=state.P2)
                else:  # join
                    hello = session.recv(timeout_s=HANDSHAKE_TIMEOUT_S)
                    if hello is None or hello.get("type") != "HELLO":
                        _show_net_error("No HELLO from host")
                        _teardown_net_session(setup)
                        try:
                            session._sock.close()
                        except Exception:
                            pass
                        setup = dc_replace(setup, net_session=None, net_mode="off")
                        continue
                    try:
                        cfg = validate_hello(hello)
                    except Exception as exc:
                        _show_net_error(f"Invalid HELLO: {exc}")
                        _teardown_net_session(setup)
                        try:
                            session._sock.close()
                        except Exception:
                            pass
                        setup = dc_replace(setup, net_session=None, net_mode="off")
                        continue
                    setup = dc_replace(
                        setup,
                        role_p1=cfg["role_p1"],
                        role_p2=cfg["role_p2"],
                        rare_draws=cfg["rare_draws"],
                        mover_advantage=cfg["mover_advantage"],
                        start_with=cfg["start_with"],
                        p1_depth=cfg.get("p1_depth"),
                        p2_depth=cfg.get("p2_depth"),
                        net_remote_seat=state.P1,
                    )
                    session.send("WELCOME", fields={})
                session.advance_phase(Phase.PLAYING)

            prefix: list[str] = []
            for ch in setup.start_with:
                if ch == "?":
                    prefix.append(random.choice(state.SYMBOLS))
                else:
                    prefix.append(ch)

            resume = setup.resume_board
            if resume is not None:
                setup = dc_replace(setup, resume_board=None)
                prefix_len = len(setup.start_with)
            else:
                prefix_len = len(prefix)

            state.set_seat_roles(setup.role_p1, setup.role_p2)
            bots, human = setup_to_bots(setup)
            rare_draws = setup.rare_draws
            mover_advantage = setup.mover_advantage
            bot_vbot = human is None and len(bots) == 2
            finish_zone: FinishZone | None = None
            if (
                setup.puzzle_mode
                and setup.puzzle_goal is not None
                and setup.puzzle_min_length is not None
                and setup.puzzle_max_length is not None
            ):
                human_seat = (
                    state.P1 if setup.p1_depth is None else state.P2
                )
                finish_zone = puzzle_finish_zone(
                    goal=setup.puzzle_goal,
                    min_length=setup.puzzle_min_length,
                    max_length=setup.puzzle_max_length,
                    human_seat=human_seat,
                )

            prev_adv = state.MOVER_ADVANTAGE
            prev_rare = state.RARE_DRAWS
            state.MOVER_ADVANTAGE = mover_advantage
            state.RARE_DRAWS = rare_draws
            try:
                board, turn, choice, view_index, winner = new_game(
                    None if resume else (prefix or None),
                    resume_board=resume,
                )
                if resume is None:
                    prefix_len = len(prefix)

                full_tape = "".join(board)
                tape_pos = len(full_tape)
                ended_at: float | None = None
                if winner is not None:
                    ended_at = time.monotonic()
                view_box = [view_index]
                ff_box = [False]

                def make_header(board_s: str | None = None) -> str:
                    assert setup is not None
                    return encode_save(
                        board=board_s if board_s is not None else full_tape,
                        start_with=setup.start_with,
                        role_p1=setup.role_p1,
                        role_p2=setup.role_p2,
                        p1_depth=setup.p1_depth,
                        p2_depth=setup.p2_depth,
                        rare_draws=rare_draws,
                        mover_advantage=mover_advantage,
                        puzzle_mode=setup.puzzle_mode,
                        puzzle_index=setup.puzzle_index,
                        puzzle_tier=setup.puzzle_tier,
                    )

                def maybe_complete_puzzle() -> bool:
                    """Mark cache solved when the puzzle goal is met in-window.

                    Returns True when the current position satisfies the goal
                    (including draw-as-survive-to-min while still ongoing).
                    """
                    assert setup is not None
                    if not setup.puzzle_mode:
                        return False
                    if (
                        setup.puzzle_goal is None
                        or setup.puzzle_min_length is None
                        or setup.puzzle_max_length is None
                        or setup.puzzle_index is None
                        or setup.puzzle_day is None
                    ):
                        return False
                    human_seat = (
                        state.P1 if setup.p1_depth is None else state.P2
                    )
                    import puzzle as puzzle_mod
                    import puzzles_cache

                    if puzzle_mod.is_puzzle_solved(
                        goal=setup.puzzle_goal,
                        human_seat=human_seat,
                        winner=winner,
                        length=len(full_tape),
                        min_length=setup.puzzle_min_length,
                        max_length=setup.puzzle_max_length,
                    ):
                        puzzles_cache.mark_solved(
                            setup.puzzle_day, setup.puzzle_index
                        )
                        return True
                    return False

                def puzzle_over_length() -> bool:
                    assert setup is not None
                    return (
                        setup.puzzle_mode
                        and setup.puzzle_max_length is not None
                        and len(board) > setup.puzzle_max_length
                        and winner is None
                    )

                def display_board() -> str:
                    if winner is not None:
                        return full_tape[:tape_pos]
                    return "".join(board)

                def sync_full_tape() -> None:
                    nonlocal full_tape, tape_pos
                    full_tape = "".join(board)
                    tape_pos = len(full_tape)

                def puzzle_status_ctx(board_s: str) -> PuzzleStatusCtx | None:
                    assert setup is not None
                    if (
                        not setup.puzzle_mode
                        or setup.puzzle_goal is None
                        or setup.puzzle_min_length is None
                        or setup.puzzle_max_length is None
                    ):
                        return None
                    human_seat = (
                        state.P1 if setup.p1_depth is None else state.P2
                    )
                    return PuzzleStatusCtx(
                        goal=setup.puzzle_goal,
                        human_seat=human_seat,
                        length=len(board_s),
                        min_length=setup.puzzle_min_length,
                        max_length=setup.puzzle_max_length,
                    )

                def redraw() -> None:
                    board_s = display_board()
                    snap_turn = (
                        state.P1 if len(board_s) % 2 == 0 else state.P2
                    )
                    sys.stdout.write(
                        render(
                            board_s,
                            snap_turn if winner is None else turn,
                            choice,
                            winner,
                            bots,
                            human,
                            view_index=view_box[0],
                            prefix_len=min(prefix_len, len(board_s)),
                            save_header=make_header(
                                full_tape if winner is not None else board_s
                            ),
                            bot_vbot=bot_vbot,
                            fast_forward=ff_box[0],
                            reviewing=winner is not None,
                            finish_zone=finish_zone,
                            puzzle_ctx=puzzle_status_ctx(board_s),
                        )
                    )
                    sys.stdout.flush()

                def sync_puzzle_bot_depth() -> None:
                    """Switch opponent depth at mid/end boundary during puzzles."""
                    assert setup is not None
                    if (
                        not setup.puzzle_mode
                        or setup.puzzle_bot_depth_mid is None
                        or setup.puzzle_bot_depth_end is None
                        or setup.puzzle_mid_end is None
                    ):
                        return
                    import puzzle as puzzle_mod

                    depth = puzzle_mod.puzzle_bot_depth_at(
                        len(board),
                        mid_end=setup.puzzle_mid_end,
                        bot_depth_mid=setup.puzzle_bot_depth_mid,
                        bot_depth_end=setup.puzzle_bot_depth_end,
                    )
                    bot_seat = state.P2 if setup.p1_depth is None else state.P1
                    if bot_seat in bots:
                        bots[bot_seat] = depth

                while True:
                    save_header = make_header()
                    view_index = view_box[0]
                    fast_forward = ff_box[0]
                    if winner is None and turn in bots:
                        sync_puzzle_bot_depth()
                        result = run_bot_turn(
                            board,
                            turn,
                            winner,
                            bots,
                            human,
                            animate=True,
                            rare_draws=rare_draws,
                            mover_advantage=mover_advantage,
                            prefix_len=prefix_len,
                            save_header=save_header,
                            view_index=view_index,
                            bot_vbot=bot_vbot,
                            fast_forward=fast_forward,
                            view_box=view_box,
                            ff_box=ff_box,
                            finish_zone=finish_zone,
                        )
                        if result is None:
                            return
                        turn, winner, _ = result
                        sync_full_tape()
                        choice = 0
                        if maybe_complete_puzzle():
                            ended_at = time.monotonic()
                            if winner is None:
                                winner = state.DRAW
                            continue
                        if winner is not None:
                            ended_at = time.monotonic()
                            continue
                        if puzzle_over_length():
                            # Past the puzzle window without a terminal — fail.
                            ended_at = time.monotonic()
                            winner = state.DRAW
                            continue
                        if bot_vbot:
                            delay = (
                                _FF_PAUSE_MS if ff_box[0] else max(pause_ms, 0)
                            )
                            if delay > 0:
                                hit = sleep_poll(
                                    delay / 1000.0,
                                    frozenset({"quit", "enter", "space"}),
                                )
                                if hit == "quit":
                                    return
                                if hit in _CONFIRM_KEYS:
                                    ff_box[0] = not ff_box[0]
                        continue

                    # --------------------------------------------------------
                    # C. Remote seat turn routing
                    # --------------------------------------------------------
                    elif (
                        winner is None
                        and setup is not None
                        and setup.net_session is not None
                        and turn == setup.net_remote_seat
                    ):
                        result = run_remote_turn(
                            board,
                            turn,
                            winner,
                            setup.net_session,
                            setup,
                            bots=bots,
                            human=human,
                            rare_draws=rare_draws,
                            mover_advantage=mover_advantage,
                            prefix_len=prefix_len,
                            save_header=save_header,
                            view_box=view_box,
                            ff_box=ff_box,
                            finish_zone=finish_zone,
                        )
                        if result is None:
                            _teardown_net_session(setup)
                            try:
                                setup.net_session._sock.close()
                            except Exception:
                                pass
                            break  # break inner loop → back to setup menu
                        turn, winner, choice = result
                        sync_full_tape()
                        choice = 0
                        if maybe_complete_puzzle():
                            ended_at = time.monotonic()
                            if winner is None:
                                winner = state.DRAW
                            continue
                        if winner is not None:
                            ended_at = time.monotonic()
                        continue

                    redraw()

                    # --------------------------------------------------------
                    # D. Heartbeat sender during local human turn
                    # --------------------------------------------------------
                    _ping_stop = None
                    _ping_thread = None
                    if (
                        setup is not None
                        and setup.net_session is not None
                        and turn != setup.net_remote_seat
                        and winner is None
                    ):
                        from net import HEARTBEAT_INTERVAL_S
                        _ping_stop = threading.Event()
                        def _ping_loop(
                            _stop=_ping_stop,
                            _sess=setup.net_session,
                        ):
                            while not _stop.wait(HEARTBEAT_INTERVAL_S):
                                try:
                                    _sess.send("PING", fields={})
                                except Exception:
                                    break
                        _ping_thread = threading.Thread(target=_ping_loop, daemon=True)
                        _ping_thread.start()

                    key = read_key()

                    if _ping_stop is not None:
                        _ping_stop.set()
                        if _ping_thread is not None:
                            _ping_thread.join(timeout=1.0)

                    if key == "quit":
                        return
                    if key in ("c", "C"):
                        copy_to_clipboard(
                            make_header(
                                full_tape if winner is not None else display_board()
                            )
                        )
                        continue

                    if winner is not None:
                        if (
                            ended_at is not None
                            and time.monotonic() - ended_at < _END_GRACE_S
                            and key in _CONFIRM_KEYS
                        ):
                            continue
                        if key in _CONFIRM_KEYS:
                            break  # back to setup menu
                        if key == "up":
                            tape_pos = min(len(full_tape), tape_pos + 1)
                        elif key == "down":
                            tape_pos = max(0, tape_pos - 1)
                        elif key == "left":
                            view_box[0] = max(0, view_box[0] - 1)
                        elif key == "right":
                            view_box[0] = min(
                                max_view_index(display_board()), view_box[0] + 1
                            )
                        continue

                    if bot_vbot and key in _CONFIRM_KEYS:
                        ff_box[0] = not ff_box[0]
                        continue

                    if key == "up":
                        if turn not in bots:
                            choice = 0
                    elif key == "down":
                        if turn not in bots:
                            choice = 1
                    elif key == "left":
                        view_box[0] = max(0, view_box[0] - 1)
                    elif key == "right":
                        view_box[0] = min(
                            max_view_index("".join(board)), view_box[0] + 1
                        )
                    elif key in _CONFIRM_KEYS or key in _PLAY_NOW_KEYS:
                        if turn in bots:
                            continue
                        if key in _PLAY_X_KEYS:
                            choice = 0
                        elif key in _PLAY_O_KEYS:
                            choice = 1

                        # ----------------------------------------------------
                        # E. Capture board hash BEFORE apply_move for net send
                        # ----------------------------------------------------
                        _net_stone = None
                        _net_bh = None
                        if setup is not None and setup.net_session is not None:
                            _net_stone = state.SYMBOLS[choice]
                            _net_bh = _board_hash(board)

                        turn, winner = state.apply_move(
                            board,
                            turn,
                            choice,
                            rare_draws=rare_draws,
                            mover_advantage=mover_advantage,
                        )
                        sync_full_tape()
                        choice = 0
                        if maybe_complete_puzzle():
                            ended_at = time.monotonic()
                            if winner is None:
                                winner = state.DRAW
                        elif winner is not None:
                            ended_at = time.monotonic()
                        elif puzzle_over_length():
                            ended_at = time.monotonic()
                            winner = state.DRAW

                        # Send MOVE after apply_move
                        if _net_stone is not None and setup is not None and setup.net_session is not None:
                            try:
                                setup.net_session.send(
                                    "MOVE",
                                    fields={"stone": _net_stone, "board_hash": _net_bh},
                                )
                            except Exception as exc:
                                _show_net_error(f"Connection lost: {exc}")
                                _teardown_net_session(setup)
                                try:
                                    setup.net_session._sock.close()
                                except Exception:
                                    pass
                                break

            finally:
                state.MOVER_ADVANTAGE = prev_adv
                state.RARE_DRAWS = prev_rare
                state.IGNORED_PATTERNS.clear()
                # F. Teardown net session on game end
                if setup is not None and setup.net_session is not None:
                    _teardown_net_session(setup)
                    try:
                        setup.net_session._sock.close()
                    except Exception:
                        pass
                    setup = dc_replace(setup, net_session=None, net_mode="off")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write(SHOW + RESET + "\r\n")
        sys.stdout.flush()
