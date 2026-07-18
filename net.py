"""Secure netcode layer for Kissytape / Dozens.

libsodium Box over TCP with:
- Phase-gated message types
- Strict monotone seq enforcement
- Pre-allocation size checks
- Stone byte-validation
- Board hash desync detection
- Heartbeat constants
"""

from __future__ import annotations

import enum
import hashlib
import json
import select
import socket
import struct
import time

from nacl.public import Box, PrivateKey, PublicKey
from nacl.exceptions import CryptoError

# ---------------------------------------------------------------------------
# Protocol constants
# ---------------------------------------------------------------------------

MAX_MSG_BYTES = 1024
MIN_MSG_BYTES = 40          # nacl nonce(24) + Poly1305 tag(16)
HANDSHAKE_TIMEOUT_S = 30.0
DEFAULT_PORT = 6543
PROTO_VERSION = 1
HEARTBEAT_INTERVAL_S = 2.0   # active player sends PING every 2s while thinking
ATTENTION_TIMEOUT_S = 4.0    # waiting player flashes+beeps after 4s of silence

HELLO_FIELDS = frozenset({
    "version", "role_p1", "role_p2", "rare_draws",
    "mover_advantage", "start_with", "p1_depth", "p2_depth",
})


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class ProtocolError(Exception):
    """Raised for any protocol violation (framing, auth, seq, type, schema)."""


# ---------------------------------------------------------------------------
# Phase gating
# ---------------------------------------------------------------------------

class Phase(enum.Enum):
    HANDSHAKE = "handshake"
    CONFIG = "config"
    PLAYING = "playing"
    CLOSED = "closed"


_PHASE_TYPES: dict[Phase, frozenset[str]] = {
    Phase.HANDSHAKE: frozenset(),
    Phase.CONFIG: frozenset({"HELLO", "WELCOME"}),
    Phase.PLAYING: frozenset({"MOVE", "PING", "BYE"}),
    Phase.CLOSED: frozenset(),
}


# ---------------------------------------------------------------------------
# Low-level I/O
# ---------------------------------------------------------------------------

def _recv_exact(sock: socket.socket, n: int, deadline_mono: float) -> bytes:
    """Receive exactly *n* bytes from *sock* before *deadline_mono*.

    Raises TimeoutError if the deadline passes.
    Raises ConnectionError on EOF.
    """
    buf = bytearray()
    while len(buf) < n:
        remaining_time = deadline_mono - time.monotonic()
        if remaining_time <= 0:
            raise TimeoutError("deadline exceeded while reading")
        r, _, _ = select.select([sock], [], [], remaining_time)
        if not r:
            raise TimeoutError("select timed out while reading")
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("connection closed mid-read")
        buf.extend(chunk)
    return bytes(buf)


def _recv_frame(sock: socket.socket, deadline_mono: float) -> bytes:
    """Read one length-prefixed frame from *sock*.

    Raises TimeoutError if the deadline passes before the full frame arrives.
    Raises ProtocolError if the declared length is outside [MIN_MSG_BYTES, MAX_MSG_BYTES].
    """
    now = time.monotonic()
    if now >= deadline_mono:
        raise TimeoutError("deadline already passed")

    remaining = deadline_mono - now
    r, _, _ = select.select([sock], [], [], remaining)
    if not r:
        raise TimeoutError("select timed out waiting for frame")

    header = _recv_exact(sock, 4, deadline_mono)
    msg_len = struct.unpack(">I", header)[0]

    # Size checks BEFORE any allocation / payload read.
    if msg_len < MIN_MSG_BYTES:
        raise ProtocolError(f"undersized: {msg_len}")
    if msg_len > MAX_MSG_BYTES:
        raise ProtocolError(f"oversized: {msg_len}")

    return _recv_exact(sock, msg_len, deadline_mono)


def _send_frame(sock: socket.socket, data: bytes) -> None:
    """Send *data* as a length-prefixed frame."""
    assert MIN_MSG_BYTES <= len(data) <= MAX_MSG_BYTES, (
        f"frame size {len(data)} out of range [{MIN_MSG_BYTES}, {MAX_MSG_BYTES}]"
    )
    prefix = struct.pack(">I", len(data))
    sock.sendall(prefix + data)


