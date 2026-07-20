"""Command-line interface."""

from __future__ import annotations

import argparse
import os
import random
import sys
from dataclasses import dataclass

import state
from state import play_instant
from ui import MIN_TERMINAL_COLS, play, seat_label

# ANSI styling for the how-to-play blurb (help output only).
_HTP_RESET = "\033[0m"
_HTP_BOLD = "\033[1m"
_HTP_UNDER = "\033[4m"
_HTP_RED = "\033[31m"
_HTP_HEADING = _HTP_BOLD + _HTP_UNDER + _HTP_RED + "HOW TO PLAY: " + _HTP_RESET

ROLE_FORM = "3(X4/4X/O4/4O)-4(O3/X3/3O/3X)"
ROLE_HELP = (
    f"ROLE is {ROLE_FORM} (or legacy alias O/X); ignored when --variantN is passed; "
    "no :depth → human player"
)

HOW_TO_PLAY = f"""{_HTP_HEADING}Dozens is a local 2-player run-building game on one shared,
left-to-right tape. Either seat may place X or O on each turn; there is no undo.

Win conditions (role definitions)
  A role name has two parts: 3(...) and 4(...).
    3(X4/4X/O4/4O)  need 3 identical, non-overlapping 4-stone runs
    4(O3/X3/3O/3X)  need 4 identical, non-overlapping 3-stone runs
  Inner tokens name the run shape and which end is anchored:
    X4 / O4  4-stone run starting with X / O
    4X / 4O  4-stone run ending with X / O
    X3 / O3  3-stone run starting with X / O
    3X / 3O  3-stone run ending with X / O
  Example: 3(4O)-4(3X) needs three ***O runs and four **X runs.
  Patterns both seats could claim count for neither. If both seats satisfy
  their win on the same move, the game is a draw (unless --mover-advantage
  awards that win to the player who just moved).

Reading the TUI
  Board (left)     The tape so far. Colored segments are runs in the player's
                   best current pattern; each successive run uses a new color.
  Player header    Seat label plus the two goal summaries for that seat.
  Lookahead rows   X rows highlight that seat's 3-run goal; O rows highlight
                   its 4-run goal.
  [x]/[o]          Which symbol that row would play.
  (win)/(won)/(tie) Would win now / already won / tied now or by that move.
  [*] / [ ]        Your X/O selection (active seat only); inactive rows are dim.
  . / .. / ...     Thinking dots on the first row (bots: .→..→... at 400ms,
                   move 300ms after ..., decoy→real in parallel; online: cycles
                   while waiting with random [*] flips).
  Census grids     Below the board: every winning pattern for that seat's
                   3-run and 4-run goals, with occurrence counts.
                   green = 1 away, yellow = 2, red = len-3 only at 3 away,
                   gray = absent, ignored, or len-4 patterns 3+ away.

Controls
  ↑/↓              Select X or O on your turn
  enter/space      Play selected stone; return to setup after game ends

  ←/→              Cycle present runs for both players
  x/1              Play X now
  o/2              Play O now

  C                Copy game state
  q                Quit

CLI quick reference
  --p1/--p2 [ROLE][:depth]  seed setup menu seats (TUI) / required for --instant
  --bot [ROLE][:depth]      seed random bot seats into the setup menu
  --variant1/2/…           seed a balanced pair (see variants table in --help)
  --instant                 bot vs bot, print final sequence only (skips TUI menu)
  --pause MS                delay between bot moves (bot vs bot TUI)
  --rare-draws              seed rare-draws on in the setup menu
  --mover-advantage         seed mover-advantage on (vs --rare-draws)
  --start-with STONE…       seed opening stones into the setup menu
  --resume SAVE             seed / resume from a save string (partial OK)
"""


