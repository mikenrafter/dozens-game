"""Daily puzzle generation: seeded search under length / starts-with constraints."""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass
from typing import Callable, Literal

import state

try:
    import kissytape_engine as _native
except ImportError:  # pragma: no cover - optional extension
    _native = None

Tier = Literal["hard", "medium", "easy"]
Goal = Literal["win", "lose", "draw"]
DrawMode = Literal["neither", "rare", "mover"]
PhaseName = Literal["early", "mid", "end"]

COLOR_HARD = (220, 60, 60)  # red
COLOR_MEDIUM = (230, 126, 34)  # orange
COLOR_EASY = (241, 196, 15)  # yellow
COLOR_SOLVED = (80, 180, 90)  # unilateral green when solved

_TIER_GAP: dict[Tier, int] = {"hard": 2, "medium": 4, "easy": 3}
# Solution bounds: hard is length-only (any n≥1); medium/easy require at least min.
_TIER_SOLUTION_MAX: dict[Tier, int | None] = {"hard": None, "medium": None, "easy": None}
_TIER_SOLUTION_MIN: dict[Tier, int] = {"hard": 1, "medium": 2, "easy": 4}
# Stop counting once more than this many solutions are found (count runs to 10).
SOLUTION_COUNT_STOP = 9
# Stored value for ≥10 solutions; display via format_solutions() as "9+".
SOLUTIONS_MANY = 10


def clamp_solution_count(n: int) -> int:
    """Cap stored solution count at SOLUTIONS_MANY (displayed as 9+)."""
    return SOLUTIONS_MANY if n >= SOLUTIONS_MANY else n


def format_solutions(n: int) -> str:
    """Format solution count for logs/UI (≥10 → 9+)."""
    return "9+" if n >= SOLUTIONS_MANY else str(n)


def solutions_acceptable(n: int, tier: Tier) -> bool:
    """True when solution count satisfies the tier rule (hard any, medium ≥2, easy ≥4)."""
    if n < _TIER_SOLUTION_MIN[tier]:
        return False
    cap = _TIER_SOLUTION_MAX[tier]
    return cap is None or n <= cap


def count_stop_after(tier: Tier) -> int | None:
    """Early-exit threshold for count_solutions (stop once count exceeds this)."""
    del tier  # same cap for all tiers
    return SOLUTION_COUNT_STOP


def _medium_length_shape(goal: Goal, min_length: int, max_length: int) -> bool:
    """Medium length band: win/draw ≥20, lose ≤20."""
    if goal == "lose":
        return max_length <= 20
    return min_length >= 20


def _tier_solution_placeholder(tier: Tier) -> int:
    """Default `PuzzleSpec.solutions` before counting (always passes shape check)."""
    cap = _TIER_SOLUTION_MAX[tier]
    return cap if cap is not None else _TIER_SOLUTION_MIN[tier]

# Retunable phase depth levels (player:opponent schedules below).
DEPTH_HIGH = 12
DEPTH_MID = 6
DEPTH_LOW = 4

# Per goal: (early, mid, end) each (player_depth, opponent_depth).
PHASE_SCHEDULE: dict[
    Goal, tuple[tuple[int, int], tuple[int, int], tuple[int, int]]
] = {
    "lose": (
        (DEPTH_MID, DEPTH_HIGH),
        (DEPTH_LOW, DEPTH_MID),
        (DEPTH_HIGH, DEPTH_LOW),
    ),
    "win": (
        (DEPTH_LOW, DEPTH_HIGH),
        (DEPTH_MID, DEPTH_LOW),
        (DEPTH_HIGH, DEPTH_MID),
    ),
    "draw": (
        (DEPTH_MID, DEPTH_MID),
        (DEPTH_HIGH, DEPTH_LOW),
        (DEPTH_LOW, DEPTH_MID),
    ),
}


def mid_end_boundary(early_len: int, terminal_len: int) -> int:
    """First board index of endgame (mid occupies the first half of remaining)."""
    return early_len + max(0, terminal_len - early_len) // 2


def phase_at(board_len: int, early_len: int, mid_end: int) -> PhaseName:
    if board_len < early_len:
        return "early"
    if board_len < mid_end:
        return "mid"
    return "end"


