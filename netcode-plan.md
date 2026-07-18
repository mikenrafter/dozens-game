# Netcode Plan: Kissytape LAN/Tailnet Multiplayer

## Context

Add secure 2-player LAN/Tailnet multiplayer to the Dozens/Kissytape TUI game. The game is turn-based and fully deterministic from initial config + move sequence. Only moves (X/O stone choice — free per turn, not parity-fixed) transit the wire. Deployment target is LAN or Tailscale (WireGuard-encrypted), but MITM cannot be ruled out. Primary threat: malicious payload causing RCE or DoS. Authentication: libsodium Box (Curve25519 ephemeral keypairs, fingerprint confirmed out-of-band).

Post-review fixes incorporated from Fable security audit:
- HELLO uses minimal JSON schema (not `encode_save()`) to avoid regex/int-parsing attack surface
- Phase state machine gates message types by phase
- Turn ownership validated before applying remote moves
- Thread teardown uses `shutdown(SHUT_RDWR)` before `close()` to avoid fd-reuse UAF
- Minimum ciphertext size check before decrypt
- Strict `seq == recv_seq + 1` (not just `> recv_seq`)
- Board hash included in MOVE for silent desync detection
- `**payload` splat replaced by named field extraction

UX additions:
- Heartbeat (PING) protocol — active player sends PING every ~2s while thinking
- Waiting side shows bot-style dot animation; asterisk flash when remote move arrives
- 4s attention burst: border flash (off→on×2, 600ms) + terminal BEL if no PING/MOVE arrives

## Dependency Setup

**CREATE `pyproject.toml`** (root level — no root-level one exists yet):
```toml
[tool.poetry]
name = "kissytape"
version = "0.1.0"
description = "Dozens / Kissytape TUI game"
authors = []
packages = []

[tool.poetry.dependencies]
python = "^3.10"
pynacl = "^1.5"

[build-system]
requires = ["poetry-core"]
build-backend = "poetry.core.masonry.api"
```
`packages = []` avoids conflicts with the Maturin engine build.

**MODIFY `flake.nix`**: Add `pkgs.python3Packages.pynacl` to devShells packages list.

## New File: `net.py`

### Constants, Exception, Phase

```python
import enum

MAX_MSG_BYTES = 1024
MIN_MSG_BYTES = 40          # nacl overhead: 24-byte nonce + 16-byte Poly1305 tag
HANDSHAKE_TIMEOUT_S = 30.0
DEFAULT_PORT = 6543
PROTO_VERSION = 1
HEARTBEAT_INTERVAL_S = 2.0  # active player sends PING every 2s while thinking
ATTENTION_TIMEOUT_S = 4.0   # waiting player flashes+beeps after 4s of silence

class ProtocolError(Exception):
    pass

class Phase(enum.Enum):
    HANDSHAKE = "handshake"
    CONFIG = "config"
    PLAYING = "playing"
    CLOSED = "closed"

# Type allowlist per phase — unknown types always rejected post-decrypt
_PHASE_TYPES: dict[Phase, frozenset[str]] = {
    Phase.HANDSHAKE: frozenset(),
    Phase.CONFIG: frozenset({"HELLO", "WELCOME"}),
    Phase.PLAYING: frozenset({"MOVE", "PING", "BYE"}),
    Phase.CLOSED: frozenset(),
}
```

### Framing

**`_recv_frame(sock, deadline_mono: float) -> bytes`** — single choke-point for all inbound data:
1. `remaining = deadline_mono - time.monotonic()`; if ≤ 0 raise `TimeoutError`
2. `select.select([sock], [], [], remaining)` → raise `TimeoutError` if nothing
3. `_recv_exact(sock, 4, deadline_mono)` → header bytes; `ConnectionError` on EOF
4. `struct.unpack(">I", header)` → `msg_len` (uint32, cannot underflow)
5. **Before allocating**: `if msg_len < MIN_MSG_BYTES: raise ProtocolError("undersized")`; `if msg_len > MAX_MSG_BYTES: raise ProtocolError("oversized")` — neither reads further
6. `_recv_exact(sock, msg_len, deadline_mono)` → ciphertext

