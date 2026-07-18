"""Tests for the secure netcode layer (net.py).

All tests use socket.socketpair() — no real network, no game state.
RED phase: these must FAIL before net.py exists.
"""

from __future__ import annotations

import json
import re
import socket
import struct
import unittest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _raw_send_frame(sock: socket.socket, payload: bytes) -> None:
    """Send a raw framed message (length prefix + payload) without any
    validation — used to inject malformed frames in tests."""
    header = struct.pack(">I", len(payload))
    sock.sendall(header + payload)


def _raw_send_length_only(sock: socket.socket, length: int) -> None:
    """Send a 4-byte big-endian length prefix with NO payload — used to
    test that oversized/undersized rejection happens before allocation."""
    sock.sendall(struct.pack(">I", length))


class MaxMsgBytesEnforcedTests(unittest.TestCase):
    """test 1: oversized length prefix is rejected before any payload read."""

    def test_max_msg_bytes_enforced(self) -> None:
        from net import MAX_MSG_BYTES, NetSession, ProtocolError
        from nacl.public import Box, PrivateKey

        sk_a = PrivateKey.generate()
        sk_b = PrivateKey.generate()
        box_a = Box(sk_a, sk_b.public_key)
        box_b = Box(sk_b, sk_a.public_key)

        a, b = socket.socketpair()
        try:
            sess_b = NetSession(b, box_b, is_host=False)

            # Send a length prefix that is one byte beyond the limit, no payload.
            _raw_send_length_only(a, MAX_MSG_BYTES + 1)

            with self.assertRaises(ProtocolError):
                sess_b.recv(timeout_s=1.0)
        finally:
            a.close()
            b.close()


class MinMsgBytesEnforcedTests(unittest.TestCase):
    """test 2: undersized length prefix rejected before decrypt."""

    def test_min_msg_bytes_enforced(self) -> None:
        from net import MIN_MSG_BYTES, NetSession, ProtocolError
        from nacl.public import Box, PrivateKey

        sk_a = PrivateKey.generate()
        sk_b = PrivateKey.generate()
        box_b = Box(sk_b, sk_a.public_key)

        a, b = socket.socketpair()
        try:
            sess_b = NetSession(b, box_b, is_host=False)

            # 10 < MIN_MSG_BYTES (40)
            _raw_send_length_only(a, 10)

            with self.assertRaises(ProtocolError):
                sess_b.recv(timeout_s=1.0)
        finally:
            a.close()
            b.close()


class SeqStrictMonotoneTests(unittest.TestCase):
    """test 3: replaying the same ciphertext raises ProtocolError on 2nd recv."""

    def test_seq_strict_monotone(self) -> None:
        from net import NetSession, Phase, ProtocolError
        from nacl.public import Box, PrivateKey

        sk_a = PrivateKey.generate()
        sk_b = PrivateKey.generate()
        box_a = Box(sk_a, sk_b.public_key)
        box_b = Box(sk_b, sk_a.public_key)

        a, b = socket.socketpair()
        try:
            sess_a = NetSession(a, box_a, is_host=True)
            sess_b = NetSession(b, box_b, is_host=False)

            # Advance both to PLAYING so MOVE is allowed.
            sess_a.advance_phase(Phase.PLAYING)
            sess_b.advance_phase(Phase.PLAYING)

            # Build the ciphertext manually so we can replay it.
            msg = {"seq": 0, "type": "MOVE", "stone": "X", "board_hash": "abcd1234"}
            plaintext = json.dumps(msg, ensure_ascii=True, separators=(",", ":")).encode()
            ciphertext = box_a.encrypt(plaintext)

            import struct as _struct
            frame = _struct.pack(">I", len(ciphertext)) + ciphertext

            # First send/recv — must succeed.
            a.sendall(frame)
            result = sess_b.recv(timeout_s=1.0)
            self.assertEqual(result["type"], "MOVE")

            # Replay the SAME frame — same seq=0, must raise.
            a.sendall(frame)
            with self.assertRaises(ProtocolError):
                sess_b.recv(timeout_s=1.0)
        finally:
            a.close()
            b.close()


class SeqGapRejectedTests(unittest.TestCase):
    """test 4: seq gap (0 then 2, skipping 1) is rejected."""

    def test_seq_gap_rejected(self) -> None:
        from net import NetSession, Phase, ProtocolError
        from nacl.public import Box, PrivateKey

        sk_a = PrivateKey.generate()
        sk_b = PrivateKey.generate()
        box_a = Box(sk_a, sk_b.public_key)
        box_b = Box(sk_b, sk_a.public_key)

        a, b = socket.socketpair()
        try:
            sess_b = NetSession(b, box_b, is_host=False)
            sess_b.advance_phase(Phase.PLAYING)

            import struct as _struct

            def send_msg(seq: int, stone: str = "X") -> None:
                msg = {"seq": seq, "type": "MOVE", "stone": stone, "board_hash": "abcd1234"}
                pt = json.dumps(msg, ensure_ascii=True, separators=(",", ":")).encode()
                ct = box_a.encrypt(pt)
                a.sendall(_struct.pack(">I", len(ct)) + ct)

            send_msg(0)
            sess_b.recv(timeout_s=1.0)

            # Skip seq=1, send seq=2.
            send_msg(2)
            with self.assertRaises(ProtocolError):
                sess_b.recv(timeout_s=1.0)
        finally:
            a.close()
            b.close()


