"""Network-mode fields and menu rows in GameSetup."""

from __future__ import annotations

import unittest
from dataclasses import replace

import setup_menu
from setup_menu import GameSetup, _focusable_ids_for, default_setup
from tests._helpers import StateCleanupMixin


class NetModeDefaultsTests(StateCleanupMixin, unittest.TestCase):
    def test_net_mode_defaults(self) -> None:
        setup = default_setup()
        self.assertEqual(setup.net_mode, "off")
        self.assertEqual(setup.net_port, 6543)
        self.assertEqual(setup.net_host_addr, "")
        self.assertIsNone(setup.net_session)
        self.assertIsNone(setup.net_remote_seat)

    def test_net_mode_field_replace(self) -> None:
        setup = default_setup()
        host_setup = replace(setup, net_mode="host")
        self.assertEqual(host_setup.net_mode, "host")
        join_setup = replace(setup, net_mode="join")
        self.assertEqual(join_setup.net_mode, "join")
        off_setup = replace(join_setup, net_mode="off")
        self.assertEqual(off_setup.net_mode, "off")

    def test_net_session_field_any_type(self) -> None:
        setup = default_setup()
        replaced = replace(setup, net_session="anything")
        self.assertEqual(replaced.net_session, "anything")
        replaced2 = replace(setup, net_session=42)
        self.assertEqual(replaced2.net_session, 42)
        replaced3 = replace(setup, net_session={"key": "value"})
        self.assertEqual(replaced3.net_session, {"key": "value"})


class CanStartJoinTests(StateCleanupMixin, unittest.TestCase):
    def _can_start(self, setup: GameSetup) -> bool:
        """Mirror the can_start logic from prompt_game_setup."""
        import state as st
        can = st.is_valid_pair(setup.role_p1, setup.role_p2)
        if setup.puzzle_mode:
            can = can and setup.puzzle_index is not None
        if setup.net_mode == "join":
            can = can and bool(setup.net_host_addr.strip())
        return can

    def test_can_start_join_requires_addr(self) -> None:
        setup = default_setup()
        join_no_addr = replace(setup, net_mode="join", net_host_addr="")
        self.assertFalse(self._can_start(join_no_addr))

        join_with_addr = replace(setup, net_mode="join", net_host_addr="localhost")
        self.assertTrue(self._can_start(join_with_addr))

    def test_can_start_off_does_not_require_addr(self) -> None:
        setup = default_setup()
        self.assertTrue(self._can_start(setup))

    def test_can_start_host_does_not_require_addr(self) -> None:
        setup = replace(default_setup(), net_mode="host")
        self.assertTrue(self._can_start(setup))


class FocusableNetIdsTests(StateCleanupMixin, unittest.TestCase):
    def test_net_mode_field_in_focusable_ids(self) -> None:
        setup = default_setup()
        ids = _focusable_ids_for(setup, puzzles=None)
        self.assertIn("net_mode", ids)

    def test_net_port_focusable_when_host(self) -> None:
        host_setup = replace(default_setup(), net_mode="host")
        ids_host = _focusable_ids_for(host_setup, puzzles=None)
        self.assertIn("net_port", ids_host)

        off_setup = replace(default_setup(), net_mode="off")
        ids_off = _focusable_ids_for(off_setup, puzzles=None)
        self.assertNotIn("net_port", ids_off)

    def test_net_addr_focusable_when_join(self) -> None:
        join_setup = replace(default_setup(), net_mode="join")
        ids_join = _focusable_ids_for(join_setup, puzzles=None)
        self.assertIn("net_addr", ids_join)

        host_setup = replace(default_setup(), net_mode="host")
        ids_host = _focusable_ids_for(host_setup, puzzles=None)
        self.assertNotIn("net_addr", ids_host)


if __name__ == "__main__":
    unittest.main()