class DozensArgumentParser(argparse.ArgumentParser):
    """Print a styled how-to-play blurb before the normal --help output."""

    def print_help(self, file: object | None = None) -> None:
        if file is None:
            file = sys.stdout
        print(HOW_TO_PLAY, file=file)  # type: ignore[arg-type]
        table = state.format_variants_table()
        if table:
            print(table, file=file)  # type: ignore[arg-type]
            print(file=file)  # type: ignore[arg-type]
        super().print_help(file)


@dataclass
class BotSpec:
    role: str | None = None  # canonical role name, or None
    depth: int | None = None  # ply depth, or None → human (no bot fallback)


def parse_bot_arg(raw: str) -> BotSpec:
    """Parse a --p1/--p2 value: [ROLE][:depth].

    ROLE is a canonical 3(...)-4(...) name or a legacy O/X alias; it's used
    only when no --variantN flag overrides it (see resolve_p1_p2). No depth
    found → None (that seat is a human player, not a bot with random depth).
    """
    text = raw.strip()
    if ":" in text:
        role_s, depth_s = text.rsplit(":", 1)
    else:
        if text.isdigit():
            role_s, depth_s = "", text
        else:
            role_s, depth_s = text, ""

    role: str | None = None
    if role_s:
        key = role_s.upper()
        if key not in state.ROLE_ALIASES:
            raise ValueError(
                f"role must be {ROLE_FORM} (e.g. 3(O4)-4(X3)) or O/X, got {role_s!r}"
            )
        role = state.ROLE_ALIASES[key]

    depth: int | None = None
    if depth_s:
        depth = int(depth_s)
        if depth < 1:
            raise ValueError(f"depth must be >= 1, got {depth}")

    return BotSpec(role=role, depth=depth)


def resolve_roles(
    role_p1: str | None, role_p2: str | None, variant: int | None
) -> tuple[str, str]:
    if variant is not None:
        return state.VARIANTS[variant]
    if role_p1 is None and role_p2 is None:
        return state.VARIANTS[1]
    if role_p1 is None:
        return state.other_role(role_p2), role_p2  # type: ignore[arg-type]
    if role_p2 is None:
        return role_p1, state.other_role(role_p1)
    return role_p1, role_p2


def assign_random_bots(
    specs: list[BotSpec], variant: int | None
) -> tuple[dict[int, int], int | None]:
    """Place one or two --bot specs on random seats (second fills the other seat)."""
    if len(specs) > 2:
        raise ValueError("at most two --bot flags allowed")
    for spec in specs:
        if spec.depth is None:
            raise ValueError("--bot requires :depth")

    if len(specs) == 1:
        bot_seat = random.choice((state.P1, state.P2))
        human_seat = state.other(bot_seat)
        if bot_seat == state.P1:
            roles = resolve_roles(specs[0].role, None, variant)
        else:
            roles = resolve_roles(None, specs[0].role, variant)
        state.set_seat_roles(roles[0], roles[1])
        return {bot_seat: specs[0].depth}, human_seat

    if random.random() < 0.5:
        p1_spec, p2_spec = specs[0], specs[1]
    else:
        p1_spec, p2_spec = specs[1], specs[0]
    roles = resolve_roles(p1_spec.role, p2_spec.role, variant)
    state.set_seat_roles(roles[0], roles[1])
    return {state.P1: p1_spec.depth, state.P2: p2_spec.depth}, None


def parse_start_with(raws: list[str]) -> list[str]:
    """Parse --start-with tokens into a board prefix (X/O; ? → random)."""
    if not raws:
        return []
    out: list[str] = []
    for raw in raws:
        text = raw.strip().upper()
        if not text:
            raise ValueError("empty --start-with token")
        for ch in text:
            if ch == "?":
                out.append(random.choice(state.SYMBOLS))
            elif ch in ("X", "O"):
                out.append(ch)
            else:
                raise ValueError(
                    f"--start-with stones must be X, O, or ?, got {ch!r} in {raw!r}"
                )
    return out


