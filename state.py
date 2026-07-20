"""Game seat configuration and turn/board state."""

from __future__ import annotations

import csv
from pathlib import Path

import paths

# Seats in turn order: P1 moves first, P2 second.
P1, P2 = 0, 1

# Inner tokens → (length, anchor letter, side).
# Outer 3(len4) / 4(len3): need that many identical non-overlapping copies.
_LEN4 = {
    "O4": (4, "O", "start"),
    "X4": (4, "X", "start"),
    "4O": (4, "O", "end"),
    "4X": (4, "X", "end"),
}
_LEN3 = {
    "O3": (3, "O", "start"),
    "X3": (3, "X", "start"),
    "3O": (3, "O", "end"),
    "3X": (3, "X", "end"),
}

ROLE_GOALS: dict[str, tuple[tuple[int, str, str], tuple[int, str, str]]] = {
    f"3({a})-4({b})": (_LEN4[a], _LEN3[b])
    for a in ("4O", "4X", "O4", "X4")
    for b in ("3O", "3X", "O3", "X3")
}

# Must match balance_cascade.py (ideal strong share / skew ranking).
_CASCADE_PER_GAP = 0.07

# Draw-resolution modes tested by the balance engines (and shown to players).
DRAW_MODES: tuple[str, ...] = ("neither", "rare", "mover")
DRAW_MODE_LABELS: dict[str, str] = {
    "neither": "normal",
    "rare": "rare",
    "mover": "mover",
}


def draw_mode_flags(mode: str) -> tuple[bool, bool]:
    """(rare_draws, mover_advantage) for a named draw mode."""
    if mode == "rare":
        return True, False
    if mode == "mover":
        return False, True
    if mode == "neither":
        return False, False
    raise ValueError(f"unknown draw mode: {mode!r}")


def active_draw_mode(*, rare_draws: bool = False, mover_advantage: bool = False) -> str:
    """Resolve setup/CLI flags to a cascade draw-mode name."""
    if rare_draws and mover_advantage:
        raise ValueError("rare_draws and mover_advantage are mutually exclusive")
    if rare_draws:
        return "rare"
    if mover_advantage:
        return "mover"
    return "neither"


# Token ↔ (length, anchor, side) for advanced role editing.
_LEN4_TOKEN = {v: k for k, v in _LEN4.items()}
_LEN3_TOKEN = {v: k for k, v in _LEN3.items()}


def goal_token(length: int, anchor: str, side: str) -> str:
    key = (length, anchor, side)
    if length == 4:
        return _LEN4_TOKEN[(length, anchor, side)]
    return _LEN3_TOKEN[(length, anchor, side)]


def role_from_goals(
    len4_anchor: str,
    len4_side: str,
    len3_anchor: str,
    len3_side: str,
) -> str:
    t4 = goal_token(4, len4_anchor, len4_side)
    t3 = goal_token(3, len3_anchor, len3_side)
    return f"3({t4})-4({t3})"


def parse_role_goals(
    role: str,
) -> tuple[tuple[int, str, str], tuple[int, str, str]]:
    return ROLE_GOALS[role]


def roles_overlap(role_a: str, role_b: str) -> bool:
    """True when seats share a (length, anchor, side) goal (contested patterns)."""
    return bool(set(ROLE_GOALS[role_a]) & set(ROLE_GOALS[role_b]))


def _expected_strong_share(gap: int) -> float:
    return 0.50 + _CASCADE_PER_GAP * gap


def _empty_bucket() -> dict[str, int]:
    return {
        "games": 0,
        "draws": 0,
        "wins_a": 0,
        "wins_b": 0,
        "wins_strong": 0,
        "wins_weak": 0,
    }


