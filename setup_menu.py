"""Interactive pre-game / rematch setup menu."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field, replace

import state

BOLD = "\033[1m"
RESET = "\033[0m"
CLEAR = "\033[2J\033[H"
HIDE = "\033[?25l"

_DEPTHS = tuple(range(1, 10))
_SEAT_CHOICES: tuple[int | None, ...] = (None, *_DEPTHS)
_SIDES = ("end", "start")
_ANCHORS = ("O", "X")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

# Fairway palette (matches ui.py golf theme).
_BASE = (24, 24, 24)
_SAND = (82, 74, 58)
_GREEN = (46, 72, 48)
_FG = (238, 234, 222)
_FG_DIM = (168, 162, 148)
_ACCENT = (210, 185, 95)  # sand-trap gold
_WARN = (255, 148, 138)
_OK = (155, 255, 168)


def _rgb_fg(r: int, g: int, b: int) -> str:
    return f"\033[38;2;{r};{g};{b}m"


def _rgb_bg(r: int, g: int, b: int) -> str:
    return f"\033[48;2;{r};{g};{b}m"


def _blend(
    base: tuple[int, int, int], tint: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return tuple(int(base[i] + (tint[i] - base[i]) * factor) for i in range(3))  # type: ignore[misc]


_SAND_BG = _blend(_BASE, _SAND, 0.7)
_GREEN_BG = _blend(_BASE, _GREEN, 0.7)
_BOX_BG = _blend(_BASE, _SAND, 0.45)
_BOX_EDGE = _blend(_BASE, _SAND, 0.3)
_BOX_FG = _FG


def _vis(text: str) -> int:
    return len(_ANSI_RE.sub("", text))


def _fairway_style(col: int) -> str:
    bg = _SAND_BG if col % 2 == 0 else _GREEN_BG
    return _rgb_bg(*bg) + _rgb_fg(*_FG)


def _box_inner() -> str:
    return _rgb_bg(*_BOX_BG) + _rgb_fg(*_BOX_FG)


def _box_edge() -> str:
    return _rgb_bg(*_BOX_EDGE) + _rgb_fg(*_BOX_FG)


def _title_art() -> list[str]:
    """Fairway-striped KISSYTAPE wordmark."""
    raw = [
        r"  ██╗  ██╗██╗███████╗███████╗██╗   ██╗████████╗ █████╗ ██████╗ ███████╗",
        r"  ██║ ██╔╝██║██╔════╝██╔════╝╚██╗ ██╔╝╚══██╔══╝██╔══██╗██╔══██╗██╔════╝",
        r"  █████╔╝ ██║███████╗███████╗ ╚████╔╝    ██║   ███████║██████╔╝█████╗  ",
        r"  ██╔═██╗ ██║╚════██║╚════██║  ╚██╔╝     ██║   ██╔══██║██╔═══╝ ██╔══╝  ",
        r"  ██║  ██╗██║███████║███████║   ██║      ██║   ██║  ██║██║     ███████╗",
        r"  ╚═╝  ╚═╝╚═╝╚══════╝╚══════╝   ╚═╝      ╚═╝   ╚═╝  ╚═╝╚═╝     ╚══════╝",
    ]
    out: list[str] = []
    for line in raw:
        parts: list[str] = []
        for i, ch in enumerate(line):
            if ch == " ":
                parts.append(_fairway_style(i) + " ")
            else:
                # Glyphs pop warmer on the fairway stripe beneath.
                warm = _blend(_FG, _ACCENT, 0.35)
                parts.append(_fairway_style(i) + _rgb_fg(*warm) + ch)
        out.append("".join(parts) + RESET)
    tag = (
        _fairway_style(0)
        + _rgb_fg(*_FG_DIM)
        + "   run-building on one shared tape"
        + (" " * 20)
        + RESET
    )
    out.append(tag)
    return out


def _box(
    title: str, body: list[tuple[str, str, bool]], width: int
) -> list[str]:
    """Draw a titled box. body rows are (id, text, focused)."""
    inner_w = width - 2
    edge = _box_edge()
    inner = _box_inner()
    top_label = f" {title} "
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


@dataclass
class GameSetup:
    role_p1: str = ""
    role_p2: str = ""
    p1_depth: int | None = None  # None → human
    p2_depth: int | None = 4
    rare_draws: bool = False
    advanced: bool = False
    variant: int = 1
    start_with: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.role_p1 or not self.role_p2:
            a, b = state.VARIANTS.get(self.variant, state.DEFAULT_ORDER)
            self.role_p1, self.role_p2 = a, b


def default_setup(
    *,
    variant: int | None = None,
    rare_draws: bool = False,
    p1_depth: int | None = None,
    p2_depth: int | None = None,
    role_p1: str | None = None,
    role_p2: str | None = None,
    start_with: list[str] | None = None,
) -> GameSetup:
    v = variant if variant is not None else 1
    if v not in state.VARIANTS:
        v = 1
    a, b = state.VARIANTS[v]
    explicit_roles = role_p1 is not None or role_p2 is not None
    setup = GameSetup(
        role_p1=role_p1 or a,
        role_p2=role_p2 or b,
        p1_depth=p1_depth,
        p2_depth=(
            p2_depth if p2_depth is not None or p1_depth is not None else 4
        ),
        rare_draws=rare_draws,
        advanced=explicit_roles and variant is None,
        variant=v,
        start_with=list(start_with or []),
    )
    # Seed may be invalid in advanced; only force-fix when not advanced.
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
    return "human" if depth is None else f"bot-{depth}"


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
    """Freely cycle a goal field through all 16 roles (may be invalid vs partner)."""
    parts = _role_parts(role)
    options = _SIDES if field.endswith("side") else _ANCHORS
    parts[field] = _cycle(options, parts[field], delta)
    return _rebuild_role(parts)


def _apply_variant(setup: GameSetup, n: int) -> GameSetup:
    a, b = state.VARIANTS[n]
    return replace(setup, variant=n, advanced=False, role_p1=a, role_p2=b)


def _pair_status(setup: GameSetup) -> str:
    """Advantage / warning line (no RESET — box redraw restores style)."""
    if state.roles_overlap(setup.role_p1, setup.role_p2):
        return (
            _rgb_fg(*_WARN)
            + "overlapping win conditions — contested patterns won't count"
        )
    adv = state.pair_advantage(
        setup.role_p1, setup.role_p2, setup.p1_depth, setup.p2_depth
    )
    if adv.startswith("no cascade"):
        return _rgb_fg(*_FG_DIM) + adv
    return _rgb_fg(*_OK) + adv


def prompt_game_setup(initial: GameSetup | None = None) -> GameSetup | None:
    """Fullscreen setup. Returns configured GameSetup, or None on quit."""
    from ui import read_key  # local import avoids cycle at module load

    setup = initial if initial is not None else default_setup()
    focus = 0

    while True:
        # ---- build focusable rows for each section ----
        roles_rows: list[tuple[str, str]] = []
        roles_rows.append(("advanced", f"Advanced   {_check(setup.advanced)}"))

        if setup.advanced:
            for prefix, role in (("P1", setup.role_p1), ("P2", setup.role_p2)):
                parts = _role_parts(role)
                roles_rows.append(
                    (
                        f"{prefix}_4",
                        f"{prefix} 4-stone  side={parts['4_side']:<5}  "
                        f"letter={parts['4_anchor']}  "
                        f"{state.format_goal(4, parts['4_anchor'], parts['4_side'])}",
                    )
                )
                roles_rows.append(
                    (
                        f"{prefix}_3",
                        f"{prefix} 3-stone  side={parts['3_side']:<5}  "
                        f"letter={parts['3_anchor']}  "
                        f"{state.format_goal(3, parts['3_anchor'], parts['3_side'])}",
                    )
                )
            roles_rows.append(
                (
                    "pair",
                    f"Pair  {state.format_role_goals(setup.role_p1)}  vs  "
                    f"{state.format_role_goals(setup.role_p2)}",
                )
            )
        else:
            for n, (a, b) in state.VARIANTS.items():
                roles_rows.append(
                    (
                        f"variant{n}",
                        f"{_radio(setup.variant == n)} variant{n}  "
                        f"{state.format_role_goals(a)}  vs  "
                        f"{state.format_role_goals(b)}",
                    )
                )

        roles_rows.append(("status", "Status  " + _pair_status(setup)))

        match_rows: list[tuple[str, str]] = [
            ("p1", f"P1 (first)   {_seat_label(setup.p1_depth)}"),
            ("p2", f"P2 (second)  {_seat_label(setup.p2_depth)}"),
            (
                "start",
                "Start-with   "
                + ("".join(setup.start_with) if setup.start_with else "—")
                + "   "
                + _rgb_fg(*_FG_DIM)
                + "(x/o/? · ⌫ · c clear)",
            ),
            ("rare", f"Rare draws   {_check(setup.rare_draws)}"),
        ]

        # Focusable = everything except status/pair display rows
        focusable_ids = [
            rid
            for rid, _ in roles_rows + match_rows
            if rid not in ("status", "pair")
        ]
        if focus >= len(focusable_ids):
            focus = max(0, len(focusable_ids) - 1)
        focus_id = focusable_ids[focus]

        width = 74
        roles_body = [
            (rid, text, rid == focus_id) for rid, text in roles_rows
        ]
        match_body = [
            (rid, text, rid == focus_id) for rid, text in match_rows
        ]

        lines = [CLEAR + HIDE, *_title_art(), ""]
        lines.extend(_box("Roles", roles_body, width))
        lines.append("")
        lines.extend(_box("Match", match_body, width))
        lines.append("")

        can_start = state.is_valid_pair(setup.role_p1, setup.role_p2)
        enter_hint = (
            _rgb_fg(*_OK) + "enter   start game" + RESET
            if can_start
            else _rgb_fg(*_WARN) + "enter   (fix pair to start)" + RESET
        )
        lines += [
            "  ↑/↓     move     ←/→  change side / seat / variant",
            "  space   toggle · cycle letter (advanced runs)",
            f"  {enter_hint}",
            "  q       quit",
            "",
        ]
        sys.stdout.write("\r\n".join(" " + ln for ln in lines) + "\r\n")
        sys.stdout.flush()

        key = read_key()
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

        if rid == "rare" and key in ("left", "right", " "):
            setup = replace(setup, rare_draws=not setup.rare_draws)
        elif rid == "advanced" and key in ("left", "right", " "):
            if setup.advanced:
                setup = _apply_variant(setup, setup.variant)
            else:
                setup = replace(setup, advanced=True)
        elif rid.startswith("variant") and key in ("left", "right", " "):
            n = int(rid.removeprefix("variant"))
            setup = _apply_variant(setup, n)
        elif rid in ("p1", "p2") and key in ("left", "right"):
            delta = -1 if key == "left" else 1
            cur = setup.p1_depth if rid == "p1" else setup.p2_depth
            nxt = _cycle(_SEAT_CHOICES, cur, delta)
            setup = replace(
                setup, **({"p1_depth": nxt} if rid == "p1" else {"p2_depth": nxt})
            )
        elif rid == "start":
            if key in ("x", "X", "o", "O"):
                setup = replace(setup, start_with=setup.start_with + [key.upper()])
            elif key == "?":
                setup = replace(setup, start_with=setup.start_with + ["?"])
            elif key in ("backspace", "\x7f", "\b") and setup.start_with:
                setup = replace(setup, start_with=setup.start_with[:-1])
            elif key in ("c", "C"):
                setup = replace(setup, start_with=[])
        elif rid.endswith("_4") or rid.endswith("_3"):
            seat = state.P1 if rid.startswith("P1") else state.P2
            length = 4 if rid.endswith("_4") else 3
            role = setup.role_p1 if seat == state.P1 else setup.role_p2
            if key == "left":
                new_role = _nudge_role_field(role, f"{length}_side", -1)
            elif key == "right":
                new_role = _nudge_role_field(role, f"{length}_side", 1)
            elif key == " ":
                new_role = _nudge_role_field(role, f"{length}_anchor", 1)
            else:
                new_role = None
            if new_role:
                if seat == state.P1:
                    setup = replace(setup, role_p1=new_role)
                else:
                    setup = replace(setup, role_p2=new_role)
