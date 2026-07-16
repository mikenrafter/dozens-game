"""Command-line interface."""

from __future__ import annotations

import argparse
import os
import random
import sys
from dataclasses import dataclass

import state
from state import play_instant
from ui import CTRL_COL, play, seat_label, seat_name


@dataclass
class BotSpec:
    role: str | None = None  # canonical role name, or None
    depth: int | None = None  # ply depth, or None → random 3..9


def random_depth() -> int:
    return random.randint(3, 9)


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
        if key not in state.ROLE_ALIASES:
            raise ValueError(f"role must be O34-X43 or 34X-43O, got {role_s!r}")
        role = state.ROLE_ALIASES[key]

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
        roles = list(state.DEFAULT_ORDER)
    elif roles[0] is None:
        roles[0] = state.other_role(roles[1])  # type: ignore[arg-type]
    elif roles[1] is None:
        roles[1] = state.other_role(roles[0])
    state.set_seat_roles(roles[0], roles[1])  # type: ignore[arg-type]

    bots: dict[int, int] = {}
    if specs[0] is not None:
        bots[state.P1] = (
            specs[0].depth if specs[0].depth is not None else random_depth()
        )
    if specs[1] is not None:
        bots[state.P2] = (
            specs[1].depth if specs[1].depth is not None else random_depth()
        )
    human: int | None = (
        state.other(next(iter(bots))) if len(bots) == 1 else None
    )
    return bots, human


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
            print(
                "error: --instant requires --p1 and --p2 bot definitions",
                file=sys.stderr,
            )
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
        for p in (state.P1, state.P2):
            print(f"  {seat_name(p, bots)}", file=sys.stderr)

    play(bots=bots, human=human, pause_ms=pause_ms)
