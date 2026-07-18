"""Encode / decode / parse / brand — save strings and --resume."""

from __future__ import annotations

import unittest

import state
import theme
from save_state import (
    apply_parsed_to_setup,
    decode_compact_board,
    detect_brand,
    encode_board,
    encode_save,
    parse_save,
    parse_stone_string,
    stone_char,
)
from setup_menu import default_setup


class StoneMapTests(unittest.TestCase):
    def test_stone_char_aliases(self) -> None:
        for ch in "0oO2":
            self.assertEqual(stone_char(ch), "O")
        for ch in "1xX":
            self.assertEqual(stone_char(ch), "X")
        self.assertIsNone(stone_char("?"))
        self.assertIsNone(stone_char("K"))

    def test_parse_stone_string_mixed(self) -> None:
        self.assertEqual(parse_stone_string("x0O1"), "XOOX")
        self.assertIsNone(parse_stone_string("???") )


class CompactBoardTests(unittest.TestCase):
    def test_encode_decode_roundtrip_plain(self) -> None:
        board = "XXOXOXO"
        enc = encode_board(board, [])
        decoded = decode_compact_board(enc)
        self.assertIsNotNone(decoded)
        assert decoded is not None
        out, template = decoded
        self.assertEqual(out, board)
        self.assertEqual(template, [])

    def test_encode_decode_with_start_with_mask(self) -> None:
        # start-with XXO? resolves with q-mask; post stones follow.
        board = "XXOXOXO"
        start_with = ["X", "X", "O", "?"]
        enc = encode_board(board, start_with)
        decoded = decode_compact_board(enc)
        self.assertIsNotNone(decoded)
        assert decoded is not None
        out, template = decoded
        self.assertEqual(out, board)
        self.assertEqual(len(template), 4)
        self.assertEqual(template[3], "?")

    def test_documented_partial_example(self) -> None:
        # Conversation example: 0:3:1+1:10 ↔ board + X?
        decoded = decode_compact_board("0:3:1+1:10")
        self.assertIsNotNone(decoded)

    def test_leading_o_compact_roundtrip(self) -> None:
        for board in ("OOOOOXOXO", "XOXOXO"):
            enc = encode_board(board, [])
            # Post leading-O count is the field before the final ':dec'.
            post = enc.split("+", 1)[1]
            p_lead = int(post.split(":", 1)[0])
            expected_lead = len(board) - len(board.lstrip("O"))
            self.assertEqual(p_lead, expected_lead, msg=enc)
            decoded = decode_compact_board(enc)
            self.assertIsNotNone(decoded)
            assert decoded is not None
            out, template = decoded
            self.assertEqual(out, board)
            self.assertEqual(template, [])


class BrandTests(unittest.TestCase):
    def test_detect_brand_dozens_and_kissytape(self) -> None:
        self.assertEqual(detect_brand("Dozens [0:0:0+0:0, N]"), "DOZENS")
        self.assertEqual(detect_brand("Kissytape [0:0:0+0:0, N]"), "KISSYTAPE")
        self.assertEqual(detect_brand("<Kissytape>"), "KISSYTAPE")
        self.assertIsNone(detect_brand("issytape [0:0:0+0:0, N]"))
        self.assertIsNone(detect_brand(""))