def opponent_depths_for_goal(goal: Goal) -> tuple[int, int]:
    """Return (opponent_mid_depth, opponent_end_depth) for live puzzle play."""
    _early, mid, end = PHASE_SCHEDULE[goal]
    return mid[1], end[1]


def depth_for_seat(
    goal: Goal,
    seat: int,
    human_seat: int,
    board_len: int,
    early_len: int,
    mid_end: int,
) -> int:
    """Player/opponent depth for dual-bot search at `board_len`."""
    early, mid, end = PHASE_SCHEDULE[goal]
    pair = {"early": early, "mid": mid, "end": end}[
        phase_at(board_len, early_len, mid_end)
    ]
    return pair[0] if seat == human_seat else pair[1]


def puzzle_bot_depth_at(
    board_len: int, *, mid_end: int, bot_depth_mid: int, bot_depth_end: int
) -> int:
    """Opponent depth during human mid/end play (starts_with already applied)."""
    return bot_depth_mid if board_len < mid_end else bot_depth_end


@dataclass
class PuzzleSpec:
    variant: int
    tier: Tier
    min_length: int
    max_length: int
    starts_with: list[str] | str
    draw_mode: DrawMode
    goal: Goal
    bot_depth: int
    human_seat: int
    role_p1: str
    role_p2: str
    solutions: int
    solved: bool = False
    # Stones after starts_with from the constructing playout (not required at play time).
    witness_suffix: str = ""
    bot_depth_mid: int | None = None
    bot_depth_end: int | None = None
    mid_end: int | None = None
    catalog_index: int | None = None

    def __post_init__(self) -> None:
        if isinstance(self.starts_with, str):
            self.starts_with = list(self.starts_with)
        sched_mid, sched_end = opponent_depths_for_goal(self.goal)
        if self.bot_depth_mid is None:
            self.bot_depth_mid = sched_mid
        if self.bot_depth_end is None:
            self.bot_depth_end = sched_end
        # Display / save-string depth tracks midgame opponent depth.
        self.bot_depth = self.bot_depth_mid
        if self.mid_end is None:
            early = len(self.starts_with)
            self.mid_end = mid_end_boundary(early, self.max_length)

    @property
    def gap(self) -> int:
        return self.max_length - self.min_length

    @property
    def difficulty(self) -> int:
        return difficulty_score(self.solutions, self.gap)

    @property
    def rare_draws(self) -> bool:
        return self.draw_mode == "rare"

    @property
    def mover_advantage(self) -> bool:
        return self.draw_mode == "mover"

    def to_dict(self) -> dict:
        return {
            "variant": self.variant,
            "tier": self.tier,
            "min_length": self.min_length,
            "max_length": self.max_length,
            "starts_with": "".join(self.starts_with),
            "draw_mode": self.draw_mode,
            "goal": self.goal,
            "bot_depth": self.bot_depth,
            "human_seat": self.human_seat,
            "role_p1": self.role_p1,
            "role_p2": self.role_p2,
            "solutions": self.solutions,
            "solved": self.solved,
            "witness_suffix": self.witness_suffix,
            "bot_depth_mid": self.bot_depth_mid,
            "bot_depth_end": self.bot_depth_end,
            "mid_end": self.mid_end,
            "catalog_index": self.catalog_index,
        }

    @classmethod
    def from_dict(cls, d: dict) -> PuzzleSpec:
        mid = d.get("bot_depth_mid")
        end = d.get("bot_depth_end")
        mid_end = d.get("mid_end")
        cat = d.get("catalog_index")
        return cls(
            variant=int(d["variant"]),
            tier=d["tier"],
            min_length=int(d["min_length"]),
            max_length=int(d["max_length"]),
            starts_with=d["starts_with"],
            draw_mode=d["draw_mode"],
            goal=d["goal"],
            bot_depth=int(d["bot_depth"]),
            human_seat=int(d["human_seat"]),
            role_p1=d["role_p1"],
            role_p2=d["role_p2"],
            solutions=int(d["solutions"]),
            solved=bool(d.get("solved", False)),
            witness_suffix=str(d.get("witness_suffix", "")),
            bot_depth_mid=int(mid) if mid is not None else None,
            bot_depth_end=int(end) if end is not None else None,
            mid_end=int(mid_end) if mid_end is not None else None,
            catalog_index=int(cat) if cat is not None else None,
        )