# ---------------------------------------------------------------------------
# Cryptographic helpers
# ---------------------------------------------------------------------------

def _fingerprint(pk_a: bytes, pk_b: bytes) -> str:
    """Symmetric 16-hex-char fingerprint of a public-key pair."""
    pair = sorted([pk_a, pk_b])
    return hashlib.sha256(pair[0] + pair[1]).digest()[:8].hex()


# ---------------------------------------------------------------------------
# Message validation
# ---------------------------------------------------------------------------

def _validate_message(
    msg: object,
    phase: Phase,
    expected_type: str | None = None,
) -> dict:
    """Validate a decoded message dict against protocol rules.

    Returns *msg* (cast to dict) on success; raises ProtocolError on failure.
    """
    if not isinstance(msg, dict):
        raise ProtocolError("not a dict")

    msg_type = msg.get("type")
    if not isinstance(msg_type, str) or msg_type not in _PHASE_TYPES[phase]:
        raise ProtocolError(f"bad type: {msg_type!r}")

    seq = msg.get("seq")
    # type(seq) is int rejects bool (bool is subclass of int, but type() is exact)
    if type(seq) is not int or not (0 <= seq < 2**32):
        raise ProtocolError(f"bad seq: {seq!r}")

    if expected_type is not None and msg_type != expected_type:
        raise ProtocolError(f"expected type {expected_type!r}, got {msg_type!r}")

    if msg_type == "MOVE":
        stone = msg.get("stone")
        if not isinstance(stone, str):
            raise ProtocolError(f"stone must be str, got {stone!r}")
        # Byte-level check: only literal b"X" or b"O" are accepted.
        if stone.encode("utf-8") not in (b"X", b"O"):
            raise ProtocolError(f"bad stone: {stone!r}")

        bh = msg.get("board_hash")
        if (
            not isinstance(bh, str)
            or len(bh) != 8
            or not all(c in "0123456789abcdef" for c in bh)
        ):
            raise ProtocolError("bad board_hash")

    return msg  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# HELLO handshake schema
# ---------------------------------------------------------------------------

def validate_hello(payload: dict) -> dict:
    """Validate a HELLO payload dict.

    Imports `state` lazily so this module can be loaded without the full game.
    Returns a clean dict containing only the known HELLO_FIELDS on success.
    Raises ProtocolError for any schema violation.
    """
    if not isinstance(payload, dict):
        raise ProtocolError("not a dict")

    if payload.get("version") != PROTO_VERSION:
        raise ProtocolError(
            f"version mismatch: got {payload.get('version')!r}, expected {PROTO_VERSION}"
        )

    import state as _state
    valid_roles: set[str] = set(_state.ROLE_GOALS.keys())

    for role_key in ("role_p1", "role_p2"):
        if payload.get(role_key) not in valid_roles:
            raise ProtocolError(f"unknown role for {role_key}: {payload.get(role_key)!r}")

    for bool_key in ("rare_draws", "mover_advantage"):
        v = payload.get(bool_key)
        if not isinstance(v, bool):
            raise ProtocolError(f"{bool_key} must be bool, got {v!r}")

    start_with = payload.get("start_with")
    if not isinstance(start_with, list) or len(start_with) > 64:
        raise ProtocolError(
            f"start_with must be a list of at most 64 items, got {start_with!r}"
        )
    for s in start_with:
        if not isinstance(s, str) or s.encode("utf-8") not in (b"X", b"O"):
            raise ProtocolError(f"invalid start_with entry: {s!r}")

    for depth_key in ("p1_depth", "p2_depth"):
        v = payload.get(depth_key)
        if v is not None:
            # Reject bool (True/False look like ints but must be refused).
            if type(v) is not int or not (1 <= v <= 20):
                raise ProtocolError(
                    f"{depth_key} must be int in [1, 20], got {v!r}"
                )

    return {k: payload[k] for k in HELLO_FIELDS if k in payload}


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------