def _ingest_row(
    store: dict[tuple[str, str], dict[int, dict[str, int]]], r: dict[str, str]
) -> None:
    key = (r["role_a"], r["role_b"])
    gap = int(r["skill_gap"])
    d1, d2 = int(r["depth1"]), int(r["depth2"])
    first, second = r["first_role"], r["second_role"]
    winner = r["winner_role"] or None
    if winner == "":
        winner = None
    bucket = store.setdefault(key, {}).setdefault(gap, _empty_bucket())
    bucket["games"] += 1
    if winner is None:
        bucket["draws"] += 1
        return
    role_a, role_b = key
    if gap == 0:
        if winner == role_a:
            bucket["wins_a"] += 1
        elif winner == role_b:
            bucket["wins_b"] += 1
        return
    strong = first if d1 > d2 else second
    weak = second if d1 > d2 else first
    if winner == strong:
        bucket["wins_strong"] += 1
    elif winner == weak:
        bucket["wins_weak"] += 1


def _load_cascade_pair_stats(
    path: Path | None = None,
) -> tuple[
    dict[str, dict[tuple[str, str], dict[int, dict[str, int]]]],
    dict[str, dict[tuple[str, str], dict[int, dict[str, int]]]],
    frozenset[frozenset[str]],
]:
    """Return (final_by_mode, all_by_mode, unordered_pairs).

    Rows without a `draw_mode` column (legacy CSV) count as ``neither``.
    """
    empty_modes = lambda: {m: {} for m in DRAW_MODES}
    cascade_path = path if path is not None else paths.balance_cascade_csv()
    if not cascade_path.exists():
        return empty_modes(), empty_modes(), frozenset()
    with cascade_path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return empty_modes(), empty_modes(), frozenset()
    final_stage = max(int(r["stage"]) for r in rows)
    final_by_mode: dict[str, dict[tuple[str, str], dict[int, dict[str, int]]]] = (
        empty_modes()
    )
    all_by_mode: dict[str, dict[tuple[str, str], dict[int, dict[str, int]]]] = (
        empty_modes()
    )
    unordered: set[frozenset[str]] = set()
    for r in rows:
        unordered.add(frozenset((r["role_a"], r["role_b"])))
        mode = (r.get("draw_mode") or "neither").strip() or "neither"
        if mode not in all_by_mode:
            all_by_mode[mode] = {}
            final_by_mode[mode] = {}
        _ingest_row(all_by_mode[mode], r)
        if int(r["stage"]) == final_stage:
            _ingest_row(final_by_mode[mode], r)
    return final_by_mode, all_by_mode, frozenset(unordered)


_CASCADE_FINAL_BY_MODE, _CASCADE_ALL_BY_MODE, _VALID_PAIRS = _load_cascade_pair_stats()

# Canonical ranking / variant selection uses the default (neither) draw mode.
_CASCADE_FINAL_STATS = _CASCADE_FINAL_BY_MODE.get("neither", {})
_CASCADE_ALL_STATS = _CASCADE_ALL_BY_MODE.get("neither", {})


def _stats_for_mode(
    draw_mode: str, *, final: bool = False
) -> dict[tuple[str, str], dict[int, dict[str, int]]]:
    store = _CASCADE_FINAL_BY_MODE if final else _CASCADE_ALL_BY_MODE
    return store.get(draw_mode, {})


def _pair_key(
    role_a: str,
    role_b: str,
    store: dict[tuple[str, str], dict[int, dict[str, int]]] | None = None,
) -> tuple[str, str] | None:
    store = _CASCADE_ALL_STATS if store is None else store
    if (role_a, role_b) in store:
        return (role_a, role_b)
    if (role_b, role_a) in store:
        return (role_b, role_a)
    return None


def valid_cascade_pairs() -> frozenset[frozenset[str]]:
    """Unordered role pairs that appear anywhere in the cascade CSV."""
    return _VALID_PAIRS


def is_valid_pair(role_a: str, role_b: str) -> bool:
    """Playable iff the seats share no (length, anchor, side) goal."""
    return not roles_overlap(role_a, role_b)


def partners_for(role: str) -> list[str]:
    out: list[str] = []
    for pair in _VALID_PAIRS:
        if role in pair:
            out.append(next(r for r in pair if r != role))
    return sorted(set(out))