def difficulty_score(solutions: int, gap: int) -> int:
    capped = clamp_solution_count(solutions)
    return capped * gap


def date_seed(day: dt.date) -> str:
    return day.isoformat()


def tier_color(tier: Tier) -> tuple[int, int, int]:
    return {"hard": COLOR_HARD, "medium": COLOR_MEDIUM, "easy": COLOR_EASY}[tier]


def matches_tier_shape(p: PuzzleSpec) -> bool:
    """True when lengths / starts-with / depth / solutions match the tier table."""
    sw = p.starts_with if isinstance(p.starts_with, list) else list(p.starts_with)
    if any(c not in ("X", "O") for c in sw):
        return False
    if not solutions_acceptable(p.solutions, p.tier):
        return False
    if p.gap != _TIER_GAP[p.tier]:
        return False
    sched_mid, sched_end = opponent_depths_for_goal(p.goal)
    if p.bot_depth_mid != sched_mid or p.bot_depth_end != sched_end:
        return False
    if p.mid_end is None or p.mid_end < len(sw):
        return False
    if p.tier == "hard":
        return p.min_length > 30 and 5 <= len(sw) <= 10
    if p.tier == "medium":
        return _medium_length_shape(p.goal, p.min_length, p.max_length) and (
            4 <= len(sw) <= 8
        )
    # easy: strictly between 15 and 20 → lengths 16–19
    return 16 <= p.min_length and p.max_length <= 19 and 3 <= len(sw) <= 6


def plan_day_tiers(day: dt.date) -> list[tuple[int, Tier]]:
    """Assign tiers to variants 1..5: 2 hard, 1–2 medium, remainder easy."""
    rng = random.Random(date_seed(day))
    variants = [1, 2, 3, 4, 5]
    rng.shuffle(variants)
    n_medium = rng.choice((1, 2))
    n_easy = 3 - n_medium
    tiers: list[Tier] = (
        ["hard", "hard"] + ["medium"] * n_medium + ["easy"] * n_easy
    )
    return list(zip(variants, tiers))


def _goal_met(
    result: int | None,
    goal: Goal,
    human_seat: int,
    *,
    length: int | None = None,
    min_length: int | None = None,
    max_length: int | None = None,
) -> bool:
    """Whether `result` at `length` satisfies the puzzle goal.

    Win and lose must land inside [min_length, max_length]. Draw is survive
    to min without a decisive result (ongoing or ``state.DRAW`` in window).
    """
    if goal == "win":
        if result != human_seat:
            return False
    elif goal == "lose":
        if result != state.other(human_seat):
            return False
    else:
        # draw
        if length is None or min_length is None or max_length is None:
            return result == state.DRAW
        if length < min_length or length > max_length:
            return False
        if result in (state.P1, state.P2):
            return False
        return True
    # win / lose: optional length window (required when bounds are provided)
    if length is None or min_length is None or max_length is None:
        return True
    return min_length <= length <= max_length


def is_puzzle_solved(
    *,
    goal: Goal | str,
    human_seat: int,
    winner: int | None,
    length: int,
    min_length: int,
    max_length: int,
) -> bool:
    """True when the position matches the goal inside [min, max].

    For draw, ``winner is None`` (still playing) at length ≥ min_length counts
    as success — the player avoided win/lose before the minimum length.
    """
    return _goal_met(
        winner,
        goal,  # type: ignore[arg-type]
        human_seat,
        length=length,
        min_length=min_length,
        max_length=max_length,
    )


