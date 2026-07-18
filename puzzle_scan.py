"""Catalog-driven sequential puzzle scan (depth-12 analyzer, shared repertoire)."""

from __future__ import annotations

import datetime as dt
import random
import time
from pathlib import Path
from typing import Callable

import bots
import puzzle
import puzzle_catalog
import state

ANALYZER_DEPTH = 12


def _adaptive_depth(board_len: int, ceiling: int = ANALYZER_DEPTH) -> int:
    """Deep near terminals; shallow early so easy scans stay under ~40s."""
    if board_len < 8:
        return min(4, ceiling)
    if board_len < 14:
        return min(6, ceiling)
    if board_len < 20:
        return min(8, ceiling)
    return ceiling


def _draw_mode_name(rare: bool, mover: bool) -> str:
    return state.active_draw_mode(rare_draws=rare, mover_advantage=mover)


def _catalog_from_probe(
    *,
    role_p1: str,
    role_p2: str,
    draw_mode: str,
    board: str,
    turn: int,
    probe: bots.BotProbe,
    depth: int,
) -> puzzle_catalog.CatalogEntry:
    winner = "" if probe.winner_seat is None else str(probe.winner_seat)
    return puzzle_catalog.CatalogEntry(
        role_p1=role_p1,
        role_p2=role_p2,
        draw_mode=draw_mode,
        board=board,
        length=len(board),
        turn=turn,
        kind=probe.kind,
        winner=winner,
        seal="|".join(probe.seal_patterns),
        analyzer_depth=depth,
        best_choice=probe.best_choice,
        score=probe.score,
    )