def pair_advantage(
    role_a: str,
    role_b: str,
    depth_a: int | None = None,
    depth_b: int | None = None,
    *,
    draw_mode: str = "neither",
) -> str:
    """Human-readable edge from cascade games for this pair / draw mode."""
    final_store = _stats_for_mode(draw_mode, final=True)
    all_store = _stats_for_mode(draw_mode, final=False)
    key = _pair_key(role_a, role_b, final_store)
    store = final_store
    if key is None:
        key = _pair_key(role_a, role_b, all_store)
        store = all_store
    if key is None:
        return "no cascade data for this pair"
    gaps = store[key]
    csv_a, _csv_b = key
    a_is_csv_a = role_a == csv_a

    d_a = depth_a if depth_a is not None else depth_b
    d_b = depth_b if depth_b is not None else depth_a
    gap = 0 if d_a is None or d_b is None else abs(d_a - d_b)

    b = gaps.get(gap)
    if b is None or b["games"] == 0:
        b = gaps.get(0)
        gap = 0
        if b is None or b["games"] == 0:
            return "no cascade data for this depth gap"

    if gap == 0:
        wa, wb = b["wins_a"], b["wins_b"]
        if not a_is_csv_a:
            wa, wb = wb, wa
        decisive = wa + wb
        if decisive == 0:
            return f"all draws (n={b['games']})"
        if wa == wb:
            return f"even {wa}–{wb} equal-depth"
        if wa > wb:
            edge = (wa - wb) / decisive
            return f"P1 edge +{edge:.0%} ({wa}–{wb} equal-depth)"
        edge = (wb - wa) / decisive
        return f"P2 edge +{edge:.0%} ({wa}–{wb} equal-depth)"

    assert d_a is not None and d_b is not None
    ws, ww = b["wins_strong"], b["wins_weak"]
    decisive = ws + ww
    if decisive == 0:
        return f"all draws at gap {gap} (n={b['games']})"
    strong_share = ws / decisive
    edge = strong_share - 0.5
    who = "P1" if d_a > d_b else "P2"
    return (
        f"{who} deeper: strong wins {ws}–{ww} ({strong_share:.0%}, "
        f"edge {edge:+.0%} vs 50% at gap {gap})"
    )


def pair_advantage_all_modes(
    role_a: str,
    role_b: str,
    depth_a: int | None = None,
    depth_b: int | None = None,
) -> str:
    """Compact `base: … | rare: … | mover: …` line for tables."""
    parts: list[str] = []
    for mode in DRAW_MODES:
        label = DRAW_MODE_LABELS[mode]
        adv = pair_advantage(
            role_a, role_b, depth_a, depth_b, draw_mode=mode
        )
        if adv.startswith("no cascade"):
            parts.append(f"{label}: —")
        else:
            parts.append(f"{label}: {adv}")
    return " | ".join(parts)


_MASK_WILD = "-"  # ASCII fallback for signatures / comparisons (display uses ⋅/♥)
_BIT_STONE = ("O", "X")


def _matches_goal(pattern: str, length: int, anchor: str, side: str) -> bool:
    if len(pattern) != length:
        return False
    key = pattern[0] if side == "start" else pattern[-1]
    return key == anchor


def _enumerate_family(length: int, anchor: str, side: str) -> list[str]:
    """All length-`length` patterns for this anchor/side (O=0, X=1, MSB left)."""
    free = length - 1
    out: list[str] = []
    for i in range(1 << free):
        cells = [_BIT_STONE[(i >> (free - 1 - k)) & 1] for k in range(free)]
        if side == "start":
            out.append(anchor + "".join(cells))
        else:
            out.append("".join(cells) + anchor)
    return out


def _pattern_claimed_by(
    pattern: str, goals: tuple[tuple[int, str, str], ...]
) -> bool:
    length = len(pattern)
    return any(
        goal_len == length and _matches_goal(pattern, goal_len, anchor, side)
        for goal_len, anchor, side in goals
    )


