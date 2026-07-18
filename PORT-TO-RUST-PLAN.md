# Port to Rust — Kissytape

Plan drafted by Claude Sonnet 4.6, reviewed by Claude Fable 5 for architecture adjustments and security notes. 2026-07-18.

---

## Rust Rewrite Plan

### Architecture

```
kissytape/
├── Cargo.toml
├── src/
│   ├── main.rs
│   ├── cli.rs              # clap derive
│   ├── game/
│   │   ├── state.rs        # roles, 64 pairs, variants, cascade CSV, apply_move
│   │   ├── win.rs          # greedy non-overlapping pattern matching
│   │   ├── bots.rs         # minimax + transposition cache
│   │   ├── sequences.rs    # pattern census, distance-to-win
│   │   └── save.rs         # compact board encoding + save strings
│   ├── ui/
│   │   ├── play.rs         # game loop TUI (ratatui + crossterm)
│   │   ├── setup.rs        # setup menu TUI
│   │   ├── render.rs       # ANSI render helpers, run highlighting
│   │   └── theme.rs        # GOLF / KISSY themes
│   ├── net/
│   │   ├── session.rs      # NetSession: send/recv, phase gating, seq tracking
│   │   ├── proto.rs        # HELLO/WELCOME/MOVE/PING/BYE, framing
│   │   └── crypto.rs       # Curve25519 ECDH + XSalsa20-Poly1305 Box, fingerprint
│   └── puzzle/
│       ├── spec.rs         # PuzzleSpec, tier defs
│       ├── pool.rs         # daily slot picks (seeded RNG)
│       ├── explore.rs      # indexed path explorer (rayon workers)
│       ├── scan.rs         # catalog-driven scan
│       ├── catalog.rs      # CSV I/O (probe_day_explore.csv)
│       └── cache.rs        # atomic JSON puzzle cache
```

### Key Decisions (original plan)

- Board: `u64` bitmask (2bpp) for game logic, `Vec<Stone>` for display
- TUI: `ratatui` + `crossterm`; networking in background via `tokio`
- Crypto: `x25519-dalek` + `xsalsa20poly1305` (wire-compatible with PyNaCl)
- Puzzle RNG: `rand_chacha` (seeded from calendar date)
- Balance CSV: embedded with `include_str!()`
- Error handling: `thiserror` in libs, `anyhow` in app

### Phasing

1. **Game engine** (state, win, bots) — port + parity test
2. **CLI + local TUI** (human vs human, bot play)
3. **Save state + puzzle system**
4. **Netcode** (highest risk — interop test Rust ↔ Python)
5. **Puzzle generation tooling** (offline)

---

## Fable Architecture Review

### 1. Architecture Concerns

**A. The `u64` bitmask board is mathematically broken — plan's biggest error.**
50 × 2bpp = 100 bits. A `u64` holds only 32 stones. Worse: the actual game caps at ~190 stones (`max_moves=128` in `state.py:799` + `start_with` prefixes up to 64 entries in `net.py:220`). Also Wilds appear only in *goal patterns*, not board stones — so it's 1bpp, and still won't fit `u64` or `u128`.

**Fix**: Use `Vec<u8>` ASCII bytes (or `SmallVec<[u8; 192]>`). This is exactly what the **existing Rust engine already uses**.

**B. The plan ignores `engine/` — 1,273 LOC of working, parity-validated Rust already exists.**
`engine/src/{search,win,count,types}.rs` implements win detection, minimax with transposition cache, rare-draw resolution, byte-slice boards. Phase 1 as written re-does finished work. Instead: vendor `engine/src` into `src/game/`, put the PyO3 bindings behind `#[cfg(feature = "python")]`. Phase 1 shrinks to porting `state.py`'s role-pair/cascade logic only.

**C. `tokio` is overkill for this netcode.** One TCP connection, ≤1 KB frames, turn-based, 2 s heartbeat. Use `std::net::TcpStream` with read timeouts on a dedicated reader thread, plus `std::sync::mpsc` into the ratatui event loop. This deletes `tokio` entirely and eliminates the async/sync bridge — also moots the rayon/tokio mixing hazard.