class ParseSaveTests(unittest.TestCase):
    SAVE = (
        "Kissytape [0:0:0+0:374957, 3(4O)-4(3O):1, 3(O4)-4(3X):4, N]"
    )

    def tearDown(self) -> None:
        theme.enable_kissy(False)

    def test_full_kissytape_paste(self) -> None:
        parsed = parse_save(self.SAVE)
        self.assertEqual(parsed.brand, "KISSYTAPE")
        self.assertEqual(parsed.role_p1, "3(4O)-4(3O)")
        self.assertEqual(parsed.role_p2, "3(O4)-4(3X)")
        self.assertEqual(parsed.p1_depth, 1)
        self.assertEqual(parsed.p2_depth, 4)
        self.assertEqual(parsed.draw_mode, "neither")
        self.assertIsNotNone(parsed.board)

    def test_truncated_brand_does_not_detect(self) -> None:
        # Leading K dropped — brand must not falsely match.
        truncated = self.SAVE[1:]
        self.assertTrue(truncated.lower().startswith("issytape"))
        self.assertIsNone(detect_brand(truncated))

    def test_partial_roles_ok(self) -> None:
        parsed = parse_save("3(4O)-4(3O):2")
        self.assertEqual(parsed.role_p1, "3(4O)-4(3O)")
        self.assertEqual(parsed.p1_depth, 2)
        self.assertIsNone(parsed.role_p2)

    def test_draw_modes(self) -> None:
        self.assertEqual(parse_save("N").draw_mode, "neither")
        self.assertEqual(parse_save("R").draw_mode, "rare")
        self.assertEqual(parse_save("M").draw_mode, "mover")

    def test_draw_code_last_match_wins(self) -> None:
        self.assertEqual(
            parse_save("Kissytape [0:0:0+0:0, N, R]").draw_mode,
            "rare",
        )

    def test_draw_code_absent_when_no_token(self) -> None:
        # Z is not a draw token; avoid stray R/M/N elsewhere in the string.
        self.assertIsNone(parse_save("Kissytape [0:0:0+0:0, Z]").draw_mode)

    def test_apply_switches_theme_and_fields(self) -> None:
        theme.enable_kissy(False)
        setup = default_setup()
        parsed = parse_save(self.SAVE)
        updated = apply_parsed_to_setup(setup, parsed)
        self.assertEqual(theme.get().title, "KISSYTAPE")
        self.assertEqual(updated.role_p1, "3(4O)-4(3O)")
        self.assertEqual(updated.role_p2, "3(O4)-4(3X)")
        self.assertEqual(updated.p1_depth, 1)
        self.assertEqual(updated.p2_depth, 4)
        self.assertFalse(updated.rare_draws)
        self.assertFalse(updated.mover_advantage)
        self.assertTrue(updated.advanced)
        self.assertIsNotNone(updated.resume_board)

    def test_encode_save_roundtrip_parse(self) -> None:
        theme.enable_kissy(True)
        text = encode_save(
            board="XOXO",
            start_with=[],
            role_p1="3(4O)-4(3O)",
            role_p2="3(O4)-4(3X)",
            p1_depth=1,
            p2_depth=4,
            rare_draws=False,
            mover_advantage=False,
        )
        self.assertTrue(text.startswith("Kissytape "))
        self.assertTrue(text.rstrip("]").endswith("S") or text.endswith(", S]"))
        parsed = parse_save(text)
        self.assertEqual(parsed.brand, "KISSYTAPE")
        self.assertEqual(parsed.role_p1, "3(4O)-4(3O)")
        self.assertEqual(parsed.role_p2, "3(O4)-4(3X)")
        self.assertEqual(parsed.mode, "S")
        self.assertIn(parsed.role_p1, state.ROLE_GOALS)
        self.assertIn(parsed.role_p2, state.ROLE_GOALS)

    def test_encode_puzzle_mode_flag(self) -> None:
        text = encode_save(
            board="XO",
            start_with=[],
            role_p1="3(4O)-4(3O)",
            role_p2="3(O4)-4(3X)",
            p1_depth=None,
            p2_depth=4,
            puzzle_mode=True,
            puzzle_index=42,
            puzzle_tier="hard",
        )
        self.assertEqual(text, "Dozens Puzzle [42, hard]")
        parsed = parse_save(text)
        self.assertEqual(parsed.mode, "P")
        self.assertEqual(parsed.puzzle_index, 42)
        self.assertEqual(parsed.puzzle_tier, "hard")

    def test_legacy_save_without_mode_defaults_to_standard(self) -> None:
        legacy = "Dozens [0:0:0+0:1, 3(4O)-4(3O), 3(O4)-4(3X), N]"
        parsed = parse_save(legacy)
        self.assertEqual(parsed.mode, "S")
        self.assertEqual(parsed.draw_mode, "neither")

    def test_puzzle_paste_sets_mode_without_resume(self) -> None:
        theme.enable_kissy(False)
        setup = default_setup()
        parsed = parse_save("Kissytape Puzzle [7, medium]")
        updated = apply_parsed_to_setup(setup, parsed)
        self.assertEqual(theme.get().title, "KISSYTAPE")
        self.assertTrue(updated.puzzle_mode)
        self.assertEqual(updated.puzzle_index, 7)
        self.assertEqual(updated.puzzle_tier, "medium")
        self.assertIsNone(updated.resume_board)


if __name__ == "__main__":
    unittest.main()
