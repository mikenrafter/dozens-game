"""Indexed path exploration: MC witness filter, CSV cache, CPU-scaled pool."""

from __future__ import annotations

import csv
import datetime as dt
import multiprocessing as mp
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable

import puzzle
import state

_DEFAULT_CSV = Path(__file__).resolve().parent / "puzzle.exploration.cache.csv"
BATCH_SIZE = 10
MC_LINES = 6
CPU_TARGET_INITIAL = 80.0
CPU_TARGET_AFTER_HIT = 70.0
CPU_SAMPLE_S = 5.0
POOL_START = 3
POOL_MAX = 8

# Survives across explore_slot calls so day probes keep the scaled pool.
_active_pool_size: int = POOL_START
_active_cpu_limit: float = CPU_TARGET_INITIAL


def reset_pool_scale() -> None:
    """Restore pool autoscaler to cold-start defaults (tests / fresh day)."""
    global _active_pool_size, _active_cpu_limit
    _active_pool_size = POOL_START
    _active_cpu_limit = CPU_TARGET_INITIAL


_CSV_FIELDS = (
    "day",
    "variant",
    "tier",
    "path_index",
    "starts_with",
    "min_length",
    "max_length",
    "draw_mode",
    "goal",
    "bot_depth",
    "bot_depth_mid",
    "bot_depth_end",
    "mid_end",
    "human_seat",
    "role_p1",
    "role_p2",
    "mc_hits",
    "solutions",
    "elapsed_ms",
    "status",
)

# Pre-migration schema (17 cols, no phased-depth fields).
_OLD_CSV_FIELDS = (
    "day",
    "variant",
    "tier",
    "path_index",
    "starts_with",
    "min_length",
    "max_length",
    "draw_mode",
    "goal",
    "bot_depth",
    "human_seat",
    "role_p1",
    "role_p2",
    "mc_hits",
    "solutions",
    "elapsed_ms",
    "status",
)


@dataclass(frozen=True)
class PathResult:
    day: str
    variant: int
    tier: str
    path_index: int
    starts_with: str
    min_length: int
    max_length: int
    draw_mode: str
    goal: str
    bot_depth: int
    human_seat: int
    role_p1: str
    role_p2: str
    mc_hits: int
    solutions: int  # -1 = skipped / unknown
    elapsed_ms: int
    status: str
    bot_depth_mid: int = 0
    bot_depth_end: int = 0
    mid_end: int = 0

    def to_puzzle(self) -> puzzle.PuzzleSpec:
        mid = self.bot_depth_mid or None
        end = self.bot_depth_end or None
        boundary = self.mid_end or None
        return puzzle.PuzzleSpec(
            variant=self.variant,
            tier=self.tier,  # type: ignore[arg-type]
            min_length=self.min_length,
            max_length=self.max_length,
            starts_with=self.starts_with,
            draw_mode=self.draw_mode,  # type: ignore[arg-type]
            goal=self.goal,  # type: ignore[arg-type]
            bot_depth=self.bot_depth,
            human_seat=self.human_seat,
            role_p1=self.role_p1,
            role_p2=self.role_p2,
            solutions=self.solutions,
            bot_depth_mid=mid,
            bot_depth_end=end,
            mid_end=boundary,
        )


def _path_fields(cand: puzzle.PuzzleSpec, **extra) -> dict:
    return {
        "starts_with": "".join(cand.starts_with),
        "min_length": cand.min_length,
        "max_length": cand.max_length,
        "draw_mode": cand.draw_mode,
        "goal": cand.goal,
        "bot_depth": cand.bot_depth,
        "bot_depth_mid": cand.bot_depth_mid or 0,
        "bot_depth_end": cand.bot_depth_end or 0,
        "mid_end": cand.mid_end or 0,
        "human_seat": cand.human_seat,
        "role_p1": cand.role_p1,
        "role_p2": cand.role_p2,
        **extra,
    }