class UnknownTypeRejectedTests(unittest.TestCase):
    """test 5: unknown type "INJECT" is rejected post-decrypt."""

    def test_unknown_type_rejected(self) -> None:
        from net import NetSession, Phase, ProtocolError
        from nacl.public import Box, PrivateKey

        sk_a = PrivateKey.generate()
        sk_b = PrivateKey.generate()
        box_a = Box(sk_a, sk_b.public_key)
        box_b = Box(sk_b, sk_a.public_key)

        a, b = socket.socketpair()
        try:
            sess_b = NetSession(b, box_b, is_host=False)
            sess_b.advance_phase(Phase.PLAYING)

            import struct as _struct
            msg = {"seq": 0, "type": "INJECT"}
            pt = json.dumps(msg, ensure_ascii=True, separators=(",", ":")).encode()
            ct = box_a.encrypt(pt)
            a.sendall(_struct.pack(">I", len(ct)) + ct)

            with self.assertRaises(ProtocolError):
                sess_b.recv(timeout_s=1.0)
        finally:
            a.close()
            b.close()


class WrongPhaseTypeRejectedTests(unittest.TestCase):
    """test 6: MOVE rejected in CONFIG phase."""

    def test_wrong_phase_type_rejected(self) -> None:
        from net import NetSession, Phase, ProtocolError
        from nacl.public import Box, PrivateKey

        sk_a = PrivateKey.generate()
        sk_b = PrivateKey.generate()
        box_a = Box(sk_a, sk_b.public_key)
        box_b = Box(sk_b, sk_a.public_key)

        a, b = socket.socketpair()
        try:
            # sess_b stays in CONFIG phase (the default).
            sess_b = NetSession(b, box_b, is_host=False)

            import struct as _struct
            msg = {"seq": 0, "type": "MOVE", "stone": "X", "board_hash": "abcd1234"}
            pt = json.dumps(msg, ensure_ascii=True, separators=(",", ":")).encode()
            ct = box_a.encrypt(pt)
            a.sendall(_struct.pack(">I", len(ct)) + ct)

            with self.assertRaises(ProtocolError):
                sess_b.recv(timeout_s=1.0)
        finally:
            a.close()
            b.close()


class PingAcceptedInPlayingPhaseTests(unittest.TestCase):
    """test 7: PING succeeds in PLAYING phase."""

    def test_ping_accepted_in_playing_phase(self) -> None:
        from net import NetSession, Phase
        from nacl.public import Box, PrivateKey

        sk_a = PrivateKey.generate()
        sk_b = PrivateKey.generate()
        box_a = Box(sk_a, sk_b.public_key)
        box_b = Box(sk_b, sk_a.public_key)

        a, b = socket.socketpair()
        try:
            sess_b = NetSession(b, box_b, is_host=False)
            sess_b.advance_phase(Phase.PLAYING)

            import struct as _struct
            msg = {"seq": 0, "type": "PING"}
            pt = json.dumps(msg, ensure_ascii=True, separators=(",", ":")).encode()
            ct = box_a.encrypt(pt)
            a.sendall(_struct.pack(">I", len(ct)) + ct)

            result = sess_b.recv(timeout_s=1.0)
            self.assertIsNotNone(result)
            self.assertEqual(result["type"], "PING")
        finally:
            a.close()
            b.close()


class StoneValidationTests(unittest.TestCase):
    """test 8: stone field byte-level validation."""

    def test_stone_validation(self) -> None:
        from net import Phase, ProtocolError, _validate_message

        # Valid stones.
        _validate_message(
            {"seq": 0, "type": "MOVE", "stone": "X", "board_hash": "abcd1234"},
            Phase.PLAYING,
        )
        _validate_message(
            {"seq": 0, "type": "MOVE", "stone": "O", "board_hash": "abcd1234"},
            Phase.PLAYING,
        )

        # Invalid stones.
        bad_stones = [
            "x",           # lowercase
            "Ｘ",      # fullwidth X (U+FF38)
            "",            # empty
            "XO",          # multi-char
        ]
        for stone in bad_stones:
            with self.subTest(stone=repr(stone)):
                with self.assertRaises(ProtocolError):
                    _validate_message(
                        {"seq": 0, "type": "MOVE", "stone": stone, "board_hash": "abcd1234"},
                        Phase.PLAYING,
                    )