def effective_goal_mask(
    length: int,
    anchor: str,
    side: str,
    other_goals: tuple[tuple[int, str, str], ...] | None = None,
    *,
    wild: str = _MASK_WILD,
) -> str:
    """Tightest pattern mask after dropping patterns the opponent also claims.

    Positions identical across all uncontested family members stay fixed;
    the rest are `wild` (default `-`). Falls back to the naive single-anchor
    mask when `other_goals` is omitted or every pattern is contested.
    """
    if other_goals is None:
        if side == "start":
            return anchor + wild * (length - 1)
        return wild * (length - 1) + anchor

    kept: list[str] = []
    for p in _enumerate_family(length, anchor, side):
        if not _pattern_claimed_by(p, other_goals):
            kept.append(p)
    if not kept:
        if side == "start":
            return anchor + wild * (length - 1)
        return wild * (length - 1) + anchor

    chars: list[str] = []
    for i in range(length):
        seen = {p[i] for p in kept}
        chars.append(seen.pop() if len(seen) == 1 else wild)
    return "".join(chars)


def effective_role_signature(role: str, other: str) -> tuple[str, str]:
    """(len3_mask, len4_mask) for `role` after contestation with `other`."""
    len4, len3 = ROLE_GOALS[role]
    other_goals = ROLE_GOALS[other]
    return (
        effective_goal_mask(*len3, other_goals),
        effective_goal_mask(*len4, other_goals),
    )


def effective_pair_key(
    role_a: str, role_b: str
) -> tuple[tuple[str, str], tuple[str, str]]:
    """Order-independent fingerprint of a contested-filtered matchup."""
    sa = effective_role_signature(role_a, role_b)
    sb = effective_role_signature(role_b, role_a)
    return (sa, sb) if sa <= sb else (sb, sa)


def unique_effective_pairs() -> list[tuple[str, str]]:
    """One canonical (role_a, role_b) per distinct effective matchup.

    Skips pairs that share a (length, anchor, side) goal. Among role-pairs
    that collapse to the same contested-filtered masks, keeps the
    lexicographically smallest canonical ordering.
    """
    best: dict[tuple[tuple[str, str], tuple[str, str]], tuple[str, str]] = {}
    roles = sorted(ROLE_GOALS)
    for i, a in enumerate(roles):
        for b in roles[i + 1 :]:
            if roles_overlap(a, b):
                continue
            key = effective_pair_key(a, b)
            cand = (a, b) if a < b else (b, a)
            prev = best.get(key)
            if prev is None or cand < prev:
                best[key] = cand
    return sorted(best.values())


def _rank_pair_stats(
    by_pair: dict[tuple[str, str], dict[int, dict[str, int]]],
) -> list[tuple[tuple[float, float, float, int], tuple[str, str]]]:
    """Sort pairs best→worst: gap-1 flatness, mean skew, draw rate, games."""
    ranked: list[tuple[tuple[float, float, float, int], tuple[str, str]]] = []
    for pair, gaps in by_pair.items():
        total_games = 0
        total_draws = 0
        skew_weight = 0.0
        skew_sum = 0.0
        gap1_err = 1.0
        for gap, b in gaps.items():
            games = b["games"]
            draws = b["draws"]
            total_games += games
            total_draws += draws
            if gap == 0:
                decisive = b["wins_a"] + b["wins_b"]
                err = (
                    abs(b["wins_a"] - b["wins_b"]) / decisive if decisive else 1.0
                )
            else:
                decisive = b["wins_strong"] + b["wins_weak"]
                if decisive == 0:
                    err = 1.0
                else:
                    share = b["wins_strong"] / decisive
                    err = abs(share - _expected_strong_share(gap))
            skew_sum += err * games
            skew_weight += games
            if gap == 1:
                gap1_err = err
        mean_skew = skew_sum / skew_weight if skew_weight else 1.0
        mean_draw = total_draws / total_games if total_games else 1.0
        ranked.append(((gap1_err, mean_skew, mean_draw, -total_games), pair))
    ranked.sort(key=lambda item: item[0])
    return ranked