def candidate_at(
    day: dt.date, variant: int, tier: puzzle.Tier, path_index: int
) -> puzzle.PuzzleSpec:
    rng = __import__("random").Random(
        f"{puzzle.date_seed(day)}:v{variant}:{tier}:i{path_index}"
    )
    return puzzle._sample_candidate(rng, variant, tier)


def _replay_witness_suffix(cand: puzzle.PuzzleSpec) -> bool:
    """True if playing `witness_suffix` on human turns hits the goal in-window."""
    from bots import bot_choose

    suffix = cand.witness_suffix
    if not suffix:
        return False
    mid = cand.bot_depth_mid if cand.bot_depth_mid is not None else cand.bot_depth
    end = cand.bot_depth_end if cand.bot_depth_end is not None else cand.bot_depth
    boundary = (
        cand.mid_end
        if cand.mid_end is not None
        else puzzle.mid_end_boundary(len(cand.starts_with), cand.max_length)
    )
    prev_ignored = set(state.IGNORED_PATTERNS)
    prev_adv = state.MOVER_ADVANTAGE
    prev_rare = state.RARE_DRAWS
    try:
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = cand.mover_advantage
        state.RARE_DRAWS = cand.rare_draws
        state.set_seat_roles(cand.role_p1, cand.role_p2)
        board, turn, prefix_winner = state.game_from_prefix(list(cand.starts_with))
        if prefix_winner is not None:
            return False
        si = 0
        while len(board) < cand.max_length and si <= len(suffix):
            if turn == cand.human_seat:
                if si >= len(suffix):
                    break
                sym = suffix[si]
                si += 1
                choice = 0 if sym == "X" else 1
            else:
                depth = puzzle.puzzle_bot_depth_at(
                    len(board),
                    mid_end=boundary,
                    bot_depth_mid=mid,
                    bot_depth_end=end,
                )
                choice = bot_choose("".join(board), turn, depth)
            turn, result = state.apply_move(
                board,
                turn,
                choice,
                rare_draws=cand.rare_draws,
                mover_advantage=cand.mover_advantage,
            )
            if result is not None:
                return (
                    cand.min_length <= len(board) <= cand.max_length
                    and puzzle._goal_met(
                        result,
                        cand.goal,
                        cand.human_seat,
                        length=len(board),
                        min_length=cand.min_length,
                        max_length=cand.max_length,
                    )
                )
            if (
                cand.goal == "draw"
                and cand.min_length <= len(board) <= cand.max_length
            ):
                return True
        return (
            cand.goal == "draw"
            and cand.min_length <= len(board) <= cand.max_length
            and puzzle._goal_met(
                None,
                cand.goal,
                cand.human_seat,
                length=len(board),
                min_length=cand.min_length,
                max_length=cand.max_length,
            )
        )
    finally:
        state.IGNORED_PATTERNS.clear()
        state.IGNORED_PATTERNS.update(prev_ignored)
        state.MOVER_ADVANTAGE = prev_adv
        state.RARE_DRAWS = prev_rare