class NetSession:
    """Encrypted, sequenced, phase-gated message session over a TCP socket."""

    def __init__(self, sock: socket.socket, box: Box, *, is_host: bool) -> None:
        self._sock = sock
        self._box = box
        self._is_host = is_host
        self._send_seq: int = 0
        self._recv_seq: int = -1
        self._phase: Phase = Phase.CONFIG
        self._closed: bool = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def send(self, msg_type: str, fields: dict | None = None) -> None:
        """Encrypt and send a message of *msg_type* with optional extra *fields*."""
        if msg_type not in _PHASE_TYPES[self._phase]:
            raise ProtocolError(
                f"type {msg_type!r} not allowed in phase {self._phase.value}"
            )
        msg: dict = {"seq": self._send_seq, "type": msg_type, **(fields or {})}
        plaintext = json.dumps(
            msg, ensure_ascii=True, separators=(",", ":")
        ).encode("utf-8")
        ciphertext = self._box.encrypt(plaintext)
        if len(ciphertext) > MAX_MSG_BYTES:
            raise ProtocolError("plaintext too large after encryption")
        _send_frame(self._sock, ciphertext)
        self._send_seq += 1

    def recv(self, timeout_s: float | None = None) -> dict | None:
        """Receive, decrypt, and validate one message.

        Returns the decoded dict, or None on timeout.
        Raises ProtocolError for any protocol violation.
        """
        deadline = time.monotonic() + (timeout_s if timeout_s is not None else 1e9)

        try:
            ciphertext = _recv_frame(self._sock, deadline)
        except TimeoutError:
            return None

        try:
            plaintext = self._box.decrypt(ciphertext)
        except CryptoError as exc:
            raise ProtocolError(f"auth failed: {exc}") from exc

        if len(plaintext) > MAX_MSG_BYTES:
            raise ProtocolError("plaintext too large after decryption")

        try:
            parsed = json.loads(plaintext.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ProtocolError(f"bad JSON: {exc}") from exc

        _validate_message(parsed, self._phase)

        seq = parsed["seq"]
        if seq != self._recv_seq + 1:
            raise ProtocolError(
                f"seq out of order: got {seq}, expected {self._recv_seq + 1}"
            )
        self._recv_seq = seq

        return parsed

    def advance_phase(self, phase: Phase) -> None:
        """Transition to *phase*."""
        self._phase = phase

    def close(self) -> None:
        """Initiate graceful shutdown of the session."""
        if not self._closed:
            self._closed = True
            self._phase = Phase.CLOSED
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            # Caller must join() any recv thread then call self._sock.close().


# ---------------------------------------------------------------------------
# Connection helpers
# ---------------------------------------------------------------------------

def host_session(port: int = DEFAULT_PORT) -> tuple[NetSession, str]:
    """Listen for one inbound connection, perform key exchange, return session.

    Closes the listening socket immediately after accepting the first connection
    (single-connection enforcement).
    Returns (NetSession, fingerprint_hex).
    """
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("", port))
    srv.listen(1)

    deadline = time.monotonic() + HANDSHAKE_TIMEOUT_S

    remaining = deadline - time.monotonic()
    r, _, _ = select.select([srv], [], [], remaining)
    if not r:
        srv.close()
        raise TimeoutError("no connection within timeout")

    conn, _ = srv.accept()
    srv.close()  # Single-connection enforcement.

    local_sk = PrivateKey.generate()
    conn.sendall(bytes(local_sk.public_key))          # send 32 bytes
    raw_pk = _recv_exact(conn, 32, deadline)           # recv 32 bytes
    remote_pk = PublicKey(raw_pk)
    box = Box(local_sk, remote_pk)
    fp = _fingerprint(bytes(local_sk.public_key), bytes(remote_pk))
    return (NetSession(conn, box, is_host=True), fp)


def join_session(host: str, port: int = DEFAULT_PORT) -> tuple[NetSession, str]:
    """Connect to a host session, perform key exchange, return session.

    Returns (NetSession, fingerprint_hex).
    """
    conn = socket.create_connection((host, port), timeout=HANDSHAKE_TIMEOUT_S)
    deadline = time.monotonic() + HANDSHAKE_TIMEOUT_S
    local_sk = PrivateKey.generate()
    conn.sendall(bytes(local_sk.public_key))           # send 32 bytes
    raw_pk = _recv_exact(conn, 32, deadline)            # recv 32 bytes
    remote_pk = PublicKey(raw_pk)
    box = Box(local_sk, remote_pk)
    fp = _fingerprint(bytes(local_sk.public_key), bytes(remote_pk))
    return (NetSession(conn, box, is_host=False), fp)