`_recv_exact(sock, n, deadline_mono)` loops calling `sock.recv(remaining_bytes)` with per-call `select.select` honoring the absolute deadline; raises `ConnectionError` on EOF.

Public-key handshake uses `_recv_exact_pubkey(sock, deadline_mono)` → reads exactly 32 bytes (separate from framing to avoid confusion with Box-encrypted frames).

**`_send_frame(sock, data: bytes)`**: assert `MIN_MSG_BYTES <= len(data) <= MAX_MSG_BYTES`; prepend `struct.pack(">I", len(data))`; `sendall`.

### Validation

**`_fingerprint(pk_a: bytes, pk_b: bytes) -> str`**:
```python
pair = sorted([pk_a, pk_b])
return hashlib.sha256(pair[0] + pair[1]).digest()[:8].hex()  # 8 bytes = 16 hex chars, symmetric
```

**`_validate_message(msg, phase: Phase, expected_type: str | None = None) -> dict`**:
1. Must be `dict` (not list, str, etc.)
2. `"type"` must exist, be `str`, be in `_PHASE_TYPES[phase]` (allowlist gated by phase)
3. `"seq"` must be `type(v) is int` (not bool subclass, not float, not str)
4. `0 <= seq < 2**32` (bounded)
5. If `expected_type` provided: `msg["type"] == expected_type`
6. If `msg["type"] == "MOVE"`:
   - `msg.get("stone").encode("utf-8") in (b"X", b"O")` — exact byte match
   - `"board_hash"` must exist and be an 8-char hex string
7. PING has no extra required fields beyond seq/type

### `NetSession`

```python
class NetSession:
    def __init__(self, sock, box, *, is_host: bool) -> None:
        self._sock = sock
        self._box = box
        self._is_host = is_host
        self._send_seq: int = 0
        self._recv_seq: int = -1
        self._phase: Phase = Phase.CONFIG
        self._closed: bool = False
```

**`send(self, msg_type: str, fields: dict | None = None) -> None`**:
— `fields` dict (not `**kwargs` splat) to prevent accidental key injection
1. Assert `msg_type in _PHASE_TYPES[self._phase]`
2. Build `{"seq": self._send_seq, "type": msg_type, **(fields or {})}`
3. `json.dumps(msg, ensure_ascii=True, separators=(",", ":")).encode("utf-8")`
4. `self._box.encrypt(plaintext)` (XSalsa20-Poly1305, 24-byte random nonce per message — 2^192 nonce space, non-issue at game volumes)
5. `_send_frame(self._sock, ciphertext)`; increment `_send_seq`

**`recv(self, timeout_s: float | None = None) -> dict | None`**:
1. Compute `deadline_mono = time.monotonic() + (timeout_s or 1e9)`
2. `_recv_frame(sock, deadline_mono)` → ciphertext (returns `None` on `TimeoutError`)
3. `self._box.decrypt(ciphertext)` — `CryptoError` → `ProtocolError("auth failed")`
4. Check plaintext len ≤ MAX_MSG_BYTES (defence in depth post-decrypt)
5. `json.loads(plaintext.decode("utf-8"))` — wrap `(JSONDecodeError, UnicodeDecodeError)` → `ProtocolError`
6. `_validate_message(parsed, self._phase)`
7. **Strict replay**: `seq = parsed["seq"]`; `if seq != self._recv_seq + 1: raise ProtocolError("seq")`; else `self._recv_seq = seq`
8. Return validated dict

**`advance_phase(self, phase: Phase) -> None`**: `self._phase = phase`