**D. Phase 3 puzzle parity is unachievable as specified.** Python's `random.Random(date_string)` is MT19937 with Python-specific seeding and algorithm — `rand_chacha` *cannot* reproduce those streams. Must explicitly choose: (a) port MT19937 + Python's seeding, or (b) clean break (Rust daily puzzles differ from Python's for same date), using the catalog CSV + cache JSON as the compatibility layer. The plan must pick one.

**E. Global-state migration is correct but incomplete.** `bots.py` temporarily mutates `IGNORED_PATTERNS` per-branch via `_ignored_branch()` (`bots.py:28`). The existing engine already passes `ignored` explicitly — carry that pattern; don't reintroduce interior mutability.

---

### 2. Crate Selection Notes

- **`sodiumoxide` is unmaintained** (formally ended 2021). Remove entirely.
- **`xsalsa20poly1305` is deprecated/archived** — RustCrypto renamed it `crypto_secretbox`. But neither is correct, because:
- **NaCl `Box` ≠ x25519-dalek + XSalsa20-Poly1305 glued together.** PyNaCl's `Box` runs X25519 ECDH → **HSalsa20 key derivation** → XSalsa20-Poly1305 with random 24-byte nonce prepended (hence `MIN_MSG_BYTES = 40` = 24 + 16). Skip the HSalsa20 step and Phase 4's interop test fails silently. Use the RustCrypto **`crypto_box`** crate, which implements exactly this construction including nonce-prepended encryption.
- **Drop `num_cpus`**: `std::thread::available_parallelism()` (Rust 1.59+) replaces it; rayon already defaults to it.
- Versions: `thiserror = "2"`, `rand = "0.9"` / `rand_chacha = "0.9"` are current. Use `ratatui`'s re-exported `crossterm` to avoid version skew.

---

### 3. Security Issues

**A. Reflection attack — most substantive finding.**
NaCl `Box` derives one shared symmetric key for both directions. Both sides start `send_seq = 0` / `recv_seq = -1` (`net.py:251-252`); `MOVE`/`PING`/`BYE` share a phase gate (`net.py:62-67`). An on-path attacker can reflect a peer's own ciphertext back and it authenticates perfectly — injecting a player's own stone as the opponent's move. Fix: **bind direction** — derive per-direction subkeys (HKDF over the Box shared secret with `"host->join"` / `"join->host"` labels), or add a validated `from: host|join` field in every message. A `from` field is backward-deployable to the Python version.

**Q1 (XSalsa20 vs ChaCha20):** Keep exact NaCl Box wire format through Phase 4 via `crypto_box` crate. Bump `PROTO_VERSION` to 2 with split-key ChaCha20-Poly1305 only *after* Python is retired. Conflating protocol migration with rewrite bugs is expensive.

**Q2 (seq overflow):** Keep `u32` on the wire — Python enforces `0 <= seq < 2**32` (`net.py:163`). Internally: `self.send_seq.checked_add(1).ok_or(ProtocolError::SeqExhausted)?`. Never wrap. At 1 msg/2 s this exhausts in 270 years; the error path is for correctness.

**Q3 (framing cap):** 1024 is correct — largest HELLO (64-entry `start_with`) fits comfortably. Mirror Python order: length check before allocation, deadline on every read, `Vec::with_capacity(msg_len)` only post-validation.

**Q4 (board hash truncation):** 32 bits is fine for accidental-desync detection inside an already-authenticated channel. It is not a security boundary — the peer computes the hash themselves, so a malicious client "forges" it trivially. Don't grow it; stop describing it in security terms. Real trust model: both clients validate all rules locally.

**Q5 (fingerprint):** 64 bits (`sha256(sorted)[:8].hex()`, `net.py:135-138`) permits a birthday-style MITM grind: find `(pk_M, pk_M')` with same fingerprint in ~2^32 keygens. Two upgrades: (1) widen to 32 hex chars / 128-bit — free; (2) optional PSK/room-code mixed into key derivation (`spake2` crate, magic-wormhole style) converts the verbal ceremony into automatic mutual auth and also fixes the pre-handshake DoS (anyone connecting first takes the single accepted connection, `net.py:353-354`).

**Q6 (`include_str!`):** Safe. 392 KB, negligible binary bloat, compresses well. Parse once into a `LazyLock`. `probe_day_explore.csv` and `puzzles-cache.json` correctly remain runtime I/O — but put them under **`dirs::data_dir()`**, not CWD.

**Q7 (rayon + tokio):** Mooted if you drop tokio. If kept: never call rayon joins from a tokio worker thread; bridge with `spawn_blocking` or a oneshot channel.

**Q8 (minimax panic safety):** With `&[u8]` boards and `i64` scores the overflow risk is zero. The hazard was specific to the broken u64 bitmask. Still set `overflow-checks = true` in `[profile.release]` — costs nothing for a TUI binary. Enable `crypto_box`'s zeroize-on-drop for secret keys.

---

### 4. Missing Pieces

1. **Reflection attack direction binding** — absent from the original plan's security list
2. **`_recv_exact` semantics without tokio**: `TcpStream::set_read_timeout` + deadline loop replicates Python's `select()` loop (`net.py:74-92`)
3. **MT19937 decision** — must be explicit before Phase 3 starts
4. **`is_host` field** in `NetSession` is stored but never used (Python does the same, `net.py:250`) — actually use it in the rewrite for direction binding and turn-order enforcement on received MOVEs
5. **Data file locations**: adopt XDG paths (`dirs::data_dir()`), read legacy CWD locations as migration fallback
6. **Windows support**: crossterm gives it nearly free — add CI matrix row or explicitly declare Linux-only
7. **Bot personality quirk**: `bot_choose` deliberately plays the *opposite* move every `(depth+1)`th turn (`bots.py:360-373`), load-bearing for balance data. Easy to "clean up" accidentally. Add a regression test
8. **Save-string fixture corpus**: capture real Python-generated saves now, test Rust against those bytes, not its own output

---

### 5. Suggested Adjustments

| # | Change |
|---|--------|
| 1 | **Board**: `Vec<u8>` ASCII, matching existing engine. Revisit bitmasks only if profiling demands (`[u64; 3]` at 1bpp + length, not `u64` at 2bpp) |
| 2 | **Phase 1 → "adopt and extend"**: vendor `engine/src` as `src/game/`, feature-gate PyO3. Saves weeks, preserves parity already earned |
| 3 | **Drop tokio**: `std::net` + reader thread + mpsc. Drop `num_cpus`. Crypto = `crypto_box` + `sha2` + `hex` |
| 4 | **Two-step protocol**: v1 = exact PyNaCl Box interop (Phase 4), v2 = split-direction ChaCha20-Poly1305 after Python retired. Add `from` field to v1 for direction binding |
| 5 | **Fingerprint**: widen to 128 bits; consider PSK/PAKE room codes (`spake2` crate) |
| 6 | **Puzzle RNG**: decide MT19937-port vs clean-break before Phase 3 starts |
| 7 | **Versions**: `thiserror = "2"`, `rand = "0.9"`, ratatui with re-exported crossterm |
| 8 | **Dev extras**: fixture-based interop tests (captured Python frames/saves), `overflow-checks = true` in release profile, `zeroize` on crypto key types |

---

## Revised Dependency List

```toml
[dependencies]
# TUI
ratatui = "0.29"              # re-exports crossterm, pin to same version

# CLI
clap = { version = "4", features = ["derive"] }

# Crypto (NaCl Box wire-compatible: X25519 + HSalsa20 + XSalsa20-Poly1305)
crypto_box = "0.9"            # replaces sodiumoxide + xsalsa20poly1305 + x25519-dalek
sha2 = "0.10"                 # fingerprint + board hash
hex = "0.4"

# Serialization
serde = { version = "1", features = ["derive"] }
serde_json = "1"

# CSV data
csv = "1"

# Error handling
thiserror = "2"
anyhow = "1"

# Parallelism (puzzle generation)
rayon = "1"

# RNG (seeded puzzles — MT19937 port or clean-break TBD)
rand = "0.9"

# Date/time (puzzle seeds, local date)
chrono = { version = "0.4", features = ["serde"] }

# XDG data dirs (cache/catalog file locations)
dirs = "5"

# Logging
tracing = "0.1"
tracing-subscriber = { version = "0.3", features = ["env-filter"] }

[dev-dependencies]
proptest = "1"

[profile.release]
overflow-checks = true        # free for a TUI binary; catches bitmask math bugs
```

---

## Three Hard Blockers Before Implementation

1. **Board representation**: `u64` bitmask math is wrong. Use `Vec<u8>` ASCII matching the existing engine.
2. **Crypto crate**: `sodiumoxide`/`xsalsa20poly1305` will silently break interop without HSalsa20. Use `crypto_box`.
3. **Phase 1 scope**: `engine/src` is the starting point, not something to rewrite from scratch.