class FingerprintSymmetricTests(unittest.TestCase):
    """test 9: _fingerprint is symmetric and returns 16 hex chars."""

    def test_fingerprint_symmetric(self) -> None:
        from net import _fingerprint
        from nacl.public import PrivateKey

        pk_a = bytes(PrivateKey.generate().public_key)
        pk_b = bytes(PrivateKey.generate().public_key)

        fp_ab = _fingerprint(pk_a, pk_b)
        fp_ba = _fingerprint(pk_b, pk_a)

        self.assertEqual(fp_ab, fp_ba)
        self.assertRegex(fp_ab, r"^[0-9a-f]{16}$")


class RoundtripTests(unittest.TestCase):
    """test 10: full send/recv over socketpair."""

    def test_roundtrip(self) -> None:
        from net import NetSession, Phase
        from nacl.public import Box, PrivateKey

        sk_a = PrivateKey.generate()
        sk_b = PrivateKey.generate()
        box_a = Box(sk_a, sk_b.public_key)
        box_b = Box(sk_b, sk_a.public_key)

        a, b = socket.socketpair()
        try:
            sess_a = NetSession(a, box_a, is_host=True)
            sess_b = NetSession(b, box_b, is_host=False)

            sess_a.advance_phase(Phase.PLAYING)
            sess_b.advance_phase(Phase.PLAYING)

            sess_a.send("MOVE", fields={"stone": "X", "board_hash": "abcd1234"})
            msg = sess_b.recv(timeout_s=1.0)

            self.assertIsNotNone(msg)
            self.assertEqual(msg["type"], "MOVE")
            self.assertEqual(msg["stone"], "X")
            self.assertEqual(msg["seq"], 0)
        finally:
            a.close()
            b.close()


class HelloSchemaValidationTests(unittest.TestCase):
    """test 11: validate_hello rejects bad payloads and passes good ones."""

    def _valid_hello(self) -> dict:
        return {
            "version": 1,
            "role_p1": "3(4O)-4(3O)",
            "role_p2": "3(4X)-4(3X)",
            "rare_draws": False,
            "mover_advantage": False,
            "start_with": ["X", "O"],
            "p1_depth": 5,
            "p2_depth": 5,
        }

    def test_hello_schema_validation(self) -> None:
        from net import ProtocolError, validate_hello

        # Must pass for a valid hello.
        result = validate_hello(self._valid_hello())
        self.assertIsNotNone(result)

        # Unknown role.
        bad = self._valid_hello()
        bad["role_p1"] = "NONEXISTENT_ROLE"
        with self.assertRaises(ProtocolError):
            validate_hello(bad)

        # Depth out of range: 0.
        bad = self._valid_hello()
        bad["p1_depth"] = 0
        with self.assertRaises(ProtocolError):
            validate_hello(bad)

        # Depth out of range: 21.
        bad = self._valid_hello()
        bad["p1_depth"] = 21
        with self.assertRaises(ProtocolError):
            validate_hello(bad)

        # Depth is bool (True acts as int 1 but must be rejected).
        bad = self._valid_hello()
        bad["p1_depth"] = True
        with self.assertRaises(ProtocolError):
            validate_hello(bad)

        # start_with containing "Z" (invalid stone).
        bad = self._valid_hello()
        bad["start_with"] = ["X", "Z"]
        with self.assertRaises(ProtocolError):
            validate_hello(bad)

        # start_with longer than 64 items.
        bad = self._valid_hello()
        bad["start_with"] = ["X"] * 65
        with self.assertRaises(ProtocolError):
            validate_hello(bad)

        # Mismatched proto version.
        bad = self._valid_hello()
        bad["version"] = 999
        with self.assertRaises(ProtocolError):
            validate_hello(bad)


class BoolNotAcceptedAsIntSeqTests(unittest.TestCase):
    """test 12: seq=True (bool subclass of int) must be rejected."""

    def test_bool_not_accepted_as_int_seq(self) -> None:
        from net import Phase, ProtocolError, _validate_message

        with self.assertRaises(ProtocolError):
            _validate_message({"seq": True, "type": "PING"}, Phase.PLAYING)


class BoardHashRequiredInMoveTests(unittest.TestCase):
    """test 13: board_hash is required in MOVE and must be 8 hex chars."""

    def test_board_hash_required_in_move(self) -> None:
        from net import Phase, ProtocolError, _validate_message

        # Missing board_hash entirely.
        with self.assertRaises(ProtocolError):
            _validate_message(
                {"seq": 0, "type": "MOVE", "stone": "X"},
                Phase.PLAYING,
            )

        # 9 chars (too long).
        with self.assertRaises(ProtocolError):
            _validate_message(
                {"seq": 0, "type": "MOVE", "stone": "X", "board_hash": "abcd12345"},
                Phase.PLAYING,
            )

        # Non-hex chars.
        with self.assertRaises(ProtocolError):
            _validate_message(
                {"seq": 0, "type": "MOVE", "stone": "X", "board_hash": "abcdXXXX"},
                Phase.PLAYING,
            )


if __name__ == "__main__":
    unittest.main()
