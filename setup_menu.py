"""Interactive pre-game / rematch setup menu."""

from __future__ import annotations

import datetime as dt
import re
import sys
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import puzzle
import puzzle_pool
import state
import theme
import ui

BOLD = "\033[1m"
RESET = "\033[0m"
CLEAR = "\033[2J\033[H"
HIDE = "\033[?25l"

_DEPTHS = tuple(range(1, 10))
_SEAT_CHOICES: tuple[int | None, ...] = (None, *_DEPTHS)
_SIDES = ("end", "start")
_ANCHORS = ("O", "X")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

_TITLE_ART: dict[str, list[str]] = {
    "DOZENS": [
        r"  ██████╗  ██████╗ ███████╗███████╗███╗   ██╗███████╗",
        r"  ██╔══██╗██╔═══██╗╚══███╔╝██╔════╝████╗  ██║██╔════╝",
        r"  ██║  ██║██║   ██║  ███╔╝ █████╗  ██╔██╗ ██║███████╗",
        r"  ██║  ██║██║   ██║ ███╔╝  ██╔══╝  ██║╚██╗██║╚════██║",
        r"  ██████╔╝╚██████╔╝███████╗███████╗██║ ╚████║███████║",
        r"  ╚═════╝  ╚═════╝ ╚══════╝╚══════╝╚═╝  ╚═══╝╚══════╝",
    ],
    # Shown only when the hidden --kissy easter egg is enabled.
    "KISSYTAPE": [
        r"  ██╗  ██╗██╗███████╗███████╗██╗   ██╗████████╗ █████╗ ██████╗ ███████╗",
        r"  ██║ ██╔╝██║██╔════╝██╔════╝╚██╗ ██╔╝╚══██╔══╝██╔══██╗██╔══██╗██╔════╝",
        r"  █████╔╝ ██║███████╗███████╗ ╚████╔╝    ██║   ███████║██████╔╝█████╗  ",
        r"  ██╔═██╗ ██║╚════██║╚════██║  ╚██╔╝     ██║   ██╔══██║██╔═══╝ ██╔══╝  ",
        r"  ██║  ██╗██║███████║███████║   ██║      ██║   ██║  ██║██║     ███████╗",
        r"  ╚═╝  ╚═╝╚═╝╚══════╝╚══════╝   ╚═╝      ╚═╝   ╚═╝  ╚═╝╚═╝     ╚══════╝",
    ],
}


def _rgb_fg(r: int, g: int, b: int) -> str:
    return f"\033[38;2;{r};{g};{b}m"


def _rgb_bg(r: int, g: int, b: int) -> str:
    return f"\033[48;2;{r};{g};{b}m"