def count_solutions(
    *,
    starts_with: list[str],
    min_length: int,
    max_length: int,
    goal: Goal,
    human_seat: int,
    bot_depth: int,
    role_p1: str,
    role_p2: str,
    rare_draws: bool = False,
    mover_advantage: bool = False,
    stop_after: int | None = None,
    bot_depth_mid: int | None = None,
    bot_depth_end: int | None = None,
    mid_end: int | None = None,
) -> int:
    """Count human move sequences that hit `goal` inside [min_length, max_length].

    If `stop_after` is set, return as soon as the count exceeds that value
    (useful while searching for an exact solution count).

    When mid/end depths are provided, the opponent bot switches depth at `mid_end`.
    """
    if rare_draws and mover_advantage:
        raise ValueError("rare_draws and mover_advantage are mutually exclusive")

    if _native is not None:
        goals = (
            state.ROLE_GOALS[role_p1],
            state.ROLE_GOALS[role_p2],
        )
        engine_goals = tuple(
            tuple((length, anchor, side) for length, anchor, side in seat)
            for seat in goals
        )
        return int(
            _native.count_solutions(
                list(starts_with),
                min_length,
                max_length,
                goal,
                human_seat,
                bot_depth,
                engine_goals,
                rare_draws,
                mover_advantage,
                stop_after,
                bot_depth_mid,
                bot_depth_end,
                mid_end,
            )
        )

    return _count_solutions_py(
        starts_with=starts_with,
        min_length=min_length,
        max_length=max_length,
        goal=goal,
        human_seat=human_seat,
        bot_depth=bot_depth,
        role_p1=role_p1,
        role_p2=role_p2,
        rare_draws=rare_draws,
        mover_advantage=mover_advantage,
        stop_after=stop_after,
        bot_depth_mid=bot_depth_mid,
        bot_depth_end=bot_depth_end,
        mid_end=mid_end,
    )


def _count_solutions_py(
    *,
    starts_with: list[str],
    min_length: int,
    max_length: int,
    goal: Goal,
    human_seat: int,
    bot_depth: int,
    role_p1: str,
    role_p2: str,
    rare_draws: bool = False,
    mover_advantage: bool = False,
    stop_after: int | None = None,
    bot_depth_mid: int | None = None,
    bot_depth_end: int | None = None,
    mid_end: int | None = None,
) -> int:
    """Pure-Python solution walk (fallback when native engine is absent)."""
    from bots import _bot_choose_py

    use_phased = (
        bot_depth_mid is not None
        and bot_depth_end is not None
        and mid_end is not None
    )

    prev_ignored = set(state.IGNORED_PATTERNS)
    prev_adv = state.MOVER_ADVANTAGE
    prev_rare = state.RARE_DRAWS
    try:
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = mover_advantage
        state.RARE_DRAWS = rare_draws
        state.set_seat_roles(role_p1, role_p2)

        board, turn, prefix_winner = state.game_from_prefix(list(starts_with))
        if prefix_winner is not None:
            return 0

        bot_cache: dict[tuple[str, int, int, frozenset[str]], int] = {}

        def cached_bot_choose(board_s: str, seat: int, depth: int) -> int:
            key = (board_s, seat, depth, frozenset(state.IGNORED_PATTERNS))
            hit = bot_cache.get(key)
            if hit is not None:
                return hit
            choice = _bot_choose_py(board_s, seat, depth)
            bot_cache[key] = choice
            return choice

        def depth_at(n: int) -> int:
            if use_phased:
                assert bot_depth_mid is not None and bot_depth_end is not None
                assert mid_end is not None
                return puzzle_bot_depth_at(
                    n,
                    mid_end=mid_end,
                    bot_depth_mid=bot_depth_mid,
                    bot_depth_end=bot_depth_end,
                )
            return bot_depth

        found = 0

        def walk(board_l: list[str], turn: int) -> None:
            nonlocal found
            if stop_after is not None and found > stop_after:
                return
            n = len(board_l)
            if n > max_length:
                return
            if turn == human_seat:
                choices = (0, 1)
            else:
                choice = cached_bot_choose("".join(board_l), turn, depth_at(n))
                choices = (choice,)
            for choice in choices:
                if stop_after is not None and found > stop_after:
                    return
                saved_ignored = set(state.IGNORED_PATTERNS)
                b = list(board_l)
                nxt, result = state.apply_move(
                    b,
                    turn,
                    choice,
                    rare_draws=rare_draws,
                    mover_advantage=mover_advantage,
                )
                length = len(b)
                if goal == "draw":
                    if result in (state.P1, state.P2):
                        # Decisive win/lose — fails the draw goal entirely.
                        pass
                    elif length >= min_length:
                        if length <= max_length:
                            found += 1
                        # Goal already decided at min_length; do not extend.
                    elif result is None and length < max_length:
                        walk(b, nxt)
                elif result is not None:
                    if min_length <= length <= max_length and _goal_met(
                        result,
                        goal,
                        human_seat,
                        length=length,
                        min_length=min_length,
                        max_length=max_length,
                    ):
                        found += 1
                elif length < max_length:
                    walk(b, nxt)
                state.IGNORED_PATTERNS.clear()
                state.IGNORED_PATTERNS.update(saved_ignored)

        walk(board, turn)
        return found
    finally:
        state.IGNORED_PATTERNS.clear()
        state.IGNORED_PATTERNS.update(prev_ignored)
        state.MOVER_ADVANTAGE = prev_adv
        state.RARE_DRAWS = prev_rare


