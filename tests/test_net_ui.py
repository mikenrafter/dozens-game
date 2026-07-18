"""Tests for net-integration helper functions in ui.py."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from ui import _board_hash, _teardown_net_session
from setup_menu import default_setup


class BoardHashTests(unittest.TestCase):
    def test_board_hash_deterministic(self):
        h1 = _board_hash(["X", "O", "X"])
        h2 = _board_hash(["X", "O", "X"])
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 8)
        self.assertTrue(all(c in "0123456789abcdef" for c in h1))

    def test_board_hash_empty(self):
        h = _board_hash([])
        self.assertEqual(len(h), 8)
        self.assertTrue(all(c in "0123456789abcdef" for c in h))

    def test_board_hash_changes_with_board(self):
        h1 = _board_hash(["X", "O"])
        h2 = _board_hash(["O", "X"])
        self.assertNotEqual(h1, h2)

        h3 = _board_hash(["X"])
        h4 = _board_hash(["O"])
        self.assertNotEqual(h3, h4)


class TeardownNetSessionTests(unittest.TestCase):
    def test_teardown_handles_none_session(self):
        setup = default_setup()
        # net_session is None by default — must not raise
        _teardown_net_session(setup)

    def test_teardown_handles_closed_session(self):
        setup = default_setup()
        mock_session = MagicMock()
        mock_session._closed = True
        from dataclasses import replace
        setup = replace(setup, net_session=mock_session)
        # Must not raise, and must not call send/close again
        _teardown_net_session(setup)
        mock_session.send.assert_not_called()
        mock_session.close.assert_not_called()


if __name__ == "__main__":
    unittest.main()
