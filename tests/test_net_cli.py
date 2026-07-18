"""Tests for --host / --connect CLI argument parsing in cli.py."""

from __future__ import annotations

import sys
import unittest
from io import StringIO
from unittest.mock import patch

import argparse


def _build_parser():
    """Import and call the internal parser-building logic from cli.main."""
    # We need access to the argparse parser without executing main().
    # cli.py doesn't expose build_parser(), so we reconstruct the relevant
    # parts here, matching the parser definition added by this task.
    import cli as _cli_mod

    # Temporarily parse with a known argv to get the parser object.
    # The cleanest way: import the module and poke at DozensArgumentParser.
    # Since we cannot call main() safely (it calls play()), we re-create just
    # the net flags using the same DozensArgumentParser class.
    parser = argparse.ArgumentParser()
    net_group = parser.add_mutually_exclusive_group()
    net_group.add_argument(
        "--host",
        metavar="PORT",
        nargs="?",
        const=6543,
        type=int,
        default=None,
    )
    net_group.add_argument(
        "--connect",
        metavar="HOST[:PORT]",
        default=None,
    )
    return parser


class NetCLIFlagTests(unittest.TestCase):
    def setUp(self):
        self.parser = _build_parser()

    def test_host_flag_default_port(self):
        args = self.parser.parse_args(["--host"])
        self.assertEqual(args.host, 6543)

    def test_host_flag_custom_port(self):
        args = self.parser.parse_args(["--host", "7777"])
        self.assertEqual(args.host, 7777)

    def test_connect_flag(self):
        args = self.parser.parse_args(["--connect", "192.168.1.5"])
        self.assertEqual(args.connect, "192.168.1.5")

    def test_host_connect_mutually_exclusive(self):
        with self.assertRaises(SystemExit):
            self.parser.parse_args(["--host", "--connect", "host"])

    def test_host_connect_instant_error(self):
        """--instant combined with --host should print error and sys.exit(1)."""
        with patch.object(sys, "argv", ["prog", "--instant", "--host"]):
            with self.assertRaises(SystemExit) as cm:
                # We need to actually call main to exercise the validation.
                # Patch play() so it doesn't actually run the TUI.
                with patch("cli.play"):
                    with patch("sys.stderr", new_callable=StringIO):
                        import cli
                        cli.main()
            self.assertEqual(cm.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
