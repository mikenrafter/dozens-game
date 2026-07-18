# Puzzle Mode — Implementation Plan

## Goal

Add a daily seeded **puzzle mode**: one puzzle per top-5 variant, solved offline
against a bot under min/max length + starts-with constraints. Cache results and
solved flags durably; wire into setup menu + save strings; ship via red-green TDD.

---

## Domain model

### Puzzle constraints (always present)

| Field | Meaning |
|---|---|
| `min_length` | Final board length must be ≥ this |
| `max_length` | Final board length must be ≤ this |
| `starts_with` | Deterministic `X`/`O` prefix (never `?`) |

`gap = max_length - min_length` ∈ `{2, 4}` only.

### Difficulty score

```
difficulty = num_solutions × (max_length − min_length)
```

| Tier | Count/day | gap | solutions | length bounds | starts-with len | bot depth | score |
|---|---|---|---|---|---|---|---|
| **hard** | exactly **2** | 2 | 1 | `min > 30` | 5–10 | 8–9 | **2** (red) |
| **medium** | **1–2** | 4 | 2 | `min > 20` | 4–8 | 6–8 | **8** (orange) |
| **easy** | **1–2** (remainder) | 4 | 3 | `max ≤ 30` | 3–6 | 4–7 | **12** (yellow) |

Hard + medium + easy = **5**. Seed chooses how many medium vs easy (1–2 each)
and which variants get which tier (any permutation).

### Randomized per puzzle (seeded, not free-form UI)

Anything not fixed by the tier table is drawn from the day seed:

- draw mode ∈ `{neither, rare, mover}`
- goal ∈ `{win, lose, draw}` (human’s outcome at terminal length)
- human seat ∈ `{P1, P2}` (other seat = bot at chosen depth)
- exact `min_length` / `max_length` within tier bounds
- exact `starts_with` stone string (length in tier range)
- exact bot depth in tier range
- tier→variant assignment

Roles come from `state.VARIANTS[n]` for that puzzle’s variant index.

### Solution definition

Against the fixed bot (`bot_choose` at puzzle depth, same draw flags / roles /
ignored-pattern rules as live play): a **solution** is a distinct sequence of
**human** moves such that the game terminates with the puzzle `goal` and
`min_length ≤ len(board) ≤ max_length`.

- Bot replies are unique → branching is only on human turns.
- Terminal before `min_length`, or past `max_length` without the goal → not a
  solution (and exceeds max → puzzle failure in play).
- Solver must find configs with **exactly** the tier’s solution count.

---

## Seed & day travel

- Seed material: **full calendar date** `YYYY-MM-DD` (local date unless we already
  standardize elsewhere — use `datetime.date.today()` / selected day).
- RNG: `random.Random(seed_string)` (or `hashlib`→int) so exploration is
  reproducible across runs.
- UI: when puzzle mode is on, navigate **last 10 days** inclusive of today
  (offsets 0…9). Changing day triggers ensure/generate for that day only.
- Do **not** precompute other days.

---

## Solver (`puzzle.py` + `puzzle_explore.py`)

### Outcome mapping (human-centric)

| goal | terminal `apply_move` result |
|---|---|
| `win` | winner == human seat |
| `lose` | winner == bot seat |
| `draw` | no decisive win/lose before `min_length` (ongoing or `DRAW` in window) |

Length at that terminal must satisfy `min_length ≤ len ≤ max_length`.

### Search method (revised — catalog + piecemeal depth-12 bot)

1. **Shared state catalog** (`puzzle.state.catalog.csv`) — every analyzed board
   records roles, draw mode, kind (win/draw/extend), winner, **seal pattern**,
   analyzer depth, best move. Later runs reuse entries (no re-search).
2. **Piecemeal bot** (`bots.bot_probe` / `bot_best_move` + search `cache`) —
   analyze one state at a time; transposition cache shared across a scan.
   Adaptive depth ramps to **12** near terminals.
3. **Sequential scan** (`puzzle_scan.scan_and_find`) — walk principal
   variations + targeted forks; mint tier puzzles from cataloged terminals /
   survive-draw positions; `count_solutions` only on minted candidates.
4. **Draw goal** — no decisive win/lose before `min_length` (ongoing or DRAW
   in window).
5. Fallback to indexed path explorer only if the scan exhausts.

### Generation loop (one day)

1. `plan_day_tiers(day)` → 2 hard + 1–2 medium + remainder easy.
2. For each (variant, tier) not already in `puzzles-cache.json`, run the
   pooled explorer until a matching path is found (or reclaim one from the
   exploration CSV).
3. UI still warns that calculation can take a while.

---

## Cache (`puzzles_cache.py` + exploration CSV)

Files (repo root):

- `puzzles-cache.json` / `puzzles-cache.new.json` — solved daily puzzles (atomic)
- `puzzle.exploration.cache.csv` — append-only path evaluations (gitignore)

### Atomic puzzle-cache write

1. Serialize full cache dict to `puzzles-cache.new.json` (flush + fsync).
2. `os.replace(new, final)`.

### Startup recovery

If `puzzles-cache.new.json` exists → `os.replace` onto `puzzles-cache.json`.

### Semantics