def _sample_starts(rng: random.Random, lo: int, hi: int) -> list[str]:
    n = rng.randint(lo, hi)
    return [rng.choice(state.SYMBOLS) for _ in range(n)]


def _play_random_line(
    rng: random.Random,
    *,
    starts_with: list[str],
    max_length: int,
    human_seat: int,
    bot_depth: int,
    role_p1: str,
    role_p2: str,
    rare_draws: bool,
    mover_advantage: bool,
    bot_depth_mid: int | None = None,
    bot_depth_end: int | None = None,
    mid_end: int | None = None,
) -> tuple[list[str], int | None]:
    """Play one seeded line (human random, bot via bot_choose) up to max_length."""
    from bots import bot_choose

    use_phased = (
        bot_depth_mid is not None
        and bot_depth_end is not None
        and mid_end is not None
    )
    prev_ignored = set(state.IGNORED_PATTERNS)
    prev_adv = state.MOVER_ADVANTAGE
    prev_rare = state.RARE_DRAWS
    try:
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = mover_advantage
        state.RARE_DRAWS = rare_draws
        state.set_seat_roles(role_p1, role_p2)
        board, turn, prefix_winner = state.game_from_prefix(list(starts_with))
        if prefix_winner is not None:
            return board, prefix_winner
        while len(board) < max_length:
            if turn == human_seat:
                choice = rng.randrange(2)
            else:
                if use_phased:
                    assert bot_depth_mid is not None and bot_depth_end is not None
                    assert mid_end is not None
                    depth = puzzle_bot_depth_at(
                        len(board),
                        mid_end=mid_end,
                        bot_depth_mid=bot_depth_mid,
                        bot_depth_end=bot_depth_end,
                    )
                else:
                    depth = bot_depth
                choice = bot_choose("".join(board), turn, depth)
            turn, result = state.apply_move(
                board,
                turn,
                choice,
                rare_draws=rare_draws,
                mover_advantage=mover_advantage,
            )
            if result is not None:
                return board, result
        return board, None
    finally:
        state.IGNORED_PATTERNS.clear()
        state.IGNORED_PATTERNS.update(prev_ignored)
        state.MOVER_ADVANTAGE = prev_adv
        state.RARE_DRAWS = prev_rare