**`close(self) -> None`**:
```python
if not self._closed:
    self._closed = True
    self._phase = Phase.CLOSED
    try:
        self._sock.shutdown(socket.SHUT_RDWR)   # wakes any blocked recv thread
    except OSError:
        pass
    # caller must join() the recv thread BEFORE calling sock.close()
    # to avoid fd-reuse UAF; sock.close() is called by _teardown_net_session in ui.py
```

### Session Establishment

**`host_session(port: int) -> tuple[NetSession, str]`**:
1. TCP socket, `SO_REUSEADDR`, `bind(("", port))`, `listen(1)` — `""` = `0.0.0.0`; Tailscale handles auth at network layer; `--bind-addr` flag deferred to future
2. select-based accept with `HANDSHAKE_TIMEOUT_S` deadline
3. **Close server socket immediately** after `accept()` — single-connection enforcement
4. `local_sk = nacl.public.PrivateKey.generate()` (ephemeral per session)
5. Both peers send 32-byte pubkey then read 32-byte remote pubkey (send-before-read, TCP buffers 32 bytes trivially — no deadlock)
6. `box = nacl.public.Box(local_sk, remote_pk)`; `fp = _fingerprint(bytes(local_sk.public_key), bytes(remote_pk))`
7. Return `(NetSession(conn, box, is_host=True), fp)`

**`join_session(host: str, port: int) -> tuple[NetSession, str]`**: Mirror.

### HELLO Schema (replaces `encode_save()` on the wire)

`encode_save()` invokes regex + int parsing on the receiver — too much attack surface. Use minimal fixed JSON:

```python
HELLO_FIELDS = {"version", "role_p1", "role_p2", "rare_draws", "mover_advantage", "start_with", "p1_depth", "p2_depth"}
```

**`validate_hello(payload: dict) -> dict`** (exported, called in `ui.py`):
- Extract each field by name (no `**` splat); ignore extra keys silently
- `payload["version"] == PROTO_VERSION` → `ProtocolError` if not
- `payload["role_p1"] in state.ROLE_GOALS` → `ProtocolError` if not (allowlist = legal role set)
- Same for `role_p2`
- `start_with`: `isinstance(list)`, `len ≤ 64`, each element byte-exact `in {"X", "O"}`
- depths: `None or (type(v) is int and 1 <= v <= 20)` — reject bool as int subclass
- Return `{k: v for k in HELLO_FIELDS}` — only validated fields

### Security Invariants Summary for `net.py`

- Length prefix validated `MIN_MSG_BYTES ≤ msg_len ≤ MAX_MSG_BYTES` BEFORE any allocation
- Phase gates allowlist — MOVE impossible during CONFIG; PING invalid during CONFIG
- `seq == recv_seq + 1` strict monotone; initial `recv_seq = -1` so first expected seq is 0 ✓
- Stone byte-exact `b"X"` or `b"O"` only
- `fields: dict | None` parameter (no `**kwargs` from wire)
- HELLO validated field-by-field, no eval/exec/pickle/subprocess/shell anywhere
- Server socket closed immediately post-accept
- `shutdown(SHUT_RDWR)` wakes blocked recv thread before teardown

## Modified: `setup_menu.py`

**`GameSetup` new fields** (after `import_text`):
```python
net_mode: Literal["off", "host", "join"] = "off"
net_port: int = 6543
net_host_addr: str = ""
net_session: Any = None           # NetSession | None; Any avoids circular import
net_remote_seat: int | None = None
```
Add `from typing import Any`. Do NOT import `net` at module scope.

**New menu rows** (in non-puzzle Match box, after draw mode rows):
- `("net_mode", f"Network   {_net_mode_label(setup.net_mode)}")` — always
- `("net_port", f"  Port      {setup.net_port}")` — only when `net_mode == "host"`
- `("net_addr", f"  Host:Port {setup.net_host_addr or '—'}")` — only when `net_mode == "join"`

`_net_mode_label(mode)` — styled `"off / host / join"` following existing `_check`/`_radio` pattern.

**`_focusable_ids_for` additions**: Insert `"net_mode"`, then conditionally `"net_port"` or `"net_addr"`, between `"mover"` and `"import"` in non-puzzle branch.