- Keyed by date string → list/dict of 5 puzzles + `solved: bool` per puzzle.
- **Never** delete older days when writing.
- Mark solved by rewriting whole cache atomically.
- `ensure_day(day)`: if day present → return; else generate → merge → atomic write.
- Add `puzzles-cache.json` / `puzzles-cache.new.json` to `.gitignore` (user progress).

---

## Setup menu (`setup_menu.py`)

### `GameSetup` additions

- `puzzle_mode: bool = False`
- `puzzle_day: date` (default today)
- optional `active_puzzle: Puzzle | None` when starting from a variant row

### UI

1. **Checkbox row immediately above Advanced**: `Puzzle mode  [ ]`
2. When on:
   - Show day selector (e.g. `Day  2026-07-16  (←/→ last 10)`).
   - On day change / first enable: call `ensure_day` with a clear “Calculating
     puzzles…” message (stdout / menu banner) — only that day.
   - **Gray out entire Match box** (dim all match rows; skip them in
     `focusable_ids`; ignore left/right/space on those ids).
   - **Ignore pastes**: if `puzzle_mode`, do not apply import paste / stray
     printables into import (early-continue).
   - Variant rows annotated with puzzle info + difficulty color:
     - hard score `2` → red
     - medium → orange
     - easy → yellow
   - If that puzzle’s `solved` → **whole variant row unilaterally green**
     (overrides difficulty color).
3. Enter starts game with that variant’s puzzle full state (roles, depths,
   draw flags, starts_with, min/max/goal stored on setup for play validation).
4. Advanced remains available but puzzle mode forces variant list path for the
   five puzzles (advanced checkbox can stay off while puzzle mode on; toggling
   puzzle on should not require advanced).

### Match box gray-out

Reuse dim/`fg_dim` (or a dedicated muted wash) for every Match row when
`puzzle_mode`; focus never lands there.

---

## Play / win check (`ui.py` / thin helper)

During a puzzle game:

- One human + one bot as specified.
- Track length; if `len > max_length` without valid goal → fail (not solved).
- On terminal outcome: if goal matches **and** length in `[min, max]` → mark
  solved in cache (atomic).
- Rematch returns to setup with puzzle mode still on / same day.

---

## Save string (`save_state.py`)

Append mode flag after draw char:

```
Dozens [enc, role1, role2, N, S]   # standard
Dozens [enc, role1, role2, N, P]   # puzzle
```

- `encode_save(..., puzzle_mode: bool = False)` → `S` / `P`
- `parse_save` reads trailing `S`/`P` if present (backward compatible: missing → `S`)
- Puzzle-mode pastes still ignored in menu; encoding is for copy/`C` consistency.

---

## Module layout

| File | Role |
|---|---|
| `puzzle.py` | Params, solution counting, day generation |
| `puzzles_cache.py` | Load/save/atomic/recover/`ensure_day` |
| `setup_menu.py` | Puzzle checkbox, day nav, gray match, annotations |
| `save_state.py` | `S`/`P` suffix |
| `ui.py` | Puzzle play outcome → mark solved |
| `plan.md` | This plan (kept updated) |
| `tests/test_puzzle*.py` | TDD suite |

---

## TDD order (red → green)

1. **Difficulty / tier validators** — score formula; hard/medium/easy shape checks.
2. **Solution counter** — tiny synthetic boards / mocked bot or shallow fixed
   roles so counts are deterministic and fast.
3. **Day generation determinism** — same date → same five puzzles; different
   date → different; always 2 hard + medium/easy summing to 5; one per variant.
4. **Cache atomicity & recovery** — write via `.new` + replace; startup recovers
   orphan `.new`; never drops prior days; `solved` persists.
5. **Save `S`/`P`** — encode/parse roundtrip; legacy without flag → standard.
6. **Setup helpers** — puzzle_mode excludes match ids from focus; paste ignored
   when puzzle on; annotation color helpers (red/orange/yellow/green).
7. **Integration smoke** — `ensure_day` populates cache; marking solved updates
   only that puzzle.

Prefer unit tests with short max lengths / patched `bot_choose` where full
search would be slow; one optional slower generation test marked or capped.

---

## Open decisions (locked for implementation)

1. **Colors**: hard `#e74c3c`-ish red, medium orange `#e67e22`, easy yellow
   `#f1c40f`; solved → theme `ok` green unilaterally.
2. **Cache path**: `Path(__file__).resolve().parent / "puzzles-cache.json"`.
3. **Progress UX**: print/banner `Calculating puzzles for YYYY-MM-DD…` before
   generation; optional per-variant progress callback.
4. **Human seat**: randomized; Match box gray means seats aren’t editable —
   puzzle supplies both depths (human=`None`, bot=`depth`).
5. **Goal “lose”**: human loses (bot wins) inside the length window.
6. **Generation failure**: keep sampling with seeded RNG; if a hard timeout is
   needed later, widen search — v1 loops until constraints met (tests use
   tiny/mocked spaces).

---

## Non-goals (v1)

- CLI flag for puzzle mode (menu-only is enough).
- Sharing puzzle saves as a way to unlock solved state.
- Clearing or pruning the cache.
- Parallel generation of multiple days.