def mc_witness_hits(
    cand: puzzle.PuzzleSpec,
    *,
    lines: int = MC_LINES,
    rng_seed: str = "",
) -> int:
    """How many of `lines` lines hit the goal in-window.

    If a constructing `witness_suffix` is present, count it as a guaranteed
    first hit when it replays successfully. Remaining lines use random human
    moves (and one bot-vs-bot principal try).
    """
    import random

    hits = 0
    if cand.witness_suffix and _replay_witness_suffix(cand):
        hits += 1
    rng = random.Random(rng_seed or f"mc:{''.join(cand.starts_with)}:{cand.goal}")
    mid = cand.bot_depth_mid if cand.bot_depth_mid is not None else cand.bot_depth
    end = cand.bot_depth_end if cand.bot_depth_end is not None else cand.bot_depth
    boundary = (
        cand.mid_end
        if cand.mid_end is not None
        else puzzle.mid_end_boundary(len(cand.starts_with), cand.max_length)
    )
    early_len = len(cand.starts_with)

    def depth_fn(seat: int, board_len: int) -> int:
        # After starts_with, only opponent mid/end matter for MC bot-vs-bot.
        if board_len < early_len:
            return puzzle.depth_for_seat(
                cand.goal,
                seat,
                cand.human_seat,
                board_len,
                early_len,
                boundary,
            )
        if seat == cand.human_seat:
            return puzzle.depth_for_seat(
                cand.goal,
                seat,
                cand.human_seat,
                board_len,
                early_len,
                boundary,
            )
        return puzzle.puzzle_bot_depth_at(
            board_len,
            mid_end=boundary,
            bot_depth_mid=mid,
            bot_depth_end=end,
        )

    for line_i in range(lines):
        if line_i == 0:
            board, result = puzzle._play_bot_vs_bot(
                starts_with=list(cand.starts_with),
                max_length=cand.max_length,
                bot_depth=cand.bot_depth,
                role_p1=cand.role_p1,
                role_p2=cand.role_p2,
                rare_draws=cand.rare_draws,
                mover_advantage=cand.mover_advantage,
                depth_fn=depth_fn,
            )
        else:
            board, result = puzzle._play_random_line(
                rng,
                starts_with=list(cand.starts_with),
                max_length=cand.max_length,
                human_seat=cand.human_seat,
                bot_depth=cand.bot_depth,
                role_p1=cand.role_p1,
                role_p2=cand.role_p2,
                rare_draws=cand.rare_draws,
                mover_advantage=cand.mover_advantage,
                bot_depth_mid=mid,
                bot_depth_end=end,
                mid_end=boundary,
            )
        if (
            cand.min_length <= len(board) <= cand.max_length
            and puzzle._goal_met(
                result,
                cand.goal,
                cand.human_seat,
                length=len(board),
                min_length=cand.min_length,
                max_length=cand.max_length,
            )
        ):
            hits += 1
    return hits


def evaluate_path(
    day: dt.date,
    variant: int,
    tier: puzzle.Tier,
    path_index: int,
) -> PathResult:
    """MC-filter then optionally full-count one indexed path."""
    t0 = time.perf_counter()
    cand = candidate_at(day, variant, tier, path_index)
    base = _path_fields(cand)
    if not puzzle.matches_tier_shape(cand):
        return PathResult(
            day=day.isoformat(),
            variant=variant,
            tier=tier,
            path_index=path_index,
            mc_hits=0,
            solutions=-1,
            elapsed_ms=int((time.perf_counter() - t0) * 1000),
            status="bad_shape",
            **base,
        )

    stop = puzzle.count_stop_after(tier)
    mc = mc_witness_hits(
        cand, rng_seed=f"{puzzle.date_seed(day)}:mc:v{variant}:{tier}:i{path_index}"
    )
    if mc == 0:
        return PathResult(
            day=day.isoformat(),
            variant=variant,
            tier=tier,
            path_index=path_index,
            mc_hits=0,
            solutions=-1,
            elapsed_ms=int((time.perf_counter() - t0) * 1000),
            status="skipped_no_witness",
            **base,
        )

    n = puzzle.count_solutions(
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
        stop_after=stop,
        bot_depth_mid=cand.bot_depth_mid,
        bot_depth_end=cand.bot_depth_end,
        mid_end=cand.mid_end,
    )
    n = puzzle.clamp_solution_count(n)
    return PathResult(
        day=day.isoformat(),
        variant=variant,
        tier=tier,
        path_index=path_index,
        mc_hits=mc,
        solutions=n,
        elapsed_ms=int((time.perf_counter() - t0) * 1000),
        status="counted",
        **base,
    )