def _mint_from_terminal(
    *,
    variant: int,
    tier: puzzle.Tier,
    role_p1: str,
    role_p2: str,
    draw_mode: str,
    full_board: str,
    kind: str,
    winner_seat: int | None,
    rng: random.Random,
) -> puzzle.PuzzleSpec | None:
    """Build a tier-shaped candidate from a cataloged terminal playout."""
    L = len(full_board)
    if kind == "draw" or winner_seat == state.DRAW:
        human_seat = rng.choice((state.P1, state.P2))
        goal: puzzle.Goal = "draw"
    elif winner_seat in (state.P1, state.P2):
        human_seat = (
            winner_seat if rng.random() < 0.75 else state.other(winner_seat)
        )
        goal = puzzle._goal_from_result(winner_seat, human_seat)
    else:
        return None

    window = puzzle._fit_window(tier, L, rng, goal=goal)
    if window is None:
        return None
    min_length, max_length = window
    if tier == "easy":
        starts_lo, starts_hi = 3, 6
    elif tier == "medium":
        starts_lo, starts_hi = 4, 8
    else:
        starts_lo, starts_hi = 5, 10
    solutions = puzzle._tier_solution_placeholder(tier)

    max_start = min(starts_hi, max(starts_lo, L - 1))
    min_start = min(starts_lo, max_start)
    starts_len = rng.randint(min_start, max_start)
    starts = list(full_board[:starts_len])

    opp_mid, opp_end = puzzle.opponent_depths_for_goal(goal)
    mid_end = puzzle.mid_end_boundary(starts_len, L)
    human_moves = [
        full_board[i]
        for i in range(starts_len, L)
        if (state.P1 if i % 2 == 0 else state.P2) == human_seat
    ]
    spec = puzzle.PuzzleSpec(
        variant=variant,
        tier=tier,
        min_length=min_length,
        max_length=max_length,
        starts_with=starts,
        draw_mode=draw_mode,  # type: ignore[arg-type]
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
    if not puzzle.matches_tier_shape(spec):
        return None
    return spec


def scan_and_find(
    day: dt.date,
    variant: int,
    tier: puzzle.Tier,
    *,
    catalog_path: Path | None = None,
    progress: Callable[[str], None] | None = None,
    analyzer_depth: int = ANALYZER_DEPTH,
    max_seconds: float | None = None,
) -> puzzle.PuzzleSpec:
    """Sequentially explore with a deep bot; mint puzzles from cataloged terminals."""
    t0 = time.monotonic()
    role_p1, role_p2 = state.variant_roles(variant)
    target = puzzle.count_stop_after(tier)
    play_cap = 19 if tier == "easy" else (40 if tier == "medium" else 48)
    rng = random.Random(f"{puzzle.date_seed(day)}:scan:v{variant}:{tier}")
    index = puzzle_catalog.load_index(catalog_path)
    search_cache: dict = {}
    pending: list[puzzle_catalog.CatalogEntry] = []
    tried_specs: set[tuple] = set()

    def timed_out() -> bool:
        return max_seconds is not None and (time.monotonic() - t0) >= max_seconds

    def flush() -> None:
        nonlocal pending
        if pending:
            puzzle_catalog.append_entries(pending, path=catalog_path)
            for e in pending:
                index[e.key] = e
            pending = []

    def probe_board(board: str, turn: int, draw_mode: str) -> bots.BotProbe:
        depth = _adaptive_depth(len(board), analyzer_depth)
        hit = puzzle_catalog.lookup(
            index,
            role_p1=role_p1,
            role_p2=role_p2,
            draw_mode=draw_mode,
            board=board,
        )
        if hit is not None and hit.analyzer_depth >= depth:
            winner: int | None
            if hit.winner == "":
                winner = None
            else:
                winner = int(hit.winner)
            return bots.BotProbe(
                best_choice=hit.best_choice,
                score=hit.score,
                kind=hit.kind,
                winner_seat=winner,
                seal_patterns=tuple(p for p in hit.seal.split("|") if p),
            )
        rare, mover = state.draw_mode_flags(draw_mode)
        prev_r, prev_m = state.RARE_DRAWS, state.MOVER_ADVANTAGE
        prev_ign = set(state.IGNORED_PATTERNS)
        try:
            state.IGNORED_PATTERNS.clear()
            state.RARE_DRAWS = rare
            state.MOVER_ADVANTAGE = mover
            state.set_seat_roles(role_p1, role_p2)
            # Terminals: classify without search. Extends: piecemeal deep probe.
            kind, winner, seals = bots.classify_absolute(board)
            if kind != "extend":
                probe = bots.BotProbe(
                    best_choice=0,
                    score=0,
                    kind=kind,
                    winner_seat=winner,
                    seal_patterns=seals,
                )
            else:
                probe = bots.bot_probe(
                    board, turn, depth, cache=search_cache
                )
        finally:
            state.RARE_DRAWS = prev_r
            state.MOVER_ADVANTAGE = prev_m
            state.IGNORED_PATTERNS.clear()
            state.IGNORED_PATTERNS.update(prev_ign)
        pending.append(
            _catalog_from_probe(
                role_p1=role_p1,
                role_p2=role_p2,
                draw_mode=draw_mode,
                board=board,
                turn=turn,
                probe=probe,
                depth=depth,
            )
        )
        if len(pending) >= 32:
            flush()
        return probe

    def try_candidate(spec: puzzle.PuzzleSpec) -> puzzle.PuzzleSpec | None:
        key = (
            "".join(spec.starts_with),
            spec.min_length,
            spec.max_length,
            spec.goal,
            spec.bot_depth_mid,
            spec.bot_depth_end,
            spec.mid_end,
            spec.human_seat,
            spec.draw_mode,
        )
        if key in tried_specs:
            return None
        tried_specs.add(key)
        n = puzzle.count_solutions(
            starts_with=list(spec.starts_with),
            min_length=spec.min_length,
            max_length=spec.max_length,
            goal=spec.goal,
            human_seat=spec.human_seat,
            bot_depth=spec.bot_depth,
            role_p1=spec.role_p1,
            role_p2=spec.role_p2,
            rare_draws=spec.rare_draws,
            mover_advantage=spec.mover_advantage,
            stop_after=target,
            bot_depth_mid=spec.bot_depth_mid,
            bot_depth_end=spec.bot_depth_end,
            mid_end=spec.mid_end,
        )
        if puzzle.solutions_acceptable(n, tier):
            spec.solutions = puzzle.clamp_solution_count(n)
            return spec
        return None

    modes = list(state.DRAW_MODES)
    rng.shuffle(modes)
    # Prefer opening seeds that diversify the first few stones.
    opening_seeds = [""] + [
        "".join(rng.choice(state.SYMBOLS) for _ in range(k)) for k in (1, 2, 3)
    ]

    if progress:
        progress(
            f"variant{variant} {tier}: catalog scan @ depth {analyzer_depth} "
            f"({len(index)} known states)"
        )

    for draw_mode in modes:
        if timed_out():
            break
        rare, mover = state.draw_mode_flags(draw_mode)
        for opening in opening_seeds:
            if timed_out():
                break
            board_l, turn, pre = state.game_from_prefix(list(opening))
            if pre is not None:
                continue
            board = "".join(board_l)
            # Walk principal variation; also explore the alternate stone once
            # every few plies so we catalog loss/win/extend forks.
            for ply in range(play_cap - len(board) + 1):
                if timed_out():
                    break
                probe = probe_board(board, turn, draw_mode)
                if probe.kind != "extend":
                    spec = _mint_from_terminal(
                        variant=variant,
                        tier=tier,
                        role_p1=role_p1,
                        role_p2=role_p2,
                        draw_mode=draw_mode,
                        full_board=board,
                        kind=probe.kind,
                        winner_seat=probe.winner_seat,
                        rng=rng,
                    )
                    if spec is not None:
                        hit = try_candidate(spec)
                        if hit is not None:
                            flush()
                            if progress:
                                progress(
                                    f"variant{variant} {tier}: hit via catalog "
                                    f"kind={probe.kind} seal={probe.seal_patterns} "
                                    f"len={len(board)}"
                                )
                            return hit
                    break

                # Survived to an easy-length band without a decisive result → draw goal.
                if (
                    tier == "easy"
                    and len(board) >= 8
                    and len(board) <= 30
                    and ply > 0
                ):
                    spec = _mint_from_terminal(
                        variant=variant,
                        tier=tier,
                        role_p1=role_p1,
                        role_p2=role_p2,
                        draw_mode=draw_mode,
                        full_board=board,
                        kind="draw",
                        winner_seat=state.DRAW,
                        rng=rng,
                    )
                    if spec is not None and spec.goal == "draw":
                        hit = try_candidate(spec)
                        if hit is not None:
                            flush()
                            if progress:
                                progress(
                                    f"variant{variant} {tier}: hit survive-draw "
                                    f"len={len(board)}"
                                )
                            return hit

                # Catalog the alternate reply occasionally (targeted fork).
                if ply % 3 == 0 and len(board) < play_cap:
                    alt = 1 - probe.best_choice
                    alt_board = board + state.SYMBOLS[alt]
                    alt_turn = state.other(turn)
                    # Apply-move semantics for ignored patterns on alt line.
                    prev_r, prev_m = state.RARE_DRAWS, state.MOVER_ADVANTAGE
                    prev_ign = set(state.IGNORED_PATTERNS)
                    try:
                        state.IGNORED_PATTERNS.clear()
                        state.RARE_DRAWS = rare
                        state.MOVER_ADVANTAGE = mover
                        state.set_seat_roles(role_p1, role_p2)
                        btmp = list(board)
                        nxt, res = state.apply_move(
                            btmp, turn, alt, rare_draws=rare, mover_advantage=mover
                        )
                        alt_board = "".join(btmp)
                        alt_turn = nxt
                        alt_probe = probe_board(alt_board, alt_turn, draw_mode)
                        if res is not None or alt_probe.kind != "extend":
                            if res == state.DRAW:
                                kind, winner = "draw", state.DRAW
                            elif res in (state.P1, state.P2):
                                kind, winner = "win", res
                            else:
                                kind = alt_probe.kind
                                winner = alt_probe.winner_seat
                            spec = _mint_from_terminal(
                                variant=variant,
                                tier=tier,
                                role_p1=role_p1,
                                role_p2=role_p2,
                                draw_mode=draw_mode,
                                full_board=alt_board,
                                kind=kind,
                                winner_seat=winner,
                                rng=rng,
                            )
                            if spec is not None:
                                hit = try_candidate(spec)
                                if hit is not None:
                                    flush()
                                    if progress:
                                        progress(
                                            f"variant{variant} {tier}: hit via "
                                            f"fork seal={alt_probe.seal_patterns}"
                                        )
                                    return hit
                    finally:
                        state.RARE_DRAWS = prev_r
                        state.MOVER_ADVANTAGE = prev_m
                        state.IGNORED_PATTERNS.clear()
                        state.IGNORED_PATTERNS.update(prev_ign)

                # Advance PV with apply_move so rare-draws stay consistent.
                prev_r, prev_m = state.RARE_DRAWS, state.MOVER_ADVANTAGE
                prev_ign = set(state.IGNORED_PATTERNS)
                try:
                    state.IGNORED_PATTERNS.clear()
                    state.RARE_DRAWS = rare
                    state.MOVER_ADVANTAGE = mover
                    state.set_seat_roles(role_p1, role_p2)
                    btmp = list(board)
                    turn, res = state.apply_move(
                        btmp,
                        turn,
                        probe.best_choice,
                        rare_draws=rare,
                        mover_advantage=mover,
                    )
                    board = "".join(btmp)
                    if res is not None:
                        kind = "draw" if res == state.DRAW else "win"
                        term_probe = probe_board(board, turn, draw_mode)
                        spec = _mint_from_terminal(
                            variant=variant,
                            tier=tier,
                            role_p1=role_p1,
                            role_p2=role_p2,
                            draw_mode=draw_mode,
                            full_board=board,
                            kind=kind,
                            winner_seat=res if res != state.DRAW else state.DRAW,
                            rng=rng,
                        )
                        if spec is not None:
                            hit = try_candidate(spec)
                            if hit is not None:
                                flush()
                                if progress:
                                    progress(
                                        f"variant{variant} {tier}: hit PV "
                                        f"seal={term_probe.seal_patterns}"
                                    )
                                return hit
                        break
                finally:
                    state.RARE_DRAWS = prev_r
                    state.MOVER_ADVANTAGE = prev_m
                    state.IGNORED_PATTERNS.clear()
                    state.IGNORED_PATTERNS.update(prev_ign)

            flush()
            if progress:
                progress(
                    f"variant{variant} {tier}: mode={draw_mode} "
                    f"catalog={len(index)} cache={len(search_cache)} "
                    f"tried={len(tried_specs)}"
                )

    flush()
    # Fallback: legacy explorer (still shares exploration CSV).
    if progress:
        progress(
            f"variant{variant} {tier}: scan exhausted — falling back to path explorer"
        )
    import puzzle_explore

    hit = puzzle_explore.explore_slot(
        day, variant, tier, progress=progress, batch_size=10
    )
    if hit is None:
        raise RuntimeError(
            f"failed to generate {tier} puzzle for variant{variant} on {day}"
        )
    return hit