def _play_bot_vs_bot(
    *,
    starts_with: list[str],
    max_length: int,
    bot_depth: int,
    role_p1: str,
    role_p2: str,
    rare_draws: bool,
    mover_advantage: bool,
    depth_p1: int | None = None,
    depth_p2: int | None = None,
    depth_fn: Callable[[int, int], int] | None = None,
) -> tuple[list[str], int | None]:
    """Both seats play `bot_choose` until terminal or max_length.

    `depth_fn(seat, board_len)` overrides fixed per-seat depths when set.
    """
    from bots import bot_choose

    d1 = bot_depth if depth_p1 is None else depth_p1
    d2 = bot_depth if depth_p2 is None else depth_p2
    prev_ignored = set(state.IGNORED_PATTERNS)
    prev_adv = state.MOVER_ADVANTAGE
    prev_rare = state.RARE_DRAWS
    try:
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = mover_advantage
        state.RARE_DRAWS = rare_draws
        state.set_seat_roles(role_p1, role_p2)
        board, turn, prefix_winner = state.game_from_prefix(list(starts_with))
        if prefix_winner is not None:
            return board, prefix_winner
        while len(board) < max_length:
            if depth_fn is not None:
                depth = depth_fn(turn, len(board))
            else:
                depth = d1 if turn == state.P1 else d2
            choice = bot_choose("".join(board), turn, depth)
            turn, result = state.apply_move(
                board,
                turn,
                choice,
                rare_draws=rare_draws,
                mover_advantage=mover_advantage,
            )
            if result is not None:
                return board, result
        return board, None
    finally:
        state.IGNORED_PATTERNS.clear()
        state.IGNORED_PATTERNS.update(prev_ignored)
        state.MOVER_ADVANTAGE = prev_adv
        state.RARE_DRAWS = prev_rare


def _goal_from_result(result: int, human_seat: int) -> Goal:
    if result == human_seat:
        return "win"
    if result == state.other(human_seat):
        return "lose"
    return "draw"


def _fit_window(
    tier: Tier,
    terminal_len: int,
    rng: random.Random,
    *,
    goal: Goal | None = None,
) -> tuple[int, int] | None:
    """Return (min_length, max_length) covering `terminal_len`, or None."""
    gap = _TIER_GAP[tier]
    if tier == "hard":
        if terminal_len <= 30:
            return None
        max_length = terminal_len
        min_length = max_length - gap
        if min_length <= 30:
            min_length = 31
            max_length = min_length + gap
            if terminal_len < min_length or terminal_len > max_length:
                return None
        return min_length, max_length
    if tier == "medium":
        if goal is None:
            return None
        if goal == "lose":
            if terminal_len > 20:
                return None
            max_length = terminal_len
            min_length = max_length - gap
            if min_length < 1:
                min_length = 1
            if max_length > 20:
                max_length = 20
                min_length = max(1, max_length - gap)
            if terminal_len < min_length or terminal_len > max_length:
                return None
            return min_length, max_length
        if terminal_len < 20:
            return None
        max_length = terminal_len
        min_length = max_length - gap
        if min_length < 20:
            min_length = 20
            max_length = min_length + gap
        if terminal_len < min_length or terminal_len > max_length:
            return None
        return min_length, max_length
    # easy: 16–19 inclusive, gap 3
    if terminal_len < 16 or terminal_len > 19:
        return None
    max_length = terminal_len
    min_length = max_length - gap
    if min_length < 16:
        min_length = 16
        max_length = min_length + gap
    if terminal_len < min_length or terminal_len > max_length:
        return None
    return min_length, max_length


def _tier_starts_and_cap(tier: Tier) -> tuple[int, int, int, int]:
    """Return (starts_lo, starts_hi, play_cap, solutions)."""
    placeholder = _tier_solution_placeholder(tier)
    if tier == "hard":
        return 5, 10, 48, placeholder
    if tier == "medium":
        return 4, 8, 40, placeholder
    return 3, 6, 19, placeholder