def evaluate_batch(args: tuple) -> list[PathResult]:
    """Worker entry: (day_iso, variant, tier, start_index, count, skip_list)."""
    day_iso, variant, tier, start_index, count, skip_list = args
    day = dt.date.fromisoformat(day_iso)
    skip = set(skip_list)
    out: list[PathResult] = []
    i = start_index
    produced = 0
    while produced < count:
        if i not in skip:
            out.append(evaluate_path(day, variant, tier, i))
            produced += 1
        i += 1
    return out


def _migrate_cache(path: Path) -> None:
    """Rewrite the cache to the current 20-column schema from either stale layout.

    Two legacy shapes are handled:
    - Old 17-col (no phased-depth fields): human_seat at [10], role strings at [11..12].
      Fix: insert bot_depth_mid/end/mid_end=0 in the right positions.
    - Truncated new 17-col: bot_depth_mid/end/mid_end injected at [10..12] but
      solutions/elapsed_ms/status were cut off.  Detected by last field being numeric
      (mc_hits) rather than a status word.  Fix: set solutions=-1, elapsed_ms=0,
      status=skipped_no_witness so path_index tracking still works.
    - Complete new 20-col rows: pass through unchanged.
    """
    import shutil
    import tempfile

    shutil.copy2(path, path.with_suffix(".csv.bak"))

    migrated: list[dict] = []
    with open(path, encoding="utf-8", newline="") as f:
        lines = f.readlines()

    for raw in lines[1:]:
        fields = next(csv.reader([raw.rstrip("\n")]), None)
        if not fields or not any(fields):
            continue
        n = len(fields)
        if n == len(_CSV_FIELDS):
            row = dict(zip(_CSV_FIELDS, fields))
        elif n == len(_OLD_CSV_FIELDS):
            if fields[-1].lstrip("-").isdigit():
                # Last field is numeric → it's mc_hits, not status; trailing 3 cols missing.
                row = dict(zip(_CSV_FIELDS[:n], fields))
                row["solutions"] = "-1"
                row["elapsed_ms"] = "0"
                row["status"] = "skipped_no_witness"
            else:
                # Old format: no phased-depth columns at all.
                row = dict(zip(_OLD_CSV_FIELDS, fields))
                row["bot_depth_mid"] = "0"
                row["bot_depth_end"] = "0"
                row["mid_end"] = "0"
        else:
            continue
        migrated.append(row)

    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".migrate-", suffix=".csv")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=_CSV_FIELDS)
            w.writeheader()
            for row in migrated:
                w.writerow({k: row.get(k, "") for k in _CSV_FIELDS})
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        os.unlink(tmp)
        raise