**Key dispatch**:
- `"net_mode"` + left/right/space → cycle `("off", "host", "join")`
- `"net_port"` → digit append / backspace; clamp `[1, 65535]`
- `"net_addr"` → single-key accumulation on `net_host_addr` (reuse insert-import mechanics)

**`can_start` guard**: When `net_mode == "join"`, require `bool(setup.net_host_addr.strip())`.

## Modified: `ui.py`

**Import guard** (`TYPE_CHECKING` only):
```python
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from net import NetSession
```

**Connection + fingerprint phase** in `play()`:
```python
if setup.net_mode != "off" and setup.net_session is None:
    _show_net_connecting_overlay(setup)
    try:
        from net import host_session, join_session
        ...connect...
    except Exception as exc:
        _show_net_error(str(exc)); continue
    # Fingerprint screen BEFORE any Box messages — gate: user must confirm before HELLO
    confirmed = _show_fingerprint_screen(fp, is_host=(setup.net_mode == "host"))
    if not confirmed:
        session.close(); session._sock.close(); continue
    setup = dc_replace(setup, net_session=session)
```

**HELLO/WELCOME exchange** (after fingerprint, before game loop; phase = CONFIG):
- Host: build and send HELLO with validated literal fields (not encode_save); recv WELCOME; `advance_phase(Phase.PLAYING)`; `net_remote_seat = P2`
- Client: recv HELLO; `validate_hello(hello)` → apply cfg fields by name (no splat, no parse_save); send WELCOME; `advance_phase(Phase.PLAYING)`; `net_remote_seat = P1`

**Turn routing** in game loop:
```python
elif winner is None and setup.net_session and turn == setup.net_remote_seat:
    result = run_remote_turn(board, turn, setup, ...)
    if result is None:
        _teardown_net_session(setup, recv_thread); return
    turn, winner, _ = result
```

---

### Heartbeat & Attention UX

#### Waiting side: `run_remote_turn()`

New function mirroring `run_bot_turn`. The recv thread loops consuming messages and distinguishes PING from MOVE:

```python
def run_remote_turn(board, turn, setup, ...) -> tuple[int, int | None, int] | None:
    move_result: list[dict] = []
    last_msg_mono: list[float] = [time.monotonic()]  # mutable cell for thread update
    attention_fired = False

    def _recv_loop():
        while True:
            msg = setup.net_session.recv(timeout_s=None)  # blocks until MOVE or PING
            if msg is None:
                break   # connection closed
            last_msg_mono[0] = time.monotonic()
            if msg["type"] == "MOVE":
                move_result.append(msg)
                break
            # PING: update timestamp, keep looping

    recv_thread = threading.Thread(target=_recv_loop, daemon=True)
    recv_thread.start()

    dots_cycle = itertools.cycle([".", "..", "..."])
    next_dot = time.monotonic()

    while recv_thread.is_alive():
        key = poll_key(0.05)
        if key == "quit":
            return None

        # dot animation tick (~0.4s per frame, like bot)
        now = time.monotonic()
        if now >= next_dot:
            bot_dots = next(dots_cycle)
            next_dot = now + 0.4
            redraw(..., active_bot=turn, bot_dots=bot_dots)

        # attention burst: 4s since last PING or MOVE
        if not attention_fired and now - last_msg_mono[0] > ATTENTION_TIMEOUT_S:
            attention_fired = True
            _attention_burst(turn, ...)   # border flash + BEL

    # collect result
    if not move_result:
        return None   # error / disconnect

    msg = move_result[0]
    assert msg["type"] == "MOVE"   # phase gate + _validate_message already checked

    # turn ownership check
    if turn != setup.net_remote_seat:
        raise ProtocolError("move on wrong turn")

    # board hash desync check
    if msg["board_hash"] != _board_hash(board):
        raise ProtocolError("desync")

    stone = msg["stone"]
    choice = ["X", "O"].index(stone)   # explicit adapter

    # asterisk animation (reuse bot move animation path — pass choice to redraw)
    _animate_remote_move(board, turn, choice, ...)

    next_turn, new_winner = state.apply_move(board, turn, choice, ...)
    return (next_turn, new_winner, choice)
```

