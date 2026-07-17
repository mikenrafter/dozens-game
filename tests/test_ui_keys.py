"""Key decode helpers used by the TUI."""

from __future__ import annotations

import unittest

from ui import _decode_key, _is_text_key


class DecodeKeyTests(unittest.TestCase):
    def test_basic_controls(self) -> None:
        self.assertEqual(_decode_key(" "), "space")
        self.assertEqual(_decode_key("\r"), "enter")
        self.assertEqual(_decode_key("\n"), "enter")
        self.assertEqual(_decode_key("q"), "quit")
        self.assertEqual(_decode_key("\x7f"), "backspace")

    def test_printables_pass_through(self) -> None:
        self.assertEqual(_decode_key("K"), "K")
        self.assertEqual(_decode_key("["), "[")

    def test_is_text_key(self) -> None:
        self.assertTrue(_is_text_key("K"))
        self.assertTrue(_is_text_key("space"))
        self.assertFalse(_is_text_key("left"))
        self.assertFalse(_is_text_key("up"))
        self.assertFalse(_is_text_key("backspace"))


if __name__ == "__main__":
    unittest.main()