def _ensure_header(path: Path) -> None:
    """Create the CSV (and parents) with a header row if missing or empty.
    Migrates to the current schema if the existing header is stale.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size > 0:
        with open(path, encoding="utf-8", newline="") as f:
            existing = next(csv.reader(f), [])
        if list(existing) != list(_CSV_FIELDS):
            _migrate_cache(path)
        return
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.DictWriter(f, fieldnames=_CSV_FIELDS).writeheader()
        f.flush()
        os.fsync(f.fileno())


def append_results(
    rows: Iterable[PathResult], *, path: Path | None = None
) -> None:
    """Append evaluated paths (main thread only). Creates the file if needed."""
    dest = Path(path) if path is not None else _DEFAULT_CSV
    _ensure_header(dest)
    with open(dest, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=_CSV_FIELDS)
        for row in rows:
            w.writerow(asdict(row))
        f.flush()
        os.fsync(f.fileno())


def loaded_indices(
    day: str,
    variant: int,
    tier: str,
    *,
    path: Path | None = None,
) -> set[int]:
    dest = Path(path) if path is not None else _DEFAULT_CSV
    _ensure_header(dest)
    out: set[int] = set()
    with open(dest, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if (
                row.get("day") == day
                and int(row["variant"]) == variant
                and row.get("tier") == tier
            ):
                out.add(int(row["path_index"]))
    return out


def _row_to_path_result(row: dict) -> PathResult:
    mid = int(row["bot_depth_mid"]) if row.get("bot_depth_mid") not in (None, "") else 0
    end = int(row["bot_depth_end"]) if row.get("bot_depth_end") not in (None, "") else 0
    boundary = int(row["mid_end"]) if row.get("mid_end") not in (None, "") else 0
    return PathResult(
        day=row["day"],
        variant=int(row["variant"]),
        tier=row["tier"],
        path_index=int(row["path_index"]),
        starts_with=row["starts_with"],
        min_length=int(row["min_length"]),
        max_length=int(row["max_length"]),
        draw_mode=row["draw_mode"],
        goal=row["goal"],
        bot_depth=int(row["bot_depth"]),
        human_seat=int(row["human_seat"]),
        role_p1=row["role_p1"],
        role_p2=row["role_p2"],
        mc_hits=int(row["mc_hits"]),
        solutions=int(row["solutions"]),
        elapsed_ms=int(row["elapsed_ms"]),
        status=row["status"],
        bot_depth_mid=mid,
        bot_depth_end=end,
        mid_end=boundary,
    )


def find_cached_hit(
    day: str,
    variant: int,
    tier: str,
    *,
    path: Path | None = None,
) -> PathResult | None:
    dest = Path(path) if path is not None else _DEFAULT_CSV
    _ensure_header(dest)
    with open(dest, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if (
                row.get("day") == day
                and int(row["variant"]) == variant
                and row.get("tier") == tier
                and row.get("status") == "counted"
                and puzzle.solutions_acceptable(int(row["solutions"]), tier)  # type: ignore[arg-type]
            ):
                return _row_to_path_result(row)
    return None


def _read_proc_stat() -> tuple[int, int]:
    """Return (idle, total) jiffies from /proc/stat."""
    with open("/proc/stat", encoding="utf-8") as f:
        parts = f.readline().split()
    # cpu user nice system idle iowait irq softirq steal ...
    nums = [int(x) for x in parts[1:]]
    idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
    total = sum(nums)
    return idle, total


def cpu_percent(interval: float = CPU_SAMPLE_S) -> float:
    """Sample system CPU utilization over `interval` seconds."""
    idle1, total1 = _read_proc_stat()
    time.sleep(interval)
    idle2, total2 = _read_proc_stat()
    didle = idle2 - idle1
    dtotal = total2 - total1
    if dtotal <= 0:
        return 0.0
    return max(0.0, min(100.0, 100.0 * (1.0 - didle / dtotal)))


def _mp_context():
    """Prefer fork on Linux so workers don't re-exec __main__ (breaks on stdin/-c)."""
    if "fork" in mp.get_all_start_methods():
        return mp.get_context("fork")
    return mp.get_context("spawn")


def explore_slot(
    day: dt.date,
    variant: int,
    tier: puzzle.Tier,
    *,
    csv_path: Path | None = None,
    progress: Callable[[str], None] | None = None,
    batch_size: int = BATCH_SIZE,
    max_seconds: float | None = None,
    aggressive_pool: bool = False,
) -> puzzle.PuzzleSpec | None:
    hits = explore_collect(
        day,
        variant,
        tier,
        csv_path=csv_path,
        progress=progress,
        batch_size=batch_size,
        max_seconds=max_seconds,
        max_hits=1,
        aggressive_pool=aggressive_pool,
    )
    return hits[0] if hits else None