def _variants_from_stats(
    primary: dict[tuple[str, str], dict[int, dict[str, int]]],
    fallback: dict[tuple[str, str], dict[int, dict[str, int]]] | None = None,
    n: int = 5,
) -> dict[int, tuple[str, str]]:
    """Rank pairs best→worst; keep `n` distinct effective matchups.

    Role-pairs that collapse to the same contested-filtered masks share one
    variant slot (best-ranked representative wins). `fallback` fills remaining
    slots when `primary` (usually the final cascade stage) lacks enough unique
    effective keys.
    """
    ranked = _rank_pair_stats(primary)
    if fallback is not None:
        have = {pair for _, pair in ranked}
        ranked = ranked + [
            item for item in _rank_pair_stats(fallback) if item[1] not in have
        ]

    seen: set[tuple[tuple[str, str], tuple[str, str]]] = set()
    out: dict[int, tuple[str, str]] = {}
    for _, pair in ranked:
        key = effective_pair_key(*pair)
        if key in seen:
            continue
        seen.add(key)
        out[len(out) + 1] = pair
        if len(out) >= n:
            break
    return out


# Named win-condition variants (--variantN): distinct effective matchups,
# final cascade stage first, then earlier stages to fill (neither-mode rank).
VARIANTS: dict[int, tuple[str, str]] = _variants_from_stats(
    _CASCADE_FINAL_STATS, _CASCADE_ALL_STATS, n=5
)
# "Classic" – pure-start mirror: each seat aims same-side starts, opposite stones.
# P1 needs 4×(O-start len3) + 3×(X-start len4); P2 is the mirror image.
VARIANTS[6] = ("3(X4)-4(O3)", "3(O4)-4(X3)")

# Full neither-mode ranking across all cascade stages (unique effective keys).
# Includes less-balanced matchups so players still see who has the edge.
ALL_RANKED_PAIRS: list[tuple[str, str]] = list(
    _variants_from_stats(
        _CASCADE_FINAL_STATS, _CASCADE_ALL_STATS, n=10_000
    ).values()
)


def _build_exploration_variants(n: int = 21) -> dict[int, tuple[str, str]]:
    """Distinct effective matchups for puzzle exploration.

    Seeds from curated VARIANTS (preserving slot numbers with normal mode),
    then fills with cascade-ranked valid pairs, then remaining valid pairs.
    """
    from itertools import combinations

    out: dict[int, tuple[str, str]] = dict(VARIANTS)
    seen_eff: set[tuple[tuple[str, str], tuple[str, str]]] = {
        effective_pair_key(*p) for p in out.values()
    }

    seen_eff_all: set[tuple[tuple[str, str], tuple[str, str]]] = set()
    all_pairs: list[tuple[str, str]] = []
    for a, b in combinations(sorted(ROLE_GOALS), 2):
        if not is_valid_pair(a, b):
            continue
        key = effective_pair_key(a, b)
        if key in seen_eff_all:
            continue
        seen_eff_all.add(key)
        all_pairs.append((a, b))

    ranked = [
        pair
        for _, pair in _rank_pair_stats(_CASCADE_FINAL_STATS)
        if is_valid_pair(*pair)
    ]
    ranked_keys = {effective_pair_key(*p) for p in ranked}
    tail = [p for p in all_pairs if effective_pair_key(*p) not in ranked_keys]

    for pair in ranked + tail:
        if len(out) >= n:
            break
        key = effective_pair_key(*pair)
        if key in seen_eff:
            continue
        seen_eff.add(key)
        out[len(out) + 1] = pair

    return out


# Puzzle exploration index: non-overlapping effective matchups only.
EXPLORATION_VARIANTS: dict[int, tuple[str, str]] = _build_exploration_variants(21)


def variant_roles(variant: int) -> tuple[str, str]:
    """Role pair for variant index (exploration table, then curated VARIANTS)."""
    if variant in EXPLORATION_VARIANTS:
        return EXPLORATION_VARIANTS[variant]
    if variant in VARIANTS:
        return VARIANTS[variant]
    raise KeyError(f"unknown variant index {variant}")

# Default seats = best-balanced pair (variant 1).
DEFAULT_ORDER: tuple[str, str] = VARIANTS[1]

ROLE_ALIASES = {
    **{name: name for name in ROLE_GOALS},
    # Convenience / legacy aliases → P1 / P2 defaults.
    "O": DEFAULT_ORDER[0],
    "O34-X43": DEFAULT_ORDER[0],
    "34O-43X": DEFAULT_ORDER[0],
    "X": DEFAULT_ORDER[1],
    "34X-43O": DEFAULT_ORDER[1],
}

