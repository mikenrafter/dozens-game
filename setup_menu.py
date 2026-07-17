"""Interactive pre-game / rematch setup menu."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field, replace

import state
import theme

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


def _menu_width() -> int:
    """Shared outer width for title / roles / match boxes."""
    art = _TITLE_ART[theme.get().title]
    art_w = max(len(line) for line in art) + 4  # padding inside box
    return max(74, art_w + 2)  # +2 for box borders


def _box(
    title: str, body: list[tuple[str, str, bool]], width: int
) -> list[str]:
    """Draw a titled box. body rows are (id, text, focused)."""
    inner_w = width - 2
    edge = _box_edge()
    inner = _box_inner()
    if title:
        top_label = f" {title} "
    else:
        top_label = ""
    rule = "─" * max(0, inner_w - _vis(top_label))
    lines = [edge + "┌" + top_label + rule + "┐" + RESET]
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


def _title_box(width: int) -> list[str]:
    """Wordmark in an untitled box; every cell is fairway-striped."""
    t = theme.get()
    art_lines = _TITLE_ART[t.title]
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
    variant: int = 1
    start_with: list[str] = field(default_factory=list)
    resume_board: str | None = None
    import_text: str = ""

    def __post_init__(self) -> None:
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
_NAV_KEYS = _ARROW_KEYS | frozenset({"enter", "quit", "esc", "delete", "backspace"})


def _burst_is_import_paste(burst: list[str], focus_id: str) -> bool:
    """True when coalesced keys should land in the import field as one paste."""
    text = _burst_text(burst)
    if not text:
        return False
    n_text = _text_key_count(burst)
    if focus_id == "import" and n_text > 1:
        return True
    if n_text > 5:
        return True
    # Save-string / brand paste even when focus is elsewhere.
    lower = text.lower()
    if any(ch in text for ch in "[]:,+<>"):
        return True
    if lower.startswith(("dozens", "kissytape", "issytape")):
        return True
    if len(text) > 8:
        return True
    return False


_PASTE_SETTLE_S = 0.2
_PASTE_IDLE_S = 0.04
# First glyphs that often open a save paste (brand / bracket).
_PASTE_EDGE = frozenset("KkDdIi<[")


def _should_paste_settle(burst: list[str], focus_id: str) -> bool:
    """Debounce only for pastable text — never for arrows / nav / backspace."""
    if _text_key_count(burst) == 0:
        return False
    if any(k in _NAV_KEYS for k in burst):
        # Mixed text+nav: handle without a blocking settle wait.
        return False
    if _burst_is_import_paste(burst, focus_id):
        return True
    text_keys = [k for k in burst if _is_text_key(k)]
    if len(text_keys) > 1:
        return True
    if len(text_keys) == 1 and text_keys[0] in _PASTE_EDGE:
        return True
    return False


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


def _import_display(text: str, cursor: int, focused: bool) -> str:
    t = theme.get()
    hint = (
        _box_inner()
        + _rgb_fg(*t.fg_dim)
        + " (←/→ cursor · type/paste · Del clear)"
    )
    field = _import_field_style()
    restore = _box_inner()
    if focused:
        cur = max(0, min(cursor, len(text)))
        body = text[:cur] + "▌" + text[cur:]
        if not text:
            body = "▌"
    else:
        body = text if text else "—"
    # Keep a readable minimum field width so empty/short text still shows a wash.
    min_w = max(28, _vis(body) + 2)
    pad = max(0, min_w - _vis(body))
    shown = field + body + (" " * pad) + restore
    return "Import   " + shown + (hint if focused or not text else "")


def prompt_game_setup(initial: GameSetup | None = None) -> GameSetup | None:
    """Fullscreen setup. Returns configured GameSetup, or None on quit."""
    from ui import read_key_burst  # local import avoids cycle

    setup = initial if initial is not None else default_setup()
    focus = 0
    import_cursor = len(setup.import_text)
    pending_keys: list[str] = []
    # Re-apply import text if present so resume fields stay in sync.
    if setup.import_text:
        setup = _apply_import_text(setup, setup.import_text)
        import_cursor = len(setup.import_text)

    while True:
        roles_rows: list[tuple[str, str]] = []
        roles_rows.append(("advanced", f"Advanced   {_check(setup.advanced)}"))

        if setup.advanced:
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
        else:
            for n, (a, b) in state.VARIANTS.items():
                roles_rows.append(
                    (
                        f"variant{n}",
                        f"{_radio(setup.variant == n)} variant{n}  "
                        f"{state.format_role_goals(a, b)}  vs  "
                        f"{state.format_role_goals(b, a)}",
                    )
                )

        # Blank, then Pair (advanced) + Balance with no gap between them.
        roles_rows.append(("_blank_bal", ""))
        if setup.advanced:
            roles_rows.append(
                (
                    "pair",
                    f"Pair  {state.format_role_goals(setup.role_p1, setup.role_p2)}  vs  "
                    f"{state.format_role_goals(setup.role_p2, setup.role_p1)}",
                )
            )
        roles_rows.append(("status", "Balance: " + _pair_status(setup)))

        normal = not setup.rare_draws and not setup.mover_advantage
        match_rows: list[tuple[str, str]] = [
            ("p1", f"P1 (first)   {_seat_label(setup.p1_depth)}"),
            ("p2", f"P2 (second)  {_seat_label(setup.p2_depth)}"),
            ("_blank_start", ""),
            (
                "start",
                "Start-with   "
                + ("".join(setup.start_with) if setup.start_with else "—")
                + "   "
                + _rgb_fg(*theme.get().fg_dim)
                + "(x/o/? · ⌫ · c clear)",
            ),
            ("normal", f"{_radio(normal)} Normal draws"),
            ("rare", f"{_radio(setup.rare_draws)} Rare draws"),
            ("mover", f"{_radio(setup.mover_advantage)} Mover advantage"),
            ("import", _import_display(setup.import_text, import_cursor, False)),
        ]

        focusable_ids = [
            rid
            for rid, _ in roles_rows + match_rows
            if not rid.startswith("_") and rid not in ("status", "pair")
        ]
        if focus >= len(focusable_ids):
            focus = max(0, len(focusable_ids) - 1)
        focus_id = focusable_ids[focus]

        # Refresh import row with cursor when focused.
        match_rows[-1] = (
            "import",
            _import_display(setup.import_text, import_cursor, focus_id == "import"),
        )

        width = _menu_width()
        # Keep blank spacer rows; they render as empty lines inside the box.
        roles_body_final = [
            (rid, text, rid == focus_id) for rid, text in roles_rows
        ]

        match_body: list[tuple[str, str, bool]] = []
        for rid, text in match_rows:
            if rid == "_blank_start":
                match_body.append(("_pad", "", False))
                continue
            match_body.append((rid, text, rid == focus_id))

        lines = [CLEAR + HIDE]
        lines.extend(_title_box(width))
        lines.append("")
        lines.extend(_box("Roles", roles_body_final, width))
        lines.append("")
        lines.extend(_box("Match", match_body, width))
        lines.append("")

        can_start = state.is_valid_pair(setup.role_p1, setup.role_p2)
        t = theme.get()
        enter_hint = (
            _rgb_fg(*t.ok) + "enter   start game" + RESET
            if can_start
            else _rgb_fg(*t.warn) + "enter   (fix pair to start)" + RESET
        )
        lines += [
            "  ↑/↓     move focus",
            "  ←/→     change side / seat / variant / draw",
            "  space   toggle · cycle letter (advanced runs)",
            "  import  ←/→ cursor · type/paste · Del clears",
            f"  {enter_hint}",
            "  q       quit",
            "",
        ]
        sys.stdout.write("\r\n".join(" " + ln for ln in lines) + "\r\n")
        sys.stdout.flush()

        if pending_keys:
            # Drain as one burst so a queued paste tail is not re-split.
            burst = pending_keys
            pending_keys = []
        else:
            # Light coalesce only — paste settle below owns the text wait.
            # Short window so arrow / backspace key-repeat stays responsive.
            burst = read_key_burst(paste_grace_s=0.0, window_s=0.03)

        # Navigation bursts never paste-debounce. Apply repeats in one frame.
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
            continue

        # Paste: collect pastable chars (max 200ms, idle-ends sooner), then redraw.
        # Non-pastable keys abort settle immediately and are handled this frame.
        if _should_paste_settle(burst, focus_id):
            burst, leftover = _settle_burst(burst, _PASTE_SETTLE_S, _PASTE_IDLE_S)
            if _burst_is_import_paste(burst, focus_id) or _burst_text(burst):
                pasted = _burst_text(burst)
                if pasted:
                    setup, import_cursor = _insert_import(
                        setup, setup.import_text, import_cursor, pasted
                    )
                    if "import" in focusable_ids:
                        focus = focusable_ids.index("import")
                        focus_id = "import"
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
                # Non-arrow nav (delete/enter/…) — handle next without re-waiting.
                pending_keys.extend(leftover)
                continue
            if _burst_text(burst):
                continue
            # Settled empty — fall through.

        # Multi-key non-paste: handle first now, queue the rest.
        if len(burst) > 1:
            pending_keys.extend(burst[1:])
            burst = [burst[0]]

        key = burst[0]
        rid = focus_id

        if key == "quit":
            return None
        if key == "up":
            focus = (focus - 1) % len(focusable_ids)
            continue
        if key == "down":
            focus = (focus + 1) % len(focusable_ids)
            continue
        if key == "enter":
            if state.is_valid_pair(setup.role_p1, setup.role_p2):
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
                continue
            continue

        handled = False
        if rid == "normal" and key in ("left", "right", "space"):
            setup = replace(setup, rare_draws=False, mover_advantage=False)
            handled = True
        elif rid == "rare" and key in ("left", "right", "space"):
            setup = replace(setup, rare_draws=True, mover_advantage=False)
            handled = True
        elif rid == "mover" and key in ("left", "right", "space"):
            setup = replace(setup, mover_advantage=True, rare_draws=False)
            handled = True
        elif rid == "advanced" and key in ("left", "right", "space"):
            if setup.advanced:
                setup = _apply_variant(setup, setup.variant)
            else:
                setup = replace(setup, advanced=True)
            handled = True
        elif rid.startswith("variant") and key in ("left", "right", "space"):
            n = int(rid.removeprefix("variant"))
            setup = _apply_variant(setup, n)
            handled = True
        elif rid in ("p1", "p2") and key in ("left", "right"):
            delta = -1 if key == "left" else 1
            cur = setup.p1_depth if rid == "p1" else setup.p2_depth
            nxt = _cycle(_SEAT_CHOICES, cur, delta)
            setup = replace(
                setup, **({"p1_depth": nxt} if rid == "p1" else {"p2_depth": nxt})
            )
            handled = True
        elif rid == "start":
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
            elif key in ("c", "C"):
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

        if not handled and len(key) == 1 and key.isprintable():
            # Stray printable (e.g. leading glyph of a paste) → import field.
            setup, import_cursor = _insert_import(
                setup, setup.import_text, import_cursor, key
            )
            if "import" in focusable_ids:
                focus = focusable_ids.index("import")