def explore_collect(
    day: dt.date,
    variant: int,
    tier: puzzle.Tier,
    *,
    csv_path: Path | None = None,
    progress: Callable[[str], None] | None = None,
    batch_size: int = BATCH_SIZE,
    max_seconds: float | None = None,
    max_hits: int = 1,
    aggressive_pool: bool = False,
) -> list[puzzle.PuzzleSpec]:
    """Parallel path search; collect up to `max_hits` acceptable puzzles."""
    dest = Path(csv_path) if csv_path is not None else _DEFAULT_CSV
    # Create the exploration cache up front so appends never race a missing file.
    _ensure_header(dest)

    day_s = day.isoformat()
    t0 = time.monotonic()

    cached = find_cached_hit(day_s, variant, tier, path=dest)
    if cached is not None and max_hits > 0:
        if progress:
            progress(
                f"variant{variant} {tier}: reusing cached path {cached.path_index}"
            )
        return [cached.to_puzzle()]

    done = loaded_indices(day_s, variant, tier, path=dest)
    next_index = (max(done) + 1) if done else 0
    global _active_pool_size, _active_cpu_limit
    pool_size = min(_active_pool_size, POOL_MAX)
    cpu_limit = _active_cpu_limit
    ctx = _mp_context()
    collected: list[puzzle.PuzzleSpec] = []
    cpus = os.cpu_count() or 4

    if progress:
        progress(
            f"Exploring variant{variant} ({tier}) — "
            f"phased-depth witness-filter + parallel path search "
            f"(pool start={pool_size}, cpu limit={cpu_limit:.0f}%, "
            f"max_hits={max_hits})…"
        )

    while len(collected) < max_hits:
        if max_seconds is not None and (time.monotonic() - t0) >= max_seconds:
            _active_pool_size = pool_size
            _active_cpu_limit = cpu_limit
            if progress and not collected:
                progress(
                    f"variant{variant} {tier}: time budget exhausted "
                    f"({max_seconds:.0f}s) — no hit"
                )
            return collected

        jobs: list[tuple] = []
        for w in range(pool_size):
            start = next_index + w * batch_size
            jobs.append((day_s, variant, tier, start, batch_size, []))

        grow_after = False
        with ctx.Pool(processes=pool_size) as pool:
            async_results = [
                pool.apply_async(evaluate_batch, (job,)) for job in jobs
            ]
            pct = cpu_percent(CPU_SAMPLE_S)
            if progress:
                progress(
                    f"variant{variant} {tier}: pool={pool_size} "
                    f"cpu={pct:.0f}% (scale if < {cpu_limit:.0f}%) "
                    f"hits={len(collected)}/{max_hits}"
                )
            if pct >= cpu_limit:
                if cpu_limit > CPU_TARGET_AFTER_HIT:
                    cpu_limit = CPU_TARGET_AFTER_HIT
                    if progress:
                        progress(
                            f"variant{variant} {tier}: cpu {pct:.0f}% ≥ prior "
                            f"limit — holding pool={pool_size}, new scale "
                            f"limit={cpu_limit:.0f}%"
                        )
                else:
                    if progress:
                        progress(
                            f"variant{variant} {tier}: holding pool={pool_size} "
                            f"(cpu {pct:.0f}% ≥ {cpu_limit:.0f}%)"
                        )
            else:
                grow_after = True
            batches = [ar.get() for ar in async_results]

        flat: list[PathResult] = []
        for batch in batches:
            flat.extend(batch)
            for row in batch:
                done.add(row.path_index)
                if row.status == "counted" and puzzle.solutions_acceptable(
                    row.solutions, tier
                ):
                    spec = row.to_puzzle()
                    if not any(
                        h.to_dict() == spec.to_dict() for h in collected
                    ):
                        collected.append(spec)
                        if progress:
                            progress(
                                f"HIT variant{variant} {tier} "
                                f"goal={spec.goal} len={spec.min_length}-"
                                f"{spec.max_length} sols={puzzle.format_solutions(spec.solutions)} "
                                f"path={row.path_index}"
                            )
                        if len(collected) >= max_hits:
                            break
            if len(collected) >= max_hits:
                break

        next_index += pool_size * batch_size

        if flat:
            append_results(flat, path=dest)
            if progress:
                counted = sum(1 for r in flat if r.status == "counted")
                skipped = sum(
                    1 for r in flat if r.status == "skipped_no_witness"
                )
                progress(
                    f"variant{variant} {tier}: wrote {len(flat)} paths "
                    f"({counted} counted, {skipped} skipped) "
                    f"next_index={next_index}"
                )

        if grow_after and pool_size < POOL_MAX:
            pool_size += 1
            if progress:
                progress(
                    f"variant{variant} {tier}: scaling pool → {pool_size}"
                )

        _active_pool_size = min(pool_size, POOL_MAX)
        _active_cpu_limit = cpu_limit

        if len(collected) >= max_hits:
            return collected

    return collected