NAMES: tuple[str, str] = DEFAULT_ORDER
GOALS: tuple = (
    ROLE_GOALS[DEFAULT_ORDER[0]],
    ROLE_GOALS[DEFAULT_ORDER[1]],
)
SYMBOLS = ("X", "O")  # choice index 0 → X, 1 → O
NEED = {3: 4, 4: 3}  # run length -> identical non-overlapping copies to win
DEFAULT_BOT_VBOT_PAUSE_MS = 2000
_WILD = "\u22c5"  # ⋅


def _active_wild() -> str:
    """Theme wild for run cells (⋅ default; ♥ under --kissy)."""
    try:
        import theme

        return theme.get().wild
    except Exception:
        return _WILD


def format_goal(
    length: int,
    anchor: str,
    side: str,
    *,
    wild: str | None = None,
    other_goals: tuple[tuple[int, str, str], ...] | None = None,
) -> str:
    """Fixed 10-char cell including parens.

    Free cells use the theme wild (⋅ golf / ♥ kissy). With `other_goals`,
    fixed letters reflect the uncontested family (e.g. variant 1 P1 len4 →
    `(3  X⋅⋅Os)`). Without an opponent, classic start/end padding:
      (3  ⋅⋅⋅@s) / (3 @⋅⋅⋅ s) / (4   ⋅⋅@s) / (4  @⋅⋅ s)
    """
    n = NEED[length]
    fill = wild if wild is not None else _active_wild()
    if other_goals is not None:
        mask = effective_goal_mask(
            length, anchor, side, other_goals, wild=fill
        )
        # Inner width 8: "{n}{spaces}{mask}s"
        spaces = 6 - len(mask)
        if spaces < 0:
            raise RuntimeError(f"goal mask too long: {mask!r}")
        inner = f"{n}{' ' * spaces}{mask}s"
        cell = f"({inner})"
        if len(cell) != 10:
            raise RuntimeError(f"goal cell width {len(cell)} != 10: {cell!r}")
        return cell

    dots = fill * (length - 1)
    if side == "start":
        if length == 4:
            inner = f"{n} {anchor}{dots} s"  # "3 O⋅⋅⋅ s"
        else:
            inner = f"{n}  {anchor}{dots} s"  # "4  O⋅⋅ s"
    else:
        if length == 4:
            inner = f"{n}  {dots}{anchor}s"  # "3  ⋅⋅⋅Os"
        else:
            inner = f"{n}   {dots}{anchor}s"  # "4   ⋅⋅Os"
    cell = f"({inner})"
    if len(cell) != 10:
        raise RuntimeError(f"goal cell width {len(cell)} != 10: {cell!r}")
    return cell


def format_role_goals(
    role: str,
    other_role: str | None = None,
    *,
    wild: str | None = None,
) -> str:
    """e.g. variant 1 vs partner → '(4   ⋅⋅Os) (3  X⋅⋅Os)'."""
    len4, len3 = ROLE_GOALS[role]
    other = ROLE_GOALS[other_role] if other_role is not None else None
    # Length-3 goal (need 4) first, then length-4 goal (need 3).
    return (
        f"{format_goal(*len3, wild=wild, other_goals=other)} "
        f"{format_goal(*len4, wild=wild, other_goals=other)}"
    )


def format_variants_table() -> str:
    """CLI help: curated --variantN rows, then remaining cascade matchups.

    Advantages are shown for base / rare-draws / mover-advantage modes when
    cascade data exists for that mode (legacy CSVs only populate ``base``).
    """
    if not ALL_RANKED_PAIRS and not VARIANTS:
        return ""

    variant_of = {pair: n for n, pair in VARIANTS.items()}
    # Prefer VARIANTS seating when the same effective key appears in both.
    by_key: dict[
        tuple[tuple[str, str], tuple[str, str]], tuple[str, str]
    ] = {}
    ordered: list[tuple[str, str]] = []
    for pair in list(VARIANTS.values()) + ALL_RANKED_PAIRS:
        key = effective_pair_key(*pair)
        if key in by_key:
            continue
        by_key[key] = pair
        ordered.append(pair)

    lines = [
        "Balanced matchups (best → worst; advantages: base | rare | mover):",
    ]
    for pair in ordered:
        a, b = pair
        n = variant_of.get(pair)
        flag = f"--variant{n}" if n is not None else "(cascade)"
        left = format_role_goals(a, b)
        right = format_role_goals(b, a)
        adv = pair_advantage_all_modes(a, b)
        lines.append(f"  {flag}  {left}  vs  {right}")
        lines.append(f"           {adv}")
    return "\n".join(lines)