def _blend(
    base: tuple[int, int, int], tint: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return tuple(int(base[i] + (tint[i] - base[i]) * factor) for i in range(3))  # type: ignore[misc]


def _vis(text: str) -> int:
    return len(_ANSI_RE.sub("", text))


def _fairway_style(col: int) -> str:
    t = theme.get()
    p1 = _blend(theme.TERMINAL_BASELINE_RGB, t.fairway_p1, 0.7)
    p2 = _blend(theme.TERMINAL_BASELINE_RGB, t.fairway_p2, 0.7)
    bg = p1 if col % 2 == 0 else p2
    return _rgb_bg(*bg) + _rgb_fg(*t.fg)


def _fairway_cell(col: int, ch: str, *, fg: tuple[int, int, int] | None = None) -> str:
    """One fairway-striped cell with optional foreground override."""
    style = _fairway_style(col)
    if fg is not None:
        style += _rgb_fg(*fg)
    return style + ch


def _box_inner() -> str:
    t = theme.get()
    bg = _blend(theme.TERMINAL_BASELINE_RGB, t.fairway_p1, 0.45)
    return _rgb_bg(*bg) + _rgb_fg(*t.fg)


def _box_edge() -> str:
    t = theme.get()
    bg = _blend(theme.TERMINAL_BASELINE_RGB, t.fairway_p1, 0.3)
    return _rgb_bg(*bg) + _rgb_fg(*t.fg)


def _import_field_style() -> str:
    """Higher-contrast wash behind editable import text."""
    t = theme.get()
    base = _blend(theme.TERMINAL_BASELINE_RGB, t.fairway_p1, 0.55)
    bg = _blend(base, t.fg, 0.28)
    return _rgb_bg(*bg) + _rgb_fg(*t.fg) + BOLD


def _menu_width(*, puzzle_mode: bool = False) -> int:
    """Shared outer width for title / roles / match boxes."""
    if puzzle_mode:
        # Compact puzzle title does not need the full ASCII wordmark width.
        return 74
    art = _TITLE_ART[theme.get().title]
    art_w = max(len(line) for line in art) + 4  # padding inside box
    return max(74, art_w + 2)  # +2 for box borders


def _box(
    title: str, body: list[tuple[str, str, bool]], width: int,
    *, title_focused: bool = False,
) -> list[str]:
    """Draw a titled box. body rows are (id, text, focused)."""
    inner_w = width - 2
    edge = _box_edge()
    inner = _box_inner()
    if title:
        marker = "▸ " if title_focused else "  "
        top_label = marker + title + " "
    else:
        top_label = ""
    rule = "─" * max(0, inner_w - _vis(top_label))
    lines = [edge + "┌" + top_label + edge + rule + "┐" + RESET]
    for _rid, text, focused in body:
        cursor = "▸ " if focused else "  "
        content = cursor + text
        pad = inner_w - _vis(content)
        if pad < 0:
            plain = _ANSI_RE.sub("", text)
            content = cursor + plain[: max(0, inner_w - 2)]
            pad = inner_w - _vis(content)
        focus_mark = BOLD if focused else ""
        lines.append(
            edge
            + "│"
            + inner
            + focus_mark
            + content
            + inner  # restore bg after any fg codes in content
            + (" " * max(0, pad))
            + RESET
            + edge
            + "│"
            + RESET
        )
    lines.append(edge + "└" + ("─" * inner_w) + "┘" + RESET)
    return lines


def _title_box(width: int, *, puzzle_mode: bool = False) -> list[str]:
    """Wordmark in an untitled box; every cell is fairway-striped.

    In puzzle mode the tall ASCII art collapses to a one-line
    ``DOZENS PUZZLE`` / ``KISSYTAPE PUZZLE`` label (no tagline).
    """
    t = theme.get()
    if puzzle_mode:
        art_lines = [f"{t.title} PUZZLE"]
        show_tagline = False
    else:
        art_lines = _TITLE_ART[t.title]
        show_tagline = True
    inner_w = width - 2
    warm = _blend(t.fg, t.accent, 0.35)

    def border_row(left: str, fill: str, right: str) -> str:
        parts = [_fairway_cell(0, left)]
        for i in range(inner_w):
            parts.append(_fairway_cell(1 + i, fill))
        parts.append(_fairway_cell(1 + inner_w, right))
        return "".join(parts) + RESET

    def content_row(text: str, *, dim: bool = False) -> str:
        parts = [_fairway_cell(0, "│")]
        for i in range(inner_w):
            ch = text[i] if i < len(text) else " "
            if ch == " ":
                parts.append(_fairway_cell(1 + i, " "))
            elif dim:
                parts.append(_fairway_cell(1 + i, ch, fg=t.fg_dim))
            else:
                parts.append(_fairway_cell(1 + i, ch, fg=warm))
        parts.append(_fairway_cell(1 + inner_w, "│"))
        return "".join(parts) + RESET

    lines = [border_row("┌", "─", "┐")]
    for art in art_lines:
        lines.append(content_row("  " + art))
    if show_tagline:
        lines.append(content_row("  " + t.tagline, dim=True))
    lines.append(border_row("└", "─", "┘"))
    return lines


@dataclass
class GameSetup:
    role_p1: str = ""
    role_p2: str = ""
    p1_depth: int | None = None  # None → human
    p2_depth: int | None = 4
    rare_draws: bool = False
    mover_advantage: bool = False
    advanced: bool = False
    puzzle_mode: bool = False
    puzzle_view: Literal["dailies", "browse"] = "dailies"
    puzzle_day: dt.date | None = None
    puzzle_goal: str | None = None
    puzzle_min_length: int | None = None
    puzzle_max_length: int | None = None
    puzzle_variant: int | None = None
    puzzle_bot_depth_mid: int | None = None
    puzzle_bot_depth_end: int | None = None
    puzzle_mid_end: int | None = None
    puzzle_index: int | None = None
    puzzle_tier: str | None = None
    puzzle_skip_solved: bool = False
    puzzle_filter_tier: str | None = None  # None = all
    puzzle_filter_variant: int | None = None
    puzzle_filter_goal: str | None = None  # win | lose | draw
    puzzle_browse_offset: int = 0
    puzzle_index_input: str = ""
    variant: int = 1
    start_with: list[str] = field(default_factory=list)
    resume_board: str | None = None
    import_text: str = ""
    net_mode: Literal["off", "host", "join"] = "off"
    net_port: int = 6543
    net_host_addr: str = ""
    net_session: Any = None           # NetSession | None — Any to avoid circular import
    net_remote_seat: int | None = None

    def __post_init__(self) -> None:
        if self.puzzle_day is None:
            self.puzzle_day = puzzle_pool.today()
        if not self.role_p1 or not self.role_p2:
            a, b = state.VARIANTS.get(self.variant, state.DEFAULT_ORDER)
            self.role_p1, self.role_p2 = a, b
        if self.rare_draws and self.mover_advantage:
            self.mover_advantage = False


def default_setup(
    *,
    variant: int | None = None,
    rare_draws: bool = False,
    mover_advantage: bool = False,
    p1_depth: int | None = None,
    p2_depth: int | None = None,
    role_p1: str | None = None,
    role_p2: str | None = None,
    start_with: list[str] | None = None,
    resume_board: str | None = None,
    import_text: str = "",
) -> GameSetup:
    v = variant if variant is not None else 1
    if v not in state.VARIANTS:
        v = 1
    a, b = state.VARIANTS[v]
    explicit_roles = role_p1 is not None or role_p2 is not None
    if rare_draws and mover_advantage:
        mover_advantage = False
    setup = GameSetup(
        role_p1=role_p1 or a,
        role_p2=role_p2 or b,
        p1_depth=p1_depth,
        p2_depth=(
            p2_depth if p2_depth is not None or p1_depth is not None else 4
        ),
        rare_draws=rare_draws,
        mover_advantage=mover_advantage,
        advanced=explicit_roles and variant is None,
        variant=v,
        start_with=list(start_with or []),
        resume_board=resume_board,
        import_text=import_text,
    )
    if not setup.advanced and not state.is_valid_pair(setup.role_p1, setup.role_p2):
        setup.role_p1, setup.role_p2 = a, b
        setup.variant = v
    return setup


def setup_to_bots(setup: GameSetup) -> tuple[dict[int, int], int | None]:
    bots: dict[int, int] = {}
    if setup.p1_depth is not None:
        bots[state.P1] = setup.p1_depth
    if setup.p2_depth is not None:
        bots[state.P2] = setup.p2_depth
    human: int | None = None
    if len(bots) == 1:
        human = state.other(next(iter(bots)))
    return bots, human


def _check(on: bool) -> str:
    return "[x]" if on else "[ ]"


def _radio(on: bool) -> str:
    return "(•)" if on else "( )"


def _seat_label(depth: int | None) -> str:
    t = theme.get()
    if depth is None:
        return t.human_noun
    if not t.show_hearts:
        return f"{t.bot_noun}-{depth}"
    restore = _box_inner()
    out: list[str] = [restore, " "]
    for i in range(depth):
        if i:
            out.append(" ")
        color = t.depth_heart_a if i % 2 == 0 else t.depth_heart_b
        out.append(BOLD + _rgb_fg(*color) + "\u2665" + restore)
    return f"{t.bot_noun}" + "".join(out)


def _cycle(seq: tuple, cur, delta: int):
    return seq[(seq.index(cur) + delta) % len(seq)]


def _role_parts(role: str) -> dict[str, str]:
    len4, len3 = state.ROLE_GOALS[role]
    return {
        "4_anchor": len4[1],
        "4_side": len4[2],
        "3_anchor": len3[1],
        "3_side": len3[2],
    }


def _rebuild_role(parts: dict[str, str]) -> str:
    return state.role_from_goals(
        parts["4_anchor"], parts["4_side"], parts["3_anchor"], parts["3_side"]
    )


def _nudge_role_field(role: str, field: str, delta: int) -> str:
    parts = _role_parts(role)
    options = _SIDES if field.endswith("side") else _ANCHORS
    parts[field] = _cycle(options, parts[field], delta)
    return _rebuild_role(parts)


def _apply_variant(setup: GameSetup, n: int) -> GameSetup:
    a, b = state.VARIANTS[n]
    return replace(setup, variant=n, advanced=False, role_p1=a, role_p2=b)


def _should_ignore_paste(puzzle_mode: bool) -> bool:
    """Puzzle mode no longer blocks paste — puzzle save strings must apply."""
    del puzzle_mode
    return False


def _puzzle_day_window(today: dt.date | None = None) -> list[dt.date]:
    base = today if today is not None else puzzle_pool.today()
    return [base - dt.timedelta(days=i) for i in range(10)]


def _contrast_fg(bg: tuple[int, int, int]) -> tuple[int, int, int]:
    """Legible fg for a given bg — mirrors ui._contrast_fg's luminance split."""
    return (245, 245, 245) if sum(bg) / 3 < 140 else (22, 22, 22)


def _fill_bg(text: str, width: int, bg: tuple[int, int, int]) -> str:
    """Pad `text` (may hold ansi codes) with bg-colored spaces to `width`."""
    pad = width - _vis(text)
    if pad > 0:
        return text + _rgb_bg(*bg) + (" " * pad)
    return text


def _browser_item_bg(index: int) -> tuple[int, int, int]:
    """Alternating high-contrast browser-item background (fairway-tinted)."""
    t = theme.get()
    base = t.fairway_p1 if index % 2 == 0 else t.fairway_p2
    return _blend(theme.TERMINAL_BASELINE_RGB, base, 0.6)


def _browser_tape_strip(p: puzzle.PuzzleSpec) -> str:
    """1-tall mini-tape with finish-zone BGs through ``max_length``.

    Browser-only: the finish zone spells ``str(min_length)`` left-aligned on
    the correct finish BGs; any leftover zone columns are ``·``. In-game tape
    keeps plain empty slots (no digits / dots).
    """
    t = theme.get()
    prefix = list(p.starts_with)
    prefix_len = len(prefix)
    zone = ui.puzzle_finish_zone(
        goal=p.goal,
        min_length=p.min_length,
        max_length=p.max_length,
        human_seat=p.human_seat,
    )
    marker_seat = zone.seat if zone.seat is not None else p.human_seat
    min_digits = str(p.min_length)
    parts: list[str] = []
    for i in range(p.max_length):
        zone_bg = ui.finish_zone_bg(i, 0, zone, marker_seat)
        if zone_bg is not None:
            offset = i - zone.lo
            if offset < len(min_digits):
                ch = min_digits[offset]
            else:
                ch = "\u00b7"
            parts.append(
                _rgb_bg(*zone_bg) + _rgb_fg(*_contrast_fg(zone_bg)) + ch
            )
            continue
        bg = (
            t.stone_prefix_bg
            if i < prefix_len
            else (t.stone_p1_bg if i % 2 == 0 else t.stone_p2_bg)
        )
        ch = prefix[i] if i < prefix_len else " "
        fg = _contrast_fg(bg) if ch != " " else bg
        parts.append(_rgb_bg(*bg) + _rgb_fg(*fg) + ch)
    return "".join(parts) + RESET


_PLAYER_DEPTH_PAD = 7  # spaces where bot{mid}-{end}: sits on the human seat


def _browser_seat_prefix(p: puzzle.PuzzleSpec, seat: int) -> str:
    """``bot{mid}-{end}:`` on the bot seat; 7 spaces on the human seat."""
    if seat == p.human_seat:
        return " " * _PLAYER_DEPTH_PAD
    mid = p.bot_depth_mid if p.bot_depth_mid is not None else p.bot_depth
    end = p.bot_depth_end if p.bot_depth_end is not None else mid
    return f"bot{mid}-{end}:"


def _puzzle_variant_annotation(
    p: puzzle.PuzzleSpec,
) -> tuple[str, tuple[int, int, int]]:
    """Return (label, rgb). Solved puzzles are unilaterally green."""
    import puzzle_pool

    idx = p.catalog_index if p.catalog_index is not None else "?"
    if p.solved:
        return (
            f"#{idx} {p.tier} {puzzle_pool.goal_label(p.goal)} · "
            f"len {p.min_length}-{p.max_length} · solved",
            puzzle.COLOR_SOLVED,
        )
    return (
        f"#{idx} {p.tier} {puzzle_pool.goal_label(p.goal)} · "
        f"len {p.min_length}-{p.max_length}",
        puzzle.tier_color(p.tier),
    )


def _browser_item_lines(
    p: puzzle.PuzzleSpec,
    *,
    solved: bool,
    is_daily: bool,
    is_selected: bool,
    item_width: int,
    bg: tuple[int, int, int],
) -> list[str]:
    """Two content lines for one browser row (caller adds separator).

    Line 1: ``#NNNN difficulty condition tape``
    Line 2: ``botM-E:(goals) vs        (goals)`` (7 spaces on human seat)
    """
    import puzzle_pool

    del is_daily  # browse chrome uses color; daily tag is for the dailies view
    idx = p.catalog_index if p.catalog_index is not None else -1
    tape = _browser_tape_strip(p)
    color = puzzle.COLOR_SOLVED if solved else puzzle.tier_color(p.tier)
    marker = "\u25b8 " if is_selected else "  "
    row0_style = _rgb_bg(*bg) + _rgb_fg(*_contrast_fg(bg))
    row_style = _rgb_bg(*bg) + _rgb_fg(*color)
    tier = f"{p.tier:<6}"
    cond = f"{puzzle_pool.goal_label(p.goal):<7}"
    line1 = f"#{idx:<4d} {tier} {cond} {tape}"
    left = (
        f"{_browser_seat_prefix(p, state.P1)} "
        f"{state.format_role_goals(p.role_p1, p.role_p2)}"
    )
    right = (
        f"{_browser_seat_prefix(p, state.P2)} "
        f"{state.format_role_goals(p.role_p2, p.role_p1)}"
    )
    line2 = f"{left} vs {right}"
    return [
        _fill_bg(row0_style + marker + line1, item_width, bg),
        _fill_bg(row_style + "  " + line2, item_width, bg),
    ]


def apply_puzzle_to_setup(setup: GameSetup, p: puzzle.PuzzleSpec) -> GameSetup:
    """Load a puzzle's full match state into setup (Match UI shows import only)."""
    rare, mover = state.draw_mode_flags(p.draw_mode)
    # Initial bot depth is midgame; ui switches to end depth at mid_end.
    mid = p.bot_depth_mid if p.bot_depth_mid is not None else p.bot_depth
    if p.human_seat == state.P1:
        p1_depth, p2_depth = None, mid
    else:
        p1_depth, p2_depth = mid, None
    return replace(
        setup,
        puzzle_mode=True,
        advanced=False,
        variant=p.variant,
        role_p1=p.role_p1,
        role_p2=p.role_p2,
        p1_depth=p1_depth,
        p2_depth=p2_depth,
        rare_draws=rare,
        mover_advantage=mover,
        start_with=list(p.starts_with),
        resume_board=None,
        import_text="",
        puzzle_goal=p.goal,
        puzzle_min_length=p.min_length,
        puzzle_max_length=p.max_length,
        puzzle_variant=p.variant,
        puzzle_bot_depth_mid=mid,
        puzzle_bot_depth_end=p.bot_depth_end,
        puzzle_mid_end=p.mid_end,
        puzzle_index=p.catalog_index,
        puzzle_tier=p.tier,
        puzzle_index_input=(
            str(p.catalog_index) if p.catalog_index is not None else ""
        ),
        puzzle_filter_tier=p.tier,
    )


_FILTER_TIERS: tuple[str | None, ...] = (None, "hard", "medium", "easy")
_FILTER_GOALS: tuple[str | None, ...] = (None, "win", "lose", "draw")
_BROWSER_PAGE = 5


def _filter_variant_choices() -> tuple[int | None, ...]:
    return (None, *tuple(state.EXPLORATION_VARIANTS.keys()))


_MODES = ("Custom", "Standard", "Daily", "Catalog")


def _active_mode(setup: GameSetup) -> str:
    if setup.puzzle_mode:
        return "Daily" if setup.puzzle_view == "dailies" else "Catalog"
    return "Custom" if setup.advanced else "Standard"


def _switch_to_mode(setup: GameSetup, mode: str) -> GameSetup:
    was_puzzle = setup.puzzle_mode
    if mode == "Custom":
        setup = replace(setup, puzzle_mode=False, advanced=True)
    elif mode == "Standard":
        if setup.advanced:
            setup = _apply_variant(setup, setup.variant)
        setup = replace(setup, puzzle_mode=False, advanced=False)
    elif mode == "Daily":
        if setup.advanced:
            setup = _apply_variant(setup, setup.variant)
        setup = replace(setup, puzzle_mode=True, advanced=False, puzzle_view="dailies")
    else:  # Catalog
        if setup.advanced:
            setup = _apply_variant(setup, setup.variant)
        setup = replace(setup, puzzle_mode=True, advanced=False, puzzle_view="browse")
    if was_puzzle and not setup.puzzle_mode:
        setup = replace(
            setup,
            puzzle_goal=None,
            puzzle_min_length=None,
            puzzle_max_length=None,
            puzzle_variant=None,
            puzzle_bot_depth_mid=None,
            puzzle_bot_depth_end=None,
            puzzle_mid_end=None,
            puzzle_index=None,
        )
    return setup


def _mode_tab_strip(setup: GameSetup, *, locked: bool = False) -> str:
    t = theme.get()
    restore = RESET + _box_edge()
    active = _active_mode(setup)
    is_host = setup.net_mode == "host"

    def opt(label: str) -> str:
        if locked:
            return _rgb_fg(*t.fg_dim) + label + restore
        if is_host and label in ("Daily", "Catalog"):
            return _rgb_fg(*t.fg_dim) + label + restore
        if label == active:
            return BOLD + _rgb_fg(*t.accent) + label + restore
        return _rgb_fg(*t.fg_dim) + label + restore

    return "Gamemode  " + " / ".join(opt(m) for m in _MODES)


def _net_tab_strip(setup: GameSetup) -> str:
    t = theme.get()
    restore = RESET + _box_edge()

    def opt(label: str, is_active: bool) -> str:
        if is_active:
            return BOLD + _rgb_fg(*t.accent) + label + restore
        return _rgb_fg(*t.fg_dim) + label + restore

    return (
        "Match     "
        + opt("Host", setup.net_mode == "host")
        + " / "
        + opt("Offline", setup.net_mode == "off")
        + " / "
        + opt("Join", setup.net_mode == "join")
    )


def _focusable_ids_for(
    setup: GameSetup,
    *,
    puzzles: list[puzzle.PuzzleSpec] | None,
) -> list[str]:
    ids: list[str] = ["puzzle"]
    if setup.net_mode == "join":
        ids.extend(["net_mode", "net_addr"])
        return ids
    mode = _active_mode(setup)
    if mode == "Daily":
        ids.extend(["puzzle_skip_solved", "puzzle_day"])
        n_daily = len(puzzles) if puzzles else 0
        for i in range(n_daily):
            ids.append(f"daily{i}")
    elif mode == "Catalog":
        ids.extend([
            "filter_tier",
            "filter_variant",
            "filter_goal",
            "puzzle_index",
            "puzzle_random",
        ])
        for i in range(_BROWSER_PAGE):
            ids.append(f"browse{i}")
    elif mode == "Custom":
        ids.extend(["P1_4", "P1_3", "P2_4", "P2_3"])
    else:  # Standard
        for n in state.VARIANTS:
            ids.append(f"variant{n}")
    ids.append("net_mode")
    if mode not in ("Daily", "Catalog"):
        if setup.net_mode == "host":
            ids.append("net_port")
        if setup.net_mode != "host":
            ids.extend(["p1", "p2"])
        ids.extend(["start", "normal", "rare", "mover"])
    ids.append("import")
    return ids


def _pair_status(setup: GameSetup) -> str:
    t = theme.get()
    if state.roles_overlap(setup.role_p1, setup.role_p2):
        return (
            _rgb_fg(*t.warn)
            + "overlapping win conditions — contested patterns won't count"
        )
    mode = state.active_draw_mode(
        rare_draws=setup.rare_draws, mover_advantage=setup.mover_advantage
    )
    adv = state.pair_advantage(
        setup.role_p1,
        setup.role_p2,
        setup.p1_depth,
        setup.p2_depth,
        draw_mode=mode,
    )
    label = state.DRAW_MODE_LABELS[mode]
    if adv.startswith("no cascade"):
        return _rgb_fg(*t.fg_dim) + f"[{label}] {adv}"
    return _rgb_fg(*t.ok) + f"[{label}] {adv}"


def _apply_import_text(setup: GameSetup, text: str) -> GameSetup:
    from save_state import apply_parsed_to_setup, parse_save

    parsed = parse_save(text)
    setup = replace(setup, import_text=text)
    return apply_parsed_to_setup(setup, parsed)


def _burst_text(burst: list[str]) -> str:
    parts: list[str] = []
    for k in burst:
        if k == "space":
            parts.append(" ")
        elif len(k) == 1:
            parts.append(k)
    return "".join(parts)


def _is_text_key(key: str) -> bool:
    return key == "space" or (len(key) == 1 and key.isprintable())


def _text_key_count(burst: list[str]) -> int:
    return sum(1 for k in burst if _is_text_key(k))


_ARROW_KEYS = frozenset({"up", "down", "left", "right"})
_NAV_KEYS = _ARROW_KEYS | frozenset({"enter", "quit", "esc", "delete", "backspace", "tab", "shift_tab"})


def _burst_is_import_paste(burst: list[str], focus_id: str) -> bool:
    """True when coalesced keys should land in the import field as one paste.

    Import only steals focus for a paste of 5+ alphanumeric characters.
    Fields that own their own text input (net_addr) are never redirected.
    """
    if focus_id in ("net_addr",):
        return False
    if focus_id == "import" and _text_key_count(burst) > 1:
        return True
    alnum_count = sum(1 for k in burst if _is_text_key(k) and k != "space" and k.isalnum())
    return alnum_count >= 5


_PASTE_SETTLE_S = 0.2
_PASTE_IDLE_S = 0.04


def _should_paste_settle(burst: list[str], focus_id: str) -> bool:
    """Debounce only for genuine import pastes — never for arrows / nav / backspace."""
    if _text_key_count(burst) == 0:
        return False
    if any(k in _NAV_KEYS for k in burst):
        return False
    return _burst_is_import_paste(burst, focus_id)


def _settle_burst(
    burst: list[str],
    settle_s: float = _PASTE_SETTLE_S,
    idle_s: float = _PASTE_IDLE_S,
) -> tuple[list[str], list[str]]:
    """Collect pastable keys only.

    Waits at most ``settle_s``, but ends early once text input goes idle for
    ``idle_s``, or immediately when a non-pastable (nav) key arrives.
    """
    from ui import poll_key

    import time

    keys = [k for k in burst if _is_text_key(k)]
    leftover: list[str] = [k for k in burst if not _is_text_key(k)]
    if leftover:
        return keys, leftover

    deadline = time.monotonic() + settle_s
    idle_deadline = time.monotonic() + idle_s
    while True:
        now = time.monotonic()
        if now >= deadline or now >= idle_deadline:
            break
        nxt = poll_key(min(deadline, idle_deadline) - now)
        if nxt is None:
            continue
        if not _is_text_key(nxt):
            leftover.append(nxt)
            while True:
                more = poll_key(0.0)
                if more is None:
                    break
                if _is_text_key(more):
                    keys.append(more)
                else:
                    leftover.append(more)
            break
        keys.append(nxt)
        idle_deadline = time.monotonic() + idle_s
    return keys, leftover


def _apply_arrow_burst(
    burst: list[str],
    *,
    focus: int,
    focus_id: str,
    focusable_ids: list[str],
    import_cursor: int,
    import_len: int,
) -> tuple[int, int, list[str]]:
    """Apply coalesced arrows. Returns (focus, import_cursor, unhandled)."""
    if all(k in ("up", "down") for k in burst):
        for key in burst:
            if key == "up":
                focus = (focus - 1) % len(focusable_ids)
            else:
                focus = (focus + 1) % len(focusable_ids)
        return focus, import_cursor, []
    if focus_id == "import" and all(k in ("left", "right") for k in burst):
        for key in burst:
            if key == "left":
                import_cursor = max(0, import_cursor - 1)
            else:
                import_cursor = min(import_len, import_cursor + 1)
        return focus, import_cursor, []
    # Mixed / row left-right: caller handles first key.
    return focus, import_cursor, burst


def _insert_import(
    setup: GameSetup, text: str, cursor: int, chunk: str
) -> tuple[GameSetup, int]:
    cur = max(0, min(cursor, len(text)))
    new_text = text[:cur] + chunk + text[cur:]
    return _apply_import_text(setup, new_text), cur + len(chunk)


def _field_display(
    label: str, text: str, cursor: int, focused: bool, *, placeholder: str = "", min_w: int = 16
) -> str:
    t = theme.get()
    field = _import_field_style()
    restore = _box_inner()
    if focused:
        cur = max(0, min(cursor, len(text)))
        body = text[:cur] + "▌" + text[cur:]
        if not text:
            body = "▌"
    elif text:
        body = text
    elif placeholder:
        body = _rgb_fg(*t.fg_dim) + placeholder
    else:
        body = ""
    effective_min_w = max(min_w, _vis(body) + 2)
    pad = max(0, effective_min_w - _vis(body))
    shown = field + body + (" " * pad) + restore
    return label + shown


def _import_display(text: str, cursor: int, focused: bool) -> str:
    return _field_display(
        "Import   ", text, cursor, focused,
        placeholder="type/paste game state to import",
        min_w=28,
    )


def _setup_help_lines(setup: GameSetup, can_start: bool, *, focus_id: str = "") -> list[str]:
    """Setup-menu footer: nav/edit hints, one blank, then start/quit hints."""
    t = theme.get()
    if focus_id.startswith("browse") and setup.puzzle_mode:
        enter_hint = _rgb_fg(*t.ok) + "enter   select & start this puzzle" + RESET
    elif can_start:
        enter_hint = _rgb_fg(*t.ok) + "enter   start game" + RESET
    elif setup.net_mode == "join" and not setup.net_host_addr.strip():
        enter_hint = _rgb_fg(*t.warn) + "enter   (enter host:port to start)" + RESET
    elif setup.puzzle_mode and setup.puzzle_index is None:
        enter_hint = _rgb_fg(*t.warn) + "enter   (select a puzzle to start)" + RESET
    else:
        enter_hint = _rgb_fg(*t.warn) + "enter   (fix pair to start)" + RESET
    if setup.puzzle_mode:
        if setup.puzzle_view == "dailies":
            move_hint = "  ←/→     gamemode / day"
            space_hint = "  space   select day's puzzle"
        else:
            move_hint = "  ←/→     gamemode / filter / browse page"
            space_hint = "  space   load index · random · select item"
    else:
        move_hint = "  ←/→     change side / seat / variant / draw / cursor"
        space_hint = "  space   toggle · cycle letter (advanced runs)"
    nav_lines = [
        "  ↑/↓     move focus",
        move_hint,
        space_hint,
        "  tab     cycle gamemodes",
        "  delete  clear focused textbox",
    ]
    start_quit_lines = [
        f"  {enter_hint}",
        "  q       quit",
    ]
    return [*nav_lines, "", *start_quit_lines]


def prompt_game_setup(initial: GameSetup | None = None) -> GameSetup | None:
    """Fullscreen setup. Returns configured GameSetup, or None on quit."""
    try:
        return _prompt_game_setup(initial)
    except KeyboardInterrupt:
        return None


def _prompt_game_setup(initial: GameSetup | None = None) -> GameSetup | None:
    from ui import read_key_burst  # local import avoids cycle

    import time
    import puzzle_pool
    import puzzles_cache

    puzzles_cache.recover_staging()

    setup = initial if initial is not None else default_setup()
    focus = 0
    import_cursor = len(setup.import_text)
    pending_keys: list[str] = []
    catalog: list[puzzle.PuzzleSpec] = []
    day_puzzles: list[puzzle.PuzzleSpec] | None = None
    solved: set[int] = set()
    daily_window: set[int] = set()
    calc_note = ""
    index_select_after: float | None = None
    if setup.import_text:
        setup = _apply_import_text(setup, setup.import_text)
        import_cursor = len(setup.import_text)

    def _refresh_catalog() -> None:
        nonlocal catalog, solved, daily_window
        catalog = puzzle_pool.load_puzzle_list()
        solved = puzzles_cache.solved_indices()
        today = puzzle_pool.today()
        daily_window = puzzle_pool.daily_indices_in_window(
            today,
            catalog,
            solved=solved,
            skip_solved=setup.puzzle_skip_solved,
        )

    def _load_puzzles_for_day() -> None:
        nonlocal day_puzzles, calc_note, setup
        assert setup.puzzle_day is not None
        _refresh_catalog()
        calc_note = f"Loading puzzles for {setup.puzzle_day.isoformat()}…"
        sys.stdout.write(CLEAR + HIDE + "\r\n " + calc_note + "\r\n")
        sys.stdout.flush()
        day_puzzles = puzzles_cache.ensure_day(
            setup.puzzle_day,
            skip_solved=setup.puzzle_skip_solved,
            catalog=catalog,
        )
        calc_note = ""
        if setup.puzzle_index is not None and 0 <= setup.puzzle_index < len(catalog):
            setup = apply_puzzle_to_setup(setup, catalog[setup.puzzle_index])
        elif day_puzzles:
            setup = apply_puzzle_to_setup(setup, day_puzzles[0])

    def _filtered() -> list[puzzle.PuzzleSpec]:
        return puzzle_pool.filter_puzzles(
            catalog,
            tier=setup.puzzle_filter_tier,  # type: ignore[arg-type]
            variant=setup.puzzle_filter_variant,
            goal=setup.puzzle_filter_goal,  # type: ignore[arg-type]
            skip_solved=setup.puzzle_skip_solved,
            solved=solved,
        )

    def _select_index(idx: int) -> None:
        nonlocal setup
        if 0 <= idx < len(catalog):
            setup = apply_puzzle_to_setup(setup, catalog[idx])

    if setup.puzzle_mode:
        _load_puzzles_for_day()

    while True:
        width = _menu_width(puzzle_mode=setup.puzzle_mode)
        focusable_ids = _focusable_ids_for(setup, puzzles=day_puzzles)
        if focus >= len(focusable_ids):
            focus = max(0, len(focusable_ids) - 1)
        focus_id = focusable_ids[focus]
        mode = _active_mode(setup)

        if index_select_after is not None and time.monotonic() >= index_select_after:
            index_select_after = None
            if mode == "Catalog":
                try:
                    idx = int(setup.puzzle_index_input.strip())
                except ValueError:
                    idx = -1
                if 0 <= idx < len(catalog):
                    _select_index(idx)

        roles_rows: list[tuple[str, str]] = []
        if setup.net_mode == "join":
            roles_rows.append(
                ("_join_info", _rgb_fg(*theme.get().fg_dim) + "configuration controlled by host")
            )
        elif mode == "Daily":
            assert setup.puzzle_day is not None
            roles_rows.append(
                ("puzzle_skip_solved", f"Skip solved  {_check(setup.puzzle_skip_solved)}")
            )
            roles_rows.append(
                (
                    "puzzle_day",
                    f"Puzzle day   {setup.puzzle_day.isoformat()}  "
                    + _rgb_fg(*theme.get().fg_dim)
                    + "(←/→ last 10 days)",
                )
            )
            roles_rows.append(("_blank_daily", ""))
            if day_puzzles:
                for i, p in enumerate(day_puzzles):
                    ann, color = _puzzle_variant_annotation(p)
                    selected = setup.puzzle_index == p.catalog_index
                    roles_rows.append(
                        (
                            f"daily{i}",
                            f"{_radio(selected)} daily "
                            + _rgb_fg(*color)
                            + ann,
                        )
                    )
        elif mode == "Catalog":
            assert setup.puzzle_day is not None
            tier_lab = setup.puzzle_filter_tier or "all"
            var_lab = (
                f"variant{setup.puzzle_filter_variant}"
                if setup.puzzle_filter_variant is not None
                else "all"
            )
            goal_lab = (
                puzzle_pool.goal_label(setup.puzzle_filter_goal)
                if setup.puzzle_filter_goal
                else "all"
            )
            roles_rows.append(("filter_tier", f"Filter difficulty  {tier_lab}  (←/→)"))
            roles_rows.append(("filter_variant", f"Filter variant     {var_lab}  (←/→)"))
            roles_rows.append(("filter_goal", f"Filter condition   {goal_lab}  (←/→)"))
            roles_rows.append(("_blank_filter", ""))
            idx_text = setup.puzzle_index_input
            roles_rows.append(
                (
                    "puzzle_index",
                    _field_display(
                        "Index   ",
                        idx_text,
                        len(idx_text),
                        focus_id == "puzzle_index",
                        placeholder="type number · space loads",
                    ),
                )
            )
            roles_rows.append(
                (
                    "puzzle_random",
                    "Random  "
                    + (setup.puzzle_filter_tier if setup.puzzle_filter_tier else "any")
                    + "  (space)",
                )
            )
            filtered = _filtered()
            if setup.puzzle_browse_offset >= max(1, len(filtered)):
                setup = replace(setup, puzzle_browse_offset=0)
            page = filtered[
                setup.puzzle_browse_offset : setup.puzzle_browse_offset + _BROWSER_PAGE
            ]
            roles_rows.append(("_blank_browse", ""))
            roles_rows.append(
                (
                    "_browse_hdr",
                    f"Browse  {len(filtered)} puzzles  "
                    + _rgb_fg(*theme.get().fg_dim)
                    + "(←/→ page)",
                )
            )
            item_width = max(0, width - 4)
            for bi, p in enumerate(page):
                idx = p.catalog_index if p.catalog_index is not None else -1
                is_solved = idx in solved or p.solved
                is_daily = idx in daily_window
                item_lines = _browser_item_lines(
                    p,
                    solved=is_solved,
                    is_daily=is_daily,
                    is_selected=setup.puzzle_index == idx,
                    item_width=item_width,
                    bg=_browser_item_bg(bi),
                )
                for li, line in enumerate(item_lines):
                    rid = f"browse{bi}" if li == 0 else f"_b{bi}_{li}"
                    roles_rows.append((rid, line))
                roles_rows.append((f"_sep{bi}", "─" * item_width))
        elif mode == "Custom":
            t = theme.get()
            stone = t.stone_noun
            for prefix, role, other in (
                ("P1", setup.role_p1, setup.role_p2),
                ("P2", setup.role_p2, setup.role_p1),
            ):
                parts = _role_parts(role)
                other_goals = state.ROLE_GOALS[other]
                roles_rows.append(
                    (
                        f"{prefix}_4",
                        f"{prefix} 4-{stone}  side={parts['4_side']:<5}  "
                        f"letter={parts['4_anchor']}  "
                        f"{state.format_goal(4, parts['4_anchor'], parts['4_side'], other_goals=other_goals)}",
                    )
                )
                roles_rows.append(
                    (
                        f"{prefix}_3",
                        f"{prefix} 3-{stone}  side={parts['3_side']:<5}  "
                        f"letter={parts['3_anchor']}  "
                        f"{state.format_goal(3, parts['3_anchor'], parts['3_side'], other_goals=other_goals)}",
                    )
                )
            roles_rows.append(("_blank_bal", ""))
            roles_rows.append(
                (
                    "pair",
                    f"Pair  {state.format_role_goals(setup.role_p1, setup.role_p2)}  vs  "
                    f"{state.format_role_goals(setup.role_p2, setup.role_p1)}",
                )
            )
            roles_rows.append(("status", "Balance: " + _pair_status(setup)))
        else:  # Standard
            for n, (a, b) in state.VARIANTS.items():
                vname = "classic  " if n == 6 else f"variant-{n}"
                label = (
                    f"{_radio(setup.variant == n)} {vname}  "
                    f"{state.format_role_goals(a, b)}  vs  "
                    f"{state.format_role_goals(b, a)}"
                )
                roles_rows.append((f"variant{n}", label))
            roles_rows.append(("_blank_bal", ""))
            roles_rows.append(("status", "Balance: " + _pair_status(setup)))

        if mode in ("Daily", "Catalog") and setup.net_mode != "join":
            roles_rows.append(("_blank_bal", ""))
            if calc_note:
                roles_rows.append(("status", calc_note))
            elif setup.puzzle_index is not None:
                roles_rows.append(
                    (
                        "status",
                        f"Selected #{setup.puzzle_index}"
                        + (
                            f"  {setup.puzzle_filter_tier}"
                            if setup.puzzle_filter_tier
                            else ""
                        ),
                    )
                )

        normal = not setup.rare_draws and not setup.mover_advantage
        _t = theme.get()

        if setup.net_mode == "join":
            match_rows: list[tuple[str, str]] = [
                ("net_addr", _field_display(
                    "  Host:Port  ", setup.net_host_addr, len(setup.net_host_addr),
                    focus_id == "net_addr", placeholder="host:port",
                )),
            ]
        elif mode in ("Daily", "Catalog"):
            match_rows = [
                ("import", _import_display(setup.import_text, import_cursor, focus_id == "import")),
            ]
        else:
            match_rows = []
            if setup.net_mode == "host":
                match_rows.append(("net_port", _field_display(
                    "  Port       ", str(setup.net_port), len(str(setup.net_port)),
                    focus_id == "net_port", min_w=8,
                )))
            if setup.net_mode == "host":
                dim = _rgb_fg(*_t.fg_dim)
                match_rows.extend([
                    ("_p1_locked", f"P1 (first)   {dim}player"),
                    ("_p2_locked", f"P2 (second)  {dim}player"),
                ])
            else:
                match_rows.extend([
                    ("p1", f"P1 (first)   {_seat_label(setup.p1_depth)}"),
                    ("p2", f"P2 (second)  {_seat_label(setup.p2_depth)}"),
                ])
            match_rows.extend([
                ("_blank_start", ""),
                ("start", _field_display(
                    "Start-with   ",
                    "".join(setup.start_with),
                    len(setup.start_with),
                    focus_id == "start",
                    placeholder="x / o / ?",
                )),
                ("normal", f"{_radio(normal)} Normal draws"),
                ("rare", f"{_radio(setup.rare_draws)} Rare draws"),
                ("mover", f"{_radio(setup.mover_advantage)} Mover advantage"),
                ("_blank_import", ""),
                ("import", _import_display(setup.import_text, import_cursor, focus_id == "import")),
            ])

        roles_body_final = [
            (rid, text, rid == focus_id) for rid, text in roles_rows
        ]

        match_body: list[tuple[str, str, bool]] = []
        for mrid, text in match_rows:
            if mrid.startswith("_blank"):
                match_body.append(("_pad", "", False))
                continue
            match_body.append((mrid, text, mrid == focus_id))

        lines = [CLEAR + HIDE]
        lines.extend(_title_box(width, puzzle_mode=setup.puzzle_mode))
        lines.append("")
        net_title = _net_tab_strip(setup)
        lines.extend(_box(net_title, match_body, width, title_focused=(focus_id == "net_mode")))
        lines.append("")
        roles_title = _mode_tab_strip(setup, locked=setup.net_mode == "join")
        lines.extend(_box(roles_title, roles_body_final, width, title_focused=(focus_id == "puzzle")))
        lines.append("")

        can_start = state.is_valid_pair(setup.role_p1, setup.role_p2)
        if setup.puzzle_mode:
            can_start = can_start and setup.puzzle_index is not None
        if setup.net_mode == "join":
            can_start = can_start and bool(setup.net_host_addr.strip())
        lines.extend(_setup_help_lines(setup, can_start, focus_id=focus_id))
        sys.stdout.write("\r\n".join(" " + ln for ln in lines) + "\r\n")
        sys.stdout.flush()

        if pending_keys:
            burst = pending_keys
            pending_keys = []
        else:
            burst = read_key_burst(paste_grace_s=0.0, window_s=0.03)

        if burst and all(k in _ARROW_KEYS for k in burst):
            focus, import_cursor, unhandled = _apply_arrow_burst(
                burst,
                focus=focus,
                focus_id=focus_id,
                focusable_ids=focusable_ids,
                import_cursor=import_cursor,
                import_len=len(setup.import_text),
            )
            if not unhandled:
                continue
            if len(unhandled) > 1:
                pending_keys.extend(unhandled[1:])
            burst = [unhandled[0]]

        if (
            focus_id == "import"
            and burst
            and all(k == "backspace" for k in burst)
        ):
            text = setup.import_text
            cur = max(0, min(import_cursor, len(text)))
            for _ in burst:
                if cur <= 0:
                    break
                text = text[: cur - 1] + text[cur:]
                cur -= 1
            setup = _apply_import_text(setup, text)
            import_cursor = cur
            if setup.puzzle_mode and setup.puzzle_index is not None:
                _refresh_catalog()
                _select_index(setup.puzzle_index)
            continue

        if _should_paste_settle(burst, focus_id) and not _should_ignore_paste(
            setup.puzzle_mode
        ):
            burst, leftover = _settle_burst(burst, _PASTE_SETTLE_S, _PASTE_IDLE_S)
            if _burst_is_import_paste(burst, focus_id):
                pasted = _burst_text(burst)
                if pasted:
                    was_puzzle = setup.puzzle_mode
                    setup, import_cursor = _insert_import(
                        setup, setup.import_text, import_cursor, pasted
                    )
                    if "import" in focusable_ids:
                        focus = focusable_ids.index("import")
                        focus_id = "import"
                    if setup.puzzle_mode and setup.puzzle_index is not None:
                        if not was_puzzle or not catalog:
                            _load_puzzles_for_day()
                        else:
                            _refresh_catalog()
                            _select_index(setup.puzzle_index)
            if leftover and all(k in _ARROW_KEYS for k in leftover):
                focus, import_cursor, unhandled = _apply_arrow_burst(
                    leftover,
                    focus=focus,
                    focus_id=focus_id,
                    focusable_ids=focusable_ids,
                    import_cursor=import_cursor,
                    import_len=len(setup.import_text),
                )
                if unhandled:
                    pending_keys.extend(unhandled)
                continue
            if leftover:
                pending_keys.extend(leftover)
                continue
            if _burst_text(burst):
                continue

        if len(burst) > 1:
            pending_keys.extend(burst[1:])
            burst = [burst[0]]

        key = burst[0]
        rid = focus_id

        if key == "quit":
            if rid in ("import", "net_addr"):
                key = "q"  # treat as printable input in text fields
            else:
                return None
        if key == "up":
            focus = (focus - 1) % len(focusable_ids)
            continue
        if key == "down":
            focus = (focus + 1) % len(focusable_ids)
            continue
        if key in ("tab", "shift_tab"):
            if setup.net_mode != "join":
                avail_modes = ("Custom", "Standard") if setup.net_mode == "host" else _MODES
                cur_mode = _active_mode(setup)
                if cur_mode not in avail_modes:
                    cur_mode = avail_modes[0]
                cur_idx = avail_modes.index(cur_mode)
                delta = -1 if key == "shift_tab" else 1
                new_mode = avail_modes[(cur_idx + delta) % len(avail_modes)]
                was_puzzle = setup.puzzle_mode
                setup = _switch_to_mode(setup, new_mode)
                if setup.puzzle_mode and not was_puzzle:
                    _load_puzzles_for_day()
                elif not setup.puzzle_mode and was_puzzle:
                    day_puzzles = None
            continue
        if key == "enter":
            if rid.startswith("browse") and setup.puzzle_mode:
                filtered = _filtered()
                page = filtered[
                    setup.puzzle_browse_offset : setup.puzzle_browse_offset + _BROWSER_PAGE
                ]
                try:
                    bi = int(rid.removeprefix("browse"))
                except ValueError:
                    bi = -1
                if 0 <= bi < len(page) and page[bi].catalog_index is not None:
                    _select_index(page[bi].catalog_index)
                if state.is_valid_pair(setup.role_p1, setup.role_p2) and setup.puzzle_index is not None:
                    return setup
                continue
            if can_start and state.is_valid_pair(setup.role_p1, setup.role_p2):
                return setup
            continue

        if rid == "import":
            text = setup.import_text
            cur = max(0, min(import_cursor, len(text)))
            if key == "delete":
                setup = replace(setup, import_text="", resume_board=None)
                import_cursor = 0
                continue
            if key == "left":
                import_cursor = max(0, cur - 1)
                continue
            if key == "right":
                import_cursor = min(len(text), cur + 1)
                continue
            if key == "backspace":
                if cur > 0:
                    setup = _apply_import_text(setup, text[: cur - 1] + text[cur:])
                    import_cursor = cur - 1
                continue
            if key == "space":
                setup, import_cursor = _insert_import(setup, text, cur, " ")
                continue
            if len(key) == 1 and key.isprintable():
                setup, import_cursor = _insert_import(setup, text, cur, key)
                if setup.puzzle_mode and setup.puzzle_index is not None:
                    _refresh_catalog()
                    _select_index(setup.puzzle_index)
                continue
            continue

        if rid == "puzzle_index" and setup.puzzle_mode:
            if key == "backspace":
                setup = replace(
                    setup, puzzle_index_input=setup.puzzle_index_input[:-1]
                )
                index_select_after = None
                continue
            if key.isdigit():
                setup = replace(
                    setup, puzzle_index_input=setup.puzzle_index_input + key
                )
                index_select_after = time.monotonic() + 0.2
                continue
            if key == "space":
                index_select_after = None
                try:
                    idx = int(setup.puzzle_index_input.strip())
                except ValueError:
                    idx = -1
                if 0 <= idx < len(catalog):
                    _select_index(idx)
                continue

        handled = False
        if rid == "puzzle" and key in ("left", "right", "space"):
            if setup.net_mode != "join":
                avail_modes = ("Custom", "Standard") if setup.net_mode == "host" else _MODES
                cur_mode = _active_mode(setup)
                if cur_mode not in avail_modes:
                    cur_mode = avail_modes[0]
                cur_idx = avail_modes.index(cur_mode)
                delta = 1 if key in ("right", "space") else -1
                new_mode = avail_modes[(cur_idx + delta) % len(avail_modes)]
                was_puzzle = setup.puzzle_mode
                setup = _switch_to_mode(setup, new_mode)
                if setup.puzzle_mode and not was_puzzle:
                    _load_puzzles_for_day()
                elif not setup.puzzle_mode and was_puzzle:
                    day_puzzles = None
            handled = True
        elif rid == "puzzle_skip_solved" and key in ("left", "right", "space"):
            setup = replace(
                setup, puzzle_skip_solved=not setup.puzzle_skip_solved
            )
            _load_puzzles_for_day()
            handled = True
        elif rid == "puzzle_day" and key in ("left", "right"):
            assert setup.puzzle_day is not None
            window = _puzzle_day_window()
            idx = (
                window.index(setup.puzzle_day)
                if setup.puzzle_day in window
                else 0
            )
            delta = 1 if key == "right" else -1
            setup = replace(
                setup, puzzle_day=window[(idx + delta) % len(window)]
            )
            _load_puzzles_for_day()
            handled = True
        elif rid == "filter_tier" and key in ("left", "right"):
            setup = replace(
                setup,
                puzzle_filter_tier=_cycle(
                    _FILTER_TIERS,
                    setup.puzzle_filter_tier,
                    1 if key == "right" else -1,
                ),
                puzzle_browse_offset=0,
            )
            handled = True
        elif rid == "filter_variant" and key in ("left", "right"):
            choices = _filter_variant_choices()
            setup = replace(
                setup,
                puzzle_filter_variant=_cycle(
                    choices,
                    setup.puzzle_filter_variant,
                    1 if key == "right" else -1,
                ),
                puzzle_browse_offset=0,
            )
            handled = True
        elif rid == "filter_goal" and key in ("left", "right"):
            setup = replace(
                setup,
                puzzle_filter_goal=_cycle(
                    _FILTER_GOALS,
                    setup.puzzle_filter_goal,
                    1 if key == "right" else -1,
                ),
                puzzle_browse_offset=0,
            )
            handled = True
        elif rid.startswith("browse") and key in ("left", "right", "space"):
            filtered = _filtered()
            if key in ("left", "right") and filtered:
                delta = _BROWSER_PAGE if key == "right" else -_BROWSER_PAGE
                nxt = max(
                    0,
                    min(
                        setup.puzzle_browse_offset + delta,
                        max(0, len(filtered) - _BROWSER_PAGE),
                    ),
                )
                setup = replace(setup, puzzle_browse_offset=nxt)
            elif key == "space":
                page = filtered[
                    setup.puzzle_browse_offset : setup.puzzle_browse_offset
                    + _BROWSER_PAGE
                ]
                try:
                    bi = int(rid.removeprefix("browse"))
                except ValueError:
                    bi = -1
                if 0 <= bi < len(page) and page[bi].catalog_index is not None:
                    _select_index(page[bi].catalog_index)
            handled = True
        elif rid == "puzzle_random" and key in ("left", "right", "space"):
            picked = puzzle_pool.pick_random_index(
                catalog,
                tier=setup.puzzle_filter_tier,  # type: ignore[arg-type]
                skip_solved=setup.puzzle_skip_solved,
                solved=solved,
            )
            if picked is not None:
                _select_index(picked)
            handled = True
        elif rid.startswith("daily") and key in ("left", "right", "space"):
            if day_puzzles:
                i = int(rid.removeprefix("daily"))
                if 0 <= i < len(day_puzzles):
                    setup = apply_puzzle_to_setup(setup, day_puzzles[i])
            handled = True
        elif rid == "normal" and key in ("left", "right", "space"):
            if not setup.puzzle_mode:
                setup = replace(setup, rare_draws=False, mover_advantage=False)
                handled = True
        elif rid == "rare" and key in ("left", "right", "space"):
            if not setup.puzzle_mode:
                setup = replace(setup, rare_draws=True, mover_advantage=False)
                handled = True
        elif rid == "mover" and key in ("left", "right", "space"):
            if not setup.puzzle_mode:
                setup = replace(setup, mover_advantage=True, rare_draws=False)
                handled = True
        elif rid == "net_mode" and key in ("left", "right", "space"):
            _NET_MODES: tuple[str, ...] = ("host", "off", "join")
            delta = -1 if key == "left" else 1
            nxt_mode = _cycle(_NET_MODES, setup.net_mode, delta)
            kw: dict = {"net_mode": nxt_mode}
            if nxt_mode == "host":
                kw["p1_depth"] = None
                kw["p2_depth"] = None
            setup = replace(setup, **kw)  # type: ignore[arg-type]
            if setup.net_mode == "host" and setup.puzzle_mode:
                setup = _switch_to_mode(setup, "Standard")
                day_puzzles = None
            handled = True
            new_ids = _focusable_ids_for(setup, puzzles=day_puzzles)
            if "net_mode" in new_ids:
                focus = new_ids.index("net_mode")
        elif rid == "net_port" and setup.net_mode == "host":
            if key.isdigit():
                candidate = int(str(setup.net_port) + key)
                if 1 <= candidate <= 65535:
                    setup = replace(setup, net_port=candidate)
                handled = True
            elif key == "backspace":
                port_str = str(setup.net_port)[:-1]
                setup = replace(setup, net_port=int(port_str) if port_str else 6543)
                handled = True
        elif rid == "net_addr" and setup.net_mode == "join":
            addr = setup.net_host_addr
            if key == "delete":
                setup = replace(setup, net_host_addr="")
                handled = True
            elif key == "backspace":
                setup = replace(setup, net_host_addr=addr[:-1])
                handled = True
            elif len(key) == 1 and key.isprintable() and key != " ":
                setup = replace(setup, net_host_addr=addr + key)
                handled = True
        elif rid.startswith("variant") and key in ("left", "right", "space"):
            n = int(rid.removeprefix("variant"))
            setup = _apply_variant(setup, n)
            handled = True
        elif rid in ("p1", "p2") and key in ("left", "right") and not setup.puzzle_mode:
            delta = -1 if key == "left" else 1
            cur = setup.p1_depth if rid == "p1" else setup.p2_depth
            nxt = _cycle(_SEAT_CHOICES, cur, delta)
            setup = replace(
                setup, **({"p1_depth": nxt} if rid == "p1" else {"p2_depth": nxt})
            )
            handled = True
        elif rid == "start" and not setup.puzzle_mode:
            if key in ("x", "X", "o", "O", "1", "2", "0"):
                from save_state import stone_char

                mapped = stone_char(key) or key.upper()
                if mapped in ("X", "O"):
                    setup = replace(setup, start_with=setup.start_with + [mapped])
                    handled = True
            elif key == "?":
                setup = replace(setup, start_with=setup.start_with + ["?"])
                handled = True
            elif key in ("backspace",) and setup.start_with:
                setup = replace(setup, start_with=setup.start_with[:-1])
                handled = True
            elif key == "delete":
                setup = replace(setup, start_with=[])
                handled = True
        elif rid.endswith("_4") or rid.endswith("_3"):
            seat = state.P1 if rid.startswith("P1") else state.P2
            length = 4 if rid.endswith("_4") else 3
            role = setup.role_p1 if seat == state.P1 else setup.role_p2
            if key == "left":
                new_role = _nudge_role_field(role, f"{length}_side", -1)
            elif key == "right":
                new_role = _nudge_role_field(role, f"{length}_side", 1)
            elif key == "space":
                new_role = _nudge_role_field(role, f"{length}_anchor", 1)
            else:
                new_role = None
            if new_role:
                if seat == state.P1:
                    setup = replace(setup, role_p1=new_role)
                else:
                    setup = replace(setup, role_p2=new_role)
                handled = True

        if (
            not handled
            and not setup.puzzle_mode
            and len(key) == 1
            and key.isprintable()
        ):
            setup, import_cursor = _insert_import(
                setup, setup.import_text, import_cursor, key
            )
            if "import" in focusable_ids:
                focus = focusable_ids.index("import")