def explore_variant_session(
    day: dt.date,
    variant: int,
    *,
    tier_seconds: float,
    catalog_path: Path,
    csv_path: Path,
    tier_remaining: dict[puzzle.Tier, int],
    progress: Callable[[str], None] | None = None,
    aggressive_pool: bool = True,
) -> list[puzzle.PuzzleSpec]:
    """Catalog scan + parallel paths for one variant; per-tier time budget."""
    import puzzle_scan

    hits: list[puzzle.PuzzleSpec] = []
    # Dedup key: (tier, starts_with, goal, draw_mode) — prevents the catalog
    # from returning the same terminal position multiple times per session.
    seen_keys: set[tuple] = set()
    role_p1, role_p2 = state.variant_roles(variant)

    def dedup_key(h: puzzle.PuzzleSpec) -> tuple:
        return (h.tier, "".join(h.starts_with), h.goal, h.draw_mode)

    def accept(h: puzzle.PuzzleSpec) -> bool:
        k = dedup_key(h)
        if k in seen_keys:
            return False
        seen_keys.add(k)
        return True

    if progress:
        progress(
            f"variant{variant} session {role_p1} vs {role_p2} "
            f"tier_budget={tier_seconds:.0f}s quotas={dict(tier_remaining)}"
        )

    for tier in ("easy", "medium", "hard"):
        tier_t0 = time.monotonic()

        def tier_time_left() -> float:
            return max(0.0, tier_seconds - (time.monotonic() - tier_t0))

        if tier_remaining[tier] <= 0:
            continue

        if progress:
            progress(
                f"variant{variant} {tier}: phase start "
                f"budget={tier_seconds:.0f}s need={tier_remaining[tier]}"
            )

        # Catalog scan phase for this tier.
        consecutive_skips = 0
        while tier_remaining[tier] > 0 and tier_time_left() > 5:  # type: ignore[literal]
            try:
                hit = puzzle_scan.scan_and_find(
                    day,
                    variant,
                    tier,  # type: ignore[arg-type]
                    catalog_path=catalog_path,
                    progress=progress,
                    max_seconds=min(tier_time_left(), 120.0),
                )
            except RuntimeError:
                break
            if not accept(hit):
                consecutive_skips += 1
                if progress:
                    progress(
                        f"DEDUP SKIP v{variant} {tier} starts={''.join(hit.starts_with)} goal={hit.goal}"
                    )
                if consecutive_skips >= 3:
                    break
                continue
            consecutive_skips = 0
            hits.append(hit)
            tier_remaining[tier] -= 1
            if progress:
                progress(
                    f"CATALOG HIT v{variant} {tier} len={hit.min_length}-"
                    f"{hit.max_length} sols={puzzle.format_solutions(hit.solutions)} goal={hit.goal}"
                )

        # Path explorer phase for this tier.
        if tier_remaining[tier] <= 0 or tier_time_left() <= 0:
            continue
        batch = explore_collect(
            day,
            variant,
            tier,  # type: ignore[arg-type]
            csv_path=csv_path,
            progress=progress,
            max_seconds=tier_time_left(),
            max_hits=tier_remaining[tier],
            aggressive_pool=aggressive_pool,
        )
        for hit in batch:
            if not accept(hit):
                if progress:
                    progress(
                        f"DEDUP SKIP v{variant} {tier} starts={''.join(hit.starts_with)} goal={hit.goal}"
                    )
                continue
            hits.append(hit)
            tier_remaining[tier] -= 1

    return hits