**`_attention_burst(remote_seat, ...)`** — called once per turn after 4s of silence:
```python
def _attention_burst(seat, redraw_fn, ...):
    sys.stdout.write("\a")   # BEL — marks terminal window as urgent in most TUIs
    sys.stdout.flush()
    # flash: border off → 150ms → on → 150ms → off → 150ms → on (600ms total)
    for flash_on in (False, True, False, True):
        redraw_fn(..., net_border_flash=not flash_on)   # inverted: flash_on=False → border hidden
        time.sleep(0.15)
```

The `redraw` / `render` function gets a new `net_border_flash: bool = False` parameter. When `True`, suppress drawing the remote seat's player header border (or render it in the background color). Locate the exact border draw site in `ui.py`'s `render()` function during implementation.

The 600ms blocking sleep in `_attention_burst` is acceptable — it's a one-shot notification animation while the player is idle waiting. Key input during those 600ms is dropped harmlessly (they can't move anyway).

#### Active side: heartbeat sender

When it's the **local human's turn**, start a background thread that sends PING every `HEARTBEAT_INTERVAL_S` (2s) until the move is made:

```python
# Before blocking on read_key() for human turn:
if setup.net_session and turn != setup.net_remote_seat:
    stop_ping = threading.Event()
    def _ping_loop():
        while not stop_ping.wait(HEARTBEAT_INTERVAL_S):
            try:
                setup.net_session.send("PING", fields={})
            except Exception:
                break
    ping_thread = threading.Thread(target=_ping_loop, daemon=True)
    ping_thread.start()

key = read_key()   # blocks until human input

if setup.net_session and turn != setup.net_remote_seat:
    stop_ping.set()
    ping_thread.join(timeout=1.0)
```

The PING send in `_ping_loop` fails silently (connection lost is detected by the recv side on the next recv).

After `apply_move`:
```python
stone = state.SYMBOLS[choice]   # capture BEFORE apply_move mutates board
bh = _board_hash(board)         # board state BEFORE the move
next_turn, new_winner = state.apply_move(board, turn, choice, ...)

if setup.net_session:
    try:
        setup.net_session.send("MOVE", fields={"stone": stone, "board_hash": bh})
    except Exception:
        _show_net_error("Connection lost"); break
```

---

### Shared helpers in `ui.py`

**`_board_hash(board: list[str]) -> str`**:
```python
return hashlib.sha256("".join(board).encode()).hexdigest()[:8]
```

**`_teardown_net_session(setup, recv_thread=None)`**:
```python
if setup.net_session and not setup.net_session._closed:
    try: setup.net_session.send("BYE", fields={})
    except: pass
    setup.net_session.close()          # shutdown(SHUT_RDWR), sets _closed
    if recv_thread and recv_thread.is_alive():
        recv_thread.join(timeout=2.0)
    setup.net_session._sock.close()    # close fd only after thread is confirmed gone
```

**New private render helpers** (write to stdout using existing ANSI constants):
- `_show_net_connecting_overlay(setup)` — "Connecting…" / "Waiting for opponent…"
- `_show_net_error(msg)` — error box, waits for keypress
- `_show_fingerprint_screen(fp, *, is_host) -> bool` — 16-char hex fingerprint, verbal confirm prompt, Enter = True, q = False

**Puzzle mode guard**: `assert not (setup.puzzle_mode and setup.net_mode != "off")` at top of connection block.

## Modified: `cli.py`