# Per-game dynamic pattern blacklist (used by --rare-draws).
# When a pattern is ignored, it cannot contribute to runs/wins/census.
IGNORED_PATTERNS: set[str] = set()

# Sentinel: a simultaneous win (both seats satisfy their win condition on the
# same move). By default this is a draw, regardless of who moved. Distinct from
# both a real seat index (0/1) and None (no result yet, game continues).
# With `MOVER_ADVANTAGE`, `winner_of` awards that seat to the mover instead.
DRAW: int = -1

# When True, a simultaneous win is awarded to the player who just moved.
# Mutually exclusive with --rare-draws at the CLI / setup layer.
MOVER_ADVANTAGE: bool = False

# When True, simultaneous wins blacklist their patterns and play continues
# (see apply_move). Bots read this so search can pass through those states.
RARE_DRAWS: bool = False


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
    """Counterpart when only one seat's role is given via --p1/--p2.

    Prefers completing one of the curated pairs (variant 1 first, since
    that's the new default, then the legacy default pair) before falling
    back to any other known role.
    """
    for pair in VARIANTS.values():
        if role == pair[0]:
            return pair[1]
        if role == pair[1]:
            return pair[0]
    for name in ROLE_GOALS:
        if name != role:
            return name
    raise RuntimeError("no other role")


def other(player: int) -> int:
    return P2 if player == P1 else P1


def game_from_prefix(prefix: list[str]) -> tuple[list[str], int, int | None]:
    """Opening state after pre-placed stones (P1 placed index 0, then P2, …)."""
    board = list(prefix)
    turn = P1 if len(board) % 2 == 0 else P2
    if not board:
        return board, turn, None
    from win import winner_of

    last_mover = P1 if len(board) % 2 == 1 else P2
    return board, turn, winner_of("".join(board), last_mover)


def apply_move(
    board: list[str],
    turn: int,
    choice: int,
    rare_draws: bool = False,
    mover_advantage: bool | None = None,
) -> tuple[int, int | None]:
    """Append the chosen symbol. Returns (next_turn, result).

    result is a seat (0/1) on a decisive win, `DRAW` on a simultaneous win
    (both seats satisfied their win condition on this move), or None if the
    game continues.

    With `rare_draws`, a simultaneous win doesn't end the game outright: the
    exact pattern(s) that completed each seat's win are blacklisted (see
    `IGNORED_PATTERNS`) and re-checked — if that resolves to a single winner
    or no winner, play continues from here; if ties keep recurring until every
    countable pattern is exhausted, it settles into a genuine (robust) draw.

    With mover advantage (see `MOVER_ADVANTAGE`), a simultaneous win is awarded
    to `turn` instead of drawing. Mutually exclusive with `rare_draws`.
    """
    from win import winner_of, winning_patterns

    adv = MOVER_ADVANTAGE if mover_advantage is None else mover_advantage
    if rare_draws and adv:
        raise ValueError("rare_draws and mover_advantage are mutually exclusive")

    board.append(SYMBOLS[choice])
    board_s = "".join(board)

    w = winner_of(board_s, turn, mover_advantage=adv)
    while w == DRAW and rare_draws:
        pats = set(winning_patterns(board_s, turn)) | set(
            winning_patterns(board_s, other(turn))
        )
        new = pats - IGNORED_PATTERNS
        if not new:
            break  # nothing left to ignore — robust draw
        IGNORED_PATTERNS.update(new)
        w = winner_of(board_s, turn, mover_advantage=False)

    if w == DRAW:
        return other(turn), DRAW
    if w is not None:
        return turn, w
    return other(turn), None