def resolve_p1_p2(
    p1_raw: str | None,
    p2_raw: str | None,
    bot_raws: list[str] | None,
    variant: int | None,
) -> tuple[dict[int, int], int | None]:
    """Build bots/human from --p1/--p2 or --bot. Omitted seat → human."""
    if bot_raws and (p1_raw is not None or p2_raw is not None):
        raise ValueError("--bot cannot be combined with --p1/--p2")

    if bot_raws:
        specs = [parse_bot_arg(raw) for raw in bot_raws]
        return assign_random_bots(specs, variant)

    specs = (
        parse_bot_arg(p1_raw) if p1_raw is not None else None,
        parse_bot_arg(p2_raw) if p2_raw is not None else None,
    )

    roles = resolve_roles(
        specs[0].role if specs[0] else None,
        specs[1].role if specs[1] else None,
        variant,
    )
    state.set_seat_roles(roles[0], roles[1])

    bots: dict[int, int] = {}
    if specs[0] is not None and specs[0].depth is not None:
        bots[state.P1] = specs[0].depth
    if specs[1] is not None and specs[1].depth is not None:
        bots[state.P2] = specs[1].depth
    human: int | None = (
        state.other(next(iter(bots))) if len(bots) == 1 else None
    )
    return bots, human


def main() -> None:
    import paths

    paths.ensure_runtime_dirs()

    parser = DozensArgumentParser(
        description="Dozens — run-building TUI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    bot_meta = "[ROLE][:depth]"
    parser.add_argument(
        "--p1",
        metavar=bot_meta,
        help=f"first-to-move seat {bot_meta}; {ROLE_HELP}",
    )
    parser.add_argument(
        "--p2",
        metavar=bot_meta,
        help=f"second-to-move seat {bot_meta}; {ROLE_HELP}",
    )
    parser.add_argument(
        "--bot",
        metavar=bot_meta,
        action="append",
        default=[],
        help=(
            f"assign a bot to a random seat ({bot_meta}, depth required); "
            "pass twice for bot vs bot with randomized starting positions"
        ),
    )
    variant_group = parser.add_mutually_exclusive_group()
    for n in state.VARIANTS:
        extra = "; default when no --p1/--p2 role" if n == 1 else ""
        variant_group.add_argument(
            f"--variant{n}",
            action="store_true",
            help=f"(see above table){extra}",
        )
    parser.add_argument(
        "--pause",
        type=int,
        default=state.DEFAULT_BOT_VBOT_PAUSE_MS,
        metavar="MS",
        help=(
            "pause between moves in bot vs bot "
            f"(default {state.DEFAULT_BOT_VBOT_PAUSE_MS} ms)"
        ),
    )
    parser.add_argument(
        "--instant",
        action="store_true",
        help="bot vs bot with no delays; print final sequence and winner",
    )
    draw_mode = parser.add_mutually_exclusive_group()
    draw_mode.add_argument(
        "--rare-draws",
        action="store_true",
        help=(
            "on a would-be draw, ignore the tied leading patterns and keep playing "
            "from that point; only a true draw once every pattern is exhausted "
            "(mutually exclusive with --mover-advantage)"
        ),
    )
    draw_mode.add_argument(
        "--mover-advantage",
        action="store_true",
        help=(
            "on a simultaneous win, award the win to the player who just moved "
            "(mutually exclusive with --rare-draws)"
        ),
    )
    parser.add_argument(
        "--start-with",
        nargs="+",
        metavar="STONE",
        default=[],
        help="pre-place opening stones (X, O, or ? for random); pass any number",
    )
    parser.add_argument(
        "--resume",
        metavar="SAVE",
        default="",
        help="seed / resume from a save string (partial fields OK)",
    )
    net_group = parser.add_mutually_exclusive_group()
    net_group.add_argument(
        "--host",
        metavar="PORT",
        nargs="?",
        const=6543,
        type=int,
        default=None,
        help="listen on PORT (default 6543) for an opponent; display fingerprint",
    )
    net_group.add_argument(
        "--connect",
        metavar="HOST[:PORT]",
        default=None,
        help="connect to HOST[:PORT] (default port 6543) as the joining player",
    )
    # ------------------------------------------------------------------
    # EASTER EGG — intentionally HIDDEN from --help (argparse.SUPPRESS).
    # `--kissy` swaps the default Dozens/golf theme for the red+pink
    # Kissytape theme (KISSYTAPE wordmark, valentine/cupid labels, candy
    # stones, smooch/kissed/admire tags, unicode hearts by the census).
    # Do NOT add a visible help= string here; suppress is the point.
    # ------------------------------------------------------------------
    parser.add_argument(
        "--kissy",
        action="store_true",
        default=False,
        help=argparse.SUPPRESS,  # NOT listed in CLI help — on purpose.
    )
    args = parser.parse_args()

    if args.instant and (args.host is not None or args.connect is not None):
        print("error: --instant cannot be combined with --host/--connect", file=sys.stderr)
        sys.exit(1)

    if args.host is not None and not (1 <= args.host <= 65535):
        print(f"error: invalid port {args.host}", file=sys.stderr)
        sys.exit(1)

    import theme

    theme.enable_kissy(args.kissy)

    variant: int | None = None
    for n in state.VARIANTS:
        if getattr(args, f"variant{n}"):
            variant = n
            break

    pause_ms = 0

    try:
        bots, human = resolve_p1_p2(args.p1, args.p2, args.bot, variant)
        start_with = parse_start_with(args.start_with)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
    if len(bots) == 2:
        pause_ms = args.pause

    if args.instant:
        if len(bots) != 2:
            print(
                "error: --instant requires two bots (--p1/--p2 or two --bot flags)",
                file=sys.stderr,
            )
            sys.exit(1)
        seq, winner = play_instant(
            bots,
            rare_draws=args.rare_draws,
            mover_advantage=args.mover_advantage,
            start_with=start_with,
        )
        print(seq)
        if winner is None:
            print(f"draw ({len(seq)} moves)")
        else:
            import theme

            print(
                theme.get().win_status(
                    seat_label(winner, bots),
                    seat_label(state.other(winner), bots),
                )
            )
        return

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("dozens needs a terminal", file=sys.stderr)
        sys.exit(1)
    try:
        cols = os.get_terminal_size().columns
        if cols < MIN_TERMINAL_COLS:
            print(f"warning: terminal is narrow ({cols} cols)", file=sys.stderr)
    except OSError:
        pass

    from setup_menu import default_setup
    from save_state import apply_parsed_to_setup, parse_save

    # CLI flags seed the setup menu; the TUI is always the place to confirm.
    explicit_roles = bool(args.p1 or args.p2 or args.bot) and variant is None
    p1_depth = bots.get(state.P1)
    p2_depth = bots.get(state.P2)
    if not bots:
        p1_depth, p2_depth = None, 4
    initial = default_setup(
        variant=variant,
        rare_draws=args.rare_draws,
        mover_advantage=args.mover_advantage,
        p1_depth=p1_depth,
        p2_depth=p2_depth,
        role_p1=state.NAMES[state.P1] if explicit_roles else None,
        role_p2=state.NAMES[state.P2] if explicit_roles else None,
        start_with=start_with,
        import_text=args.resume or "",
    )
    if not explicit_roles:
        initial.advanced = False
        if variant is not None:
            initial.variant = variant
            initial.role_p1, initial.role_p2 = state.VARIANTS[variant]
    if args.resume:
        initial = apply_parsed_to_setup(initial, parse_save(args.resume))
        initial.import_text = args.resume

    from dataclasses import replace as _dc_replace
    if args.host is not None:
        initial = _dc_replace(initial, net_mode="host", net_port=args.host)
    elif args.connect is not None:
        initial = _dc_replace(initial, net_mode="join", net_host_addr=args.connect)

    play(initial_setup=initial, pause_ms=pause_ms)