**New mutually exclusive flags** (after `--resume`):
```python
net_group = parser.add_mutually_exclusive_group()
net_group.add_argument("--host", metavar="PORT", nargs="?", const=6543, type=int, default=None,
    help="listen on PORT (default 6543); display fingerprint; wait for opponent")
net_group.add_argument("--connect", metavar="HOST[:PORT]", default=None,
    help="connect to HOST:PORT (default port 6543) as joining player")
```
Check `args.host is not None` (not truthiness — port 0 is valid). Port range validation before `play()`.

**`--instant` guard**: Mutually exclusive with `--host`/`--connect`.

**Seed into `initial`**:
```python
if args.host is not None:
    if not (1 <= args.host <= 65535): ...sys.exit(1)
    initial = dc_replace(initial, net_mode="host", net_port=args.host)
if args.connect is not None:
    initial = dc_replace(initial, net_mode="join", net_host_addr=args.connect)
```

## New File: `tests/test_net.py`

Uses `unittest` + `socket.socketpair()`. No real network, no game state.

| Test | What it verifies |
|---|---|
| `test_max_msg_bytes_enforced` | Oversized length prefix → `ProtocolError` before any recv of payload |
| `test_min_msg_bytes_enforced` | Undersized length prefix (< 40) → `ProtocolError` before decrypt |
| `test_seq_strict_monotone` | Replayed ciphertext → `ProtocolError("seq")` on second recv |
| `test_seq_gap_rejected` | seq=0 then seq=2 → `ProtocolError` on second |
| `test_unknown_type_rejected` | Encrypted `"type": "INJECT"` → `ProtocolError` post-decrypt |
| `test_wrong_phase_type_rejected` | MOVE during CONFIG phase → `ProtocolError` |
| `test_ping_accepted_in_playing_phase` | PING during PLAYING phase passes validation |
| `test_stone_validation` | `"X"`, `"O"` pass; `"x"`, fullwidth-X, `""`, `"XO"` raise |
| `test_fingerprint_symmetric` | `fp(a,b) == fp(b,a)`, 16 hex chars, regex `[0-9a-f]{16}` |
| `test_roundtrip` | send/recv over socketpair preserves type, stone, seq |
| `test_hello_schema_validation` | validate_hello rejects unknown roles, out-of-range depths, bad start_with |
| `test_bool_not_accepted_as_int_seq` | `{"seq": True, ...}` → `ProtocolError` |

## Implementation Order

1. `pyproject.toml` + `flake.nix` — dev env; verify `import nacl` works
2. `net.py` — `ProtocolError`, `Phase`, `NetSession`, session factories, `validate_hello`, heartbeat constants
3. `tests/test_net.py` — all tests green before touching game code
4. `setup_menu.py` — additive fields + menu rows; no existing tests break
5. `ui.py` — `run_remote_turn` (with dot animation, attention burst, board hash), heartbeat sender on human turn, `_teardown_net_session`, fingerprint/overlay helpers, HELLO exchange
6. `cli.py` — flag parsing and seeding

## Verification

```bash
# Dev env:
poetry install && python -c "import nacl; print('ok')"

# Unit tests:
python -m pytest tests/test_net.py -v
python -m pytest tests/ -v   # no regressions

# Integration smoke (two terminals):
# T1: python main.py --host 6543
# T2: python main.py --connect localhost:6543
# Confirm fingerprints match, play a full game, verify both sides see moves and dot animation.
# Tab away for 4s while it's your opponent's turn — verify BEL + border flash.

# Adversarial:
# Oversized frame → clean disconnect, not crash
# Replayed MOVE frame → ProtocolError, clean disconnect
# Invalid role in HELLO → ProtocolError in validate_hello
```

## Knowingly Accepted Risks

- **RST injection**: Unavoidable on raw TCP; `shutdown()` before `close()` flushes BYE.
- **Bind to all interfaces**: `0.0.0.0` for simplicity; Tailscale handles auth at network layer.
- **No reconnect**: Disconnection returns both players to setup menu.
- **600ms sleep in `_attention_burst`**: Intentional blocking — player is idle waiting, input during animation is dropped harmlessly.
