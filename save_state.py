"""Compact game-state encode / decode for copy, paste, and --resume."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

import state
import theme

# Manual tape stones: 0oO2 → O, 1xX → X
_STONE_MAP = {
    "0": "O",
    "o": "O",
    "O": "O",
    "2": "O",
    "1": "X",
    "x": "X",
    "X": "X",
}

_ROLE_RE = re.compile(
    r"3\s*\(\s*([XO4]{2})\s*\)\s*-\s*4\s*\(\s*([XO3]{2})\s*\)"
    r"(?:\s*:\s*(\d))?",
    re.IGNORECASE,
)
_COMPACT_BOARD_RE = re.compile(
    r"(\d+)\s*:\s*(\d+)\s*:\s*(\d+)\s*\+\s*(\d+)\s*:\s*(\d+)"
)
_DRAW_RE = re.compile(r"(?<![A-Za-z0-9])([RMN])(?![A-Za-z0-9])", re.IGNORECASE)
_BRAND_RE = re.compile(r"^\s*<?\s*(DOZENS|KISSYTAPE)\s*>?", re.IGNORECASE)

_UNSET: Any = object()


@dataclass
class ParsedSave:
    """Partial or full save. Missing fields stay None / empty."""

    board: str | None = None
    start_with: list[str] | None = None
    role_p1: str | None = None
    role_p2: str | None = None
    p1_depth: Any = _UNSET  # unset sentinel; None = human
    p2_depth: Any = _UNSET
    draw_mode: str | None = None  # neither | rare | mover
    brand: str | None = None  # DOZENS | KISSYTAPE
    raw_board_enc: str | None = None
    mode: str = "S"  # S = standard, P = puzzle
    puzzle_index: int | None = None
    puzzle_tier: str | None = None


def detect_brand(text: str) -> str | None:
    """Return DOZENS / KISSYTAPE if the save opens with that brand name."""
    m = _BRAND_RE.match(text or "")
    if not m:
        return None
    name = m.group(1).upper()
    return "KISSYTAPE" if name == "KISSYTAPE" else "DOZENS"

def stone_char(ch: str) -> str | None:
    return _STONE_MAP.get(ch)


def parse_stone_string(text: str) -> str | None:
    """Accept mixed x/o/0/1/2; return XO board or None if empty."""
    stones: list[str] = []
    for ch in text:
        mapped = stone_char(ch)
        if mapped is None:
            continue
        stones.append(mapped)
    return "".join(stones) if stones else None


def _bits_to_dec(bits: str) -> tuple[int, int]:
    """Return (leading_O_count, decimal of remaining bitstring). O=0, X=1."""
    if not bits:
        return 0, 0
    binary = "".join("1" if c == "X" else "0" for c in bits)
    lead = 0
    while lead < len(binary) and binary[lead] == "0":
        lead += 1
    rest = binary[lead:]
    return lead, (int(rest, 2) if rest else 0)


def _qmask_dec(start_with: list[str]) -> int:
    if not start_with:
        return 0
    bits = "".join("1" if ch == "?" else "0" for ch in start_with)
    return int(bits, 2) if bits else 0


def _qmask_to_template(mask_dec: int, length: int, resolved: str) -> list[str]:
    if length <= 0:
        return []
    bits = bin(mask_dec)[2:].zfill(length)[-length:]
    out: list[str] = []
    for i, bit in enumerate(bits):
        if bit == "1":
            out.append("?")
        else:
            out.append(resolved[i] if i < len(resolved) else "X")
    return out


def encode_board(board: str, start_with: list[str] | None = None) -> str:
    """Compact board encoding: startLead:startDec:qMask+postLead:postDec."""
    template = list(start_with or [])
    n = min(len(template), len(board))
    template = template[:n]
    start = board[:n]
    post = board[n:]
    s_lead, s_dec = _bits_to_dec(start)
    q_dec = _qmask_dec(template)
    p_lead = 0
    while p_lead < len(post) and post[p_lead] == "O":
        p_lead += 1
    rest = post[p_lead:]
    if rest:
        p_dec = int("".join("1" if c == "X" else "0" for c in rest), 2)
    else:
        p_dec = 0
    return f"{s_lead}:{s_dec}:{q_dec}+{p_lead}:{p_dec}"


def decode_compact_board(enc: str) -> tuple[str, list[str]] | None:
    """Return (board, start_with template) or None."""
    m = _COMPACT_BOARD_RE.fullmatch(enc.strip())
    if not m:
        return None
    s_lead, s_dec, q_dec, p_lead, p_dec = (int(x) for x in m.groups())
    start_bits = bin(s_dec)[2:] if s_dec else ""
    start_bin = ("0" * s_lead) + start_bits
    q_bits = bin(q_dec)[2:] if q_dec else ""
    start_len = max(len(start_bin), len(q_bits), s_lead)
    if len(start_bin) < start_len:
        start_bin = start_bin.zfill(start_len)
    start = "".join("X" if b == "1" else "O" for b in start_bin)
    template = _qmask_to_template(q_dec, len(start), start)

    post_rest_bits = bin(p_dec)[2:] if p_dec else ""
    post = ("O" * p_lead) + "".join(
        "X" if b == "1" else "O" for b in post_rest_bits
    )
    return start + post, template


_MODE_RE = re.compile(r"(?<![A-Za-z0-9])([SP])\s*\]\s*$", re.IGNORECASE)
_PUZZLE_SAVE_RE = re.compile(
    r"^\s*<?\s*(DOZENS|KISSYTAPE)\s*>?\s+Puzzle\s*\[\s*(\d+)\s*,\s*"
    r"(hard|medium|easy|\d+)\s*\]\s*$",
    re.IGNORECASE,
)


def encode_puzzle_save(*, catalog_index: int, tier: str) -> str:
    """State-bar line for puzzle mode: ``Dozens Puzzle [<index>, <difficulty>]``."""
    brand = "Kissytape" if theme.get().title == "KISSYTAPE" else "Dozens"
    return f"{brand} Puzzle [{int(catalog_index)}, {tier}]"


def encode_save(
    *,
    board: str,
    start_with: list[str] | None,
    role_p1: str,
    role_p2: str,
    p1_depth: int | None,
    p2_depth: int | None,
    rare_draws: bool = False,
    mover_advantage: bool = False,
    puzzle_mode: bool = False,
    puzzle_index: int | None = None,
    puzzle_tier: str | None = None,
) -> str:
    brand = "Kissytape" if theme.get().title == "KISSYTAPE" else "Dozens"
    if puzzle_mode and puzzle_index is not None and puzzle_tier is not None:
        return encode_puzzle_save(catalog_index=puzzle_index, tier=puzzle_tier)

    enc = encode_board(board, start_with)

    def seat(role: str, depth: int | None) -> str:
        return role if depth is None else f"{role}:{depth}"

    draw = state.active_draw_mode(
        rare_draws=rare_draws, mover_advantage=mover_advantage
    )
    draw_ch = {"neither": "N", "rare": "R", "mover": "M"}[draw]
    mode_ch = "P" if puzzle_mode else "S"
    return (
        f"{brand} [{enc}, {seat(role_p1, p1_depth)}, "
        f"{seat(role_p2, p2_depth)}, {draw_ch}, {mode_ch}]"
    )


def parse_save(text: str) -> ParsedSave:
    """Permissive parse; apply whatever is present."""
    result = ParsedSave()
    if not text or not text.strip():
        return result

    cleaned = text.strip()
    result.brand = detect_brand(cleaned)

    puzzle_m = _PUZZLE_SAVE_RE.match(cleaned)
    if puzzle_m:
        name = puzzle_m.group(1).upper()
        result.brand = "KISSYTAPE" if name == "KISSYTAPE" else "DOZENS"
        result.mode = "P"
        result.puzzle_index = int(puzzle_m.group(2))
        tier_tok = puzzle_m.group(3).lower()
        if tier_tok in ("hard", "medium", "easy"):
            result.puzzle_tier = tier_tok
        else:
            result.puzzle_tier = None  # numeric difficulty score — index is enough
        return result

    cm = _COMPACT_BOARD_RE.search(cleaned)
    if cm:
        enc = cm.group(0)
        decoded = decode_compact_board(enc)
        if decoded:
            result.board, result.start_with = decoded
            result.raw_board_enc = enc

    mode_m = _MODE_RE.search(cleaned)
    if mode_m:
        result.mode = mode_m.group(1).upper()
        cleaned_for_draw = cleaned[: mode_m.start(1)] + cleaned[mode_m.end(1) :]
    else:
        result.mode = "S"
        cleaned_for_draw = cleaned

    draw_matches = list(_DRAW_RE.finditer(cleaned_for_draw))
    if draw_matches:
        ch = draw_matches[-1].group(1).upper()
        result.draw_mode = {"R": "rare", "M": "mover", "N": "neither"}[ch]

    roles_found: list[tuple[str, int | None]] = []
    for m in _ROLE_RE.finditer(cleaned):
        inner4, inner3, depth_s = m.group(1).upper(), m.group(2).upper(), m.group(3)
        role = f"3({inner4})-4({inner3})"
        if role not in state.ROLE_GOALS:
            continue
        depth = int(depth_s) if depth_s is not None else None
        roles_found.append((role, depth))
    if len(roles_found) >= 1:
        result.role_p1 = roles_found[0][0]
        result.p1_depth = roles_found[0][1]
    if len(roles_found) >= 2:
        result.role_p2 = roles_found[1][0]
        result.p2_depth = roles_found[1][1]

    if result.board is None:
        plus = re.search(
            r"([xXoO012?]+)\s*\+\s*([xXoO012]*)",
            cleaned,
        )
        if plus:
            template: list[str] = []
            resolved: list[str] = []
            for ch in plus.group(1):
                if ch == "?":
                    template.append("?")
                    resolved.append("X")
                else:
                    s = stone_char(ch)
                    if s is None:
                        continue
                    template.append(s)
                    resolved.append(s)
            post = parse_stone_string(plus.group(2)) or ""
            if resolved or post:
                result.board = "".join(resolved) + post
                result.start_with = template
        else:
            stripped = _COMPACT_BOARD_RE.sub(" ", cleaned)
            stripped = _ROLE_RE.sub(" ", stripped)
            stripped = _DRAW_RE.sub(" ", stripped)
            stones = parse_stone_string(stripped)
            if stones:
                result.board = stones

    return result


def apply_parsed_to_setup(setup: Any, parsed: ParsedSave) -> Any:
    """Return updated GameSetup with whatever fields parsed successfully."""
    if parsed.brand and parsed.brand != theme.get().title:
        theme.enable_kissy(parsed.brand == "KISSYTAPE")

    kwargs: dict[str, Any] = {}
    if parsed.puzzle_index is not None:
        kwargs["puzzle_mode"] = True
        kwargs["puzzle_index"] = parsed.puzzle_index
        kwargs["advanced"] = False
        if parsed.puzzle_tier is not None:
            kwargs["puzzle_tier"] = parsed.puzzle_tier
            kwargs["puzzle_filter_tier"] = parsed.puzzle_tier
        kwargs["puzzle_index_input"] = str(parsed.puzzle_index)
        # Paste places the user in puzzle mode without starting play.
        kwargs["resume_board"] = None
        return replace(setup, **kwargs)

    if parsed.role_p1 is not None:
        kwargs["role_p1"] = parsed.role_p1
        kwargs["advanced"] = True
    if parsed.role_p2 is not None:
        kwargs["role_p2"] = parsed.role_p2
        kwargs["advanced"] = True
    if parsed.p1_depth is not _UNSET:
        kwargs["p1_depth"] = parsed.p1_depth
    if parsed.p2_depth is not _UNSET:
        kwargs["p2_depth"] = parsed.p2_depth
    if parsed.draw_mode is not None:
        rare, mover = state.draw_mode_flags(parsed.draw_mode)
        kwargs["rare_draws"] = rare
        kwargs["mover_advantage"] = mover
    if parsed.start_with is not None:
        kwargs["start_with"] = list(parsed.start_with)
    if parsed.board is not None:
        kwargs["resume_board"] = parsed.board
    if not kwargs:
        return setup
    return replace(setup, **kwargs)