def _sample_candidate(
    rng: random.Random, variant: int, tier: Tier
) -> PuzzleSpec:
    """Build candidates via phased-depth bot-vs-bot playouts.

    Early game = starts_with; remaining plies split 50/50 into mid/end with
    goal-specific player:opponent depth schedules. Rare-draw is heavily favored.
    """
    role_p1, role_p2 = state.variant_roles(variant)
    draw_mode: DrawMode = rng.choices(
        ("neither", "rare", "mover"), weights=(1, 6, 1)
    )[0]
    rare, mover = state.draw_mode_flags(draw_mode)
    starts_lo, starts_hi, play_cap, solutions = _tier_starts_and_cap(tier)
    goal: Goal = rng.choices(("win", "lose", "draw"), weights=(3, 3, 1))[0]
    human_seat = rng.choice((state.P1, state.P2))
    opp_mid, opp_end = opponent_depths_for_goal(goal)

    board: list[str] = []
    result: int | None = None
    window: tuple[int, int] | None = None
    early_len = starts_lo
    mid_end = early_len

    for _ in range(8):
        early_len = rng.randint(starts_lo, starts_hi)
        mid_end_prov = mid_end_boundary(early_len, play_cap)

        def depth_fn(seat: int, board_len: int, *, _me=mid_end_prov, _el=early_len) -> int:
            return depth_for_seat(
                goal, seat, human_seat, board_len, _el, _me
            )

        board, result = _play_bot_vs_bot(
            starts_with=[],
            max_length=play_cap,
            bot_depth=opp_mid,
            role_p1=role_p1,
            role_p2=role_p2,
            rare_draws=rare,
            mover_advantage=mover,
            depth_fn=depth_fn,
        )
        if result is None:
            continue
        if not _goal_met(
            result,
            goal,
            human_seat,
            length=len(board),
            min_length=0,
            max_length=play_cap,
        ):
            continue
        window = _fit_window(tier, len(board), rng, goal=goal)
        if window is None:
            continue
        mid_end = mid_end_boundary(early_len, len(board))
        if mid_end != mid_end_prov:
            def depth_fn2(seat: int, board_len: int, *, _me=mid_end, _el=early_len) -> int:
                return depth_for_seat(
                    goal, seat, human_seat, board_len, _el, _me
                )

            board, result = _play_bot_vs_bot(
                starts_with=[],
                max_length=play_cap,
                bot_depth=opp_mid,
                role_p1=role_p1,
                role_p2=role_p2,
                rare_draws=rare,
                mover_advantage=mover,
                depth_fn=depth_fn2,
            )
            if result is None or not _goal_met(
                result,
                goal,
                human_seat,
                length=len(board),
                min_length=0,
                max_length=play_cap,
            ):
                continue
            window = _fit_window(tier, len(board), rng, goal=goal)
            if window is None:
                continue
            mid_end = mid_end_boundary(early_len, len(board))
        break
    else:
        return _sample_candidate_fallback(rng, variant, tier)

    min_length, max_length = window
    # Clamp early prefix to the finished board.
    early_len = min(early_len, max(1, len(board) - 1))
    mid_end = mid_end_boundary(early_len, len(board))
    starts = board[:early_len]

    human_moves: list[str] = []
    for i in range(early_len, len(board)):
        seat = state.P1 if i % 2 == 0 else state.P2
        if seat == human_seat:
            human_moves.append(board[i])

    return PuzzleSpec(
        variant=variant,
        tier=tier,
        min_length=min_length,
        max_length=max_length,
        starts_with=starts,
        draw_mode=draw_mode,
        goal=goal,
        bot_depth=opp_mid,
        human_seat=human_seat,
        role_p1=role_p1,
        role_p2=role_p2,
        solutions=solutions,
        witness_suffix="".join(human_moves),
        bot_depth_mid=opp_mid,
        bot_depth_end=opp_end,
        mid_end=mid_end,
    )