def play_instant(
    bots: dict[int, int],
    max_moves: int = 128,
    *,
    rare_draws: bool = False,
    mover_advantage: bool = False,
    max_epochs: int = 64,
    start_with: list[str] | None = None,
) -> tuple[str, int | None]:
    """Play bot vs bot with no UI/delays.

    Returns (board, winner_seat). winner_seat is None on any draw: a genuine
    stalemate (no win by max_moves) or — once `rare_draws` exhausts every
    tied/simultaneous-win pattern — a robust draw reached early.
    """
    from bots import bot_choose
    from win import best_pattern, is_contested

    global MOVER_ADVANTAGE
    global RARE_DRAWS

    if rare_draws and mover_advantage:
        raise ValueError("rare_draws and mover_advantage are mutually exclusive")

    def enumerate_family(length: int, anchor: str, side: str) -> list[str]:
        # O=0, X=1 over free cells, leftmost free cell is MSB.
        bit_stone = ("O", "X")
        free = length - 1
        n = 1 << free
        out: list[str] = []
        for i in range(n):
            cells = [bit_stone[(i >> (free - 1 - k)) & 1] for k in range(free)]
            if side == "start":
                out.append(anchor + "".join(cells))
            else:
                out.append("".join(cells) + anchor)
        return out

    def countable_patterns_for_current_roles() -> set[str]:
        pats: set[str] = set()
        for player in (P1, P2):
            for length, anchor, side in GOALS[player]:
                for p in enumerate_family(length, anchor, side):
                    if not is_contested(p):
                        pats.add(p)
        return pats

    prev_ignored = set(IGNORED_PATTERNS)
    prev_adv = MOVER_ADVANTAGE
    prev_rare = RARE_DRAWS
    try:
        IGNORED_PATTERNS.clear()
        MOVER_ADVANTAGE = mover_advantage
        RARE_DRAWS = rare_draws
        countable_all = countable_patterns_for_current_roles() if rare_draws else set()

        board, turn, prefix_winner = game_from_prefix(start_with or [])
        if prefix_winner is not None:
            return "".join(board), None if prefix_winner == DRAW else prefix_winner
        epochs = 0
        while True:
            for _ in range(max_moves):
                choice = bot_choose("".join(board), turn, bots[turn])
                turn, winner = apply_move(
                    board,
                    turn,
                    choice,
                    rare_draws=rare_draws,
                    mover_advantage=mover_advantage,
                )
                if winner == DRAW:
                    return "".join(board), None
                if winner is not None:
                    return "".join(board), winner

            # Would-be draw at this move horizon (no winner, no simultaneous win).
            if not rare_draws:
                return "".join(board), None

            epochs += 1
            if epochs >= max_epochs:
                return "".join(board), None

            board_s = "".join(board)

            # Ignore "tied" best patterns at this state: for each length, if both
            # seats have equal progress ratio for their best pattern, ignore both.
            newly_ignored: set[str] = set()
            for length in (3, 4):
                g1 = next(g for g in GOALS[P1] if g[0] == length)
                g2 = next(g for g in GOALS[P2] if g[0] == length)
                p1, spans1 = best_pattern(board_s, *g1)
                p2, spans2 = best_pattern(board_s, *g2)
                if p1 is None or p2 is None:
                    continue
                r1 = len(spans1) / NEED[length]
                r2 = len(spans2) / NEED[length]
                if r1 == r2:
                    if p1 not in IGNORED_PATTERNS:
                        newly_ignored.add(p1)
                    if p2 not in IGNORED_PATTERNS:
                        newly_ignored.add(p2)

            if newly_ignored:
                IGNORED_PATTERNS.update(newly_ignored)

            # Robust draw: no more countable patterns left to score, or no new ties.
            if not newly_ignored or IGNORED_PATTERNS.issuperset(countable_all):
                return board_s, None
    finally:
        IGNORED_PATTERNS.clear()
        IGNORED_PATTERNS.update(prev_ignored)
        MOVER_ADVANTAGE = prev_adv
        RARE_DRAWS = prev_rare