def _sample_candidate_fallback(
    rng: random.Random, variant: int, tier: Tier
) -> PuzzleSpec:
    """Legacy random shape when no phased bot path fits the tier."""
    role_p1, role_p2 = state.variant_roles(variant)
    draw_mode: DrawMode = rng.choices(
        ("neither", "rare", "mover"), weights=(1, 6, 1)
    )[0]
    human_seat = rng.choice((state.P1, state.P2))
    rare, mover = state.draw_mode_flags(draw_mode)
    goal: Goal = rng.choices(("win", "lose", "draw"), weights=(3, 3, 1))[0]
    opp_mid, opp_end = opponent_depths_for_goal(goal)
    starts_lo, starts_hi, _cap, solutions = _tier_starts_and_cap(tier)

    if tier == "hard":
        starts = _sample_starts(rng, starts_lo, starts_hi)
        min_length = rng.randint(31, 33)
        max_length = min_length + 2
    elif tier == "medium":
        starts = _sample_starts(rng, starts_lo, starts_hi)
        gap = _TIER_GAP["medium"]
        if goal == "lose":
            max_length = rng.randint(17, 20)
            min_length = max(1, max_length - gap)
        else:
            min_length = rng.randint(20, 23)
            max_length = min_length + gap
    else:
        starts = _sample_starts(rng, starts_lo, starts_hi)
        gap = _TIER_GAP["easy"]
        max_length = rng.randint(16, 19)
        min_length = max(16, max_length - gap)

    mid_end = mid_end_boundary(len(starts), max_length)
    board, result = _play_random_line(
        rng,
        starts_with=starts,
        max_length=max_length,
        human_seat=human_seat,
        bot_depth=opp_mid,
        role_p1=role_p1,
        role_p2=role_p2,
        rare_draws=rare,
        mover_advantage=mover,
        bot_depth_mid=opp_mid,
        bot_depth_end=opp_end,
        mid_end=mid_end,
    )
    if result is not None and min_length <= len(board) <= max_length:
        goal = _goal_from_result(result, human_seat)
        opp_mid, opp_end = opponent_depths_for_goal(goal)
        mid_end = mid_end_boundary(len(starts), len(board))

    return PuzzleSpec(
        variant=variant,
        tier=tier,
        min_length=min_length,
        max_length=max_length,
        starts_with=starts,
        draw_mode=draw_mode,
        goal=goal,
        bot_depth=opp_mid,
        human_seat=human_seat,
        role_p1=role_p1,
        role_p2=role_p2,
        solutions=solutions,
        bot_depth_mid=opp_mid,
        bot_depth_end=opp_end,
        mid_end=mid_end,
    )


def generate_puzzle_for_slot(
    day: dt.date,
    variant: int,
    tier: Tier,
    *,
    max_attempts: int = 50_000,
    progress: Callable[[str], None] | None = None,
    _count: Callable[..., int] | None = None,
    _sample: Callable[..., PuzzleSpec] | None = None,
) -> PuzzleSpec:
    """Find a tier-shaped puzzle via indexed parallel exploration.

    `_count` / `_sample` / `max_attempts` remain for unit tests that inject
    fakes; production uses `puzzle_explore.explore_slot`.
    """
    if _count is not None or _sample is not None:
        rng = random.Random(f"{date_seed(day)}:v{variant}:{tier}")
        counter = _count or count_solutions
        sampler = _sample or (lambda r, v, t: _sample_candidate(r, v, t))
        target = count_stop_after(tier)
        for attempt in range(max_attempts):
            cand = sampler(rng, variant, tier)
            if not matches_tier_shape(cand):
                continue
            if progress and attempt % 10 == 0:
                progress(f"variant{variant} {tier} attempt {attempt + 1}…")
            n = counter(
                starts_with=list(cand.starts_with),
                min_length=cand.min_length,
                max_length=cand.max_length,
                goal=cand.goal,
                human_seat=cand.human_seat,
                bot_depth=cand.bot_depth,
                role_p1=cand.role_p1,
                role_p2=cand.role_p2,
                rare_draws=cand.rare_draws,
                mover_advantage=cand.mover_advantage,
                stop_after=target,
                bot_depth_mid=cand.bot_depth_mid,
                bot_depth_end=cand.bot_depth_end,
                mid_end=cand.mid_end,
            )
            if solutions_acceptable(n, tier):
                cand.solutions = clamp_solution_count(n)
                return cand
        raise RuntimeError(
            f"failed to generate {tier} puzzle for variant{variant} on {day}"
        )

    import puzzle_scan

    return puzzle_scan.scan_and_find(day, variant, tier, progress=progress)


def generate_day_puzzles(
    day: dt.date,
    *,
    progress: Callable[[str], None] | None = None,
    _generate_slot: Callable[..., PuzzleSpec] | None = None,
) -> list[PuzzleSpec]:
    """Build one puzzle per top-5 variant for `day` (seeded)."""
    gen = _generate_slot or generate_puzzle_for_slot
    out: list[PuzzleSpec] = []
    for variant, tier in plan_day_tiers(day):
        if progress:
            progress(f"Generating variant{variant} ({tier})…")
        out.append(gen(day, variant, tier, progress=progress))
    out.sort(key=lambda p: p.variant)
    return out
