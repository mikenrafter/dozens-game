"""Puzzle browser mini-tape strip, alternating item backgrounds, fills."""

from __future__ import annotations

import re
import unittest

import puzzle
import setup_menu
import state
import theme
import ui

_CELL_RE = re.compile(
    r"\x1b\[48;2;(\d+);(\d+);(\d+)m\x1b\[38;2;(\d+);(\d+);(\d+)m(.)"
)


def _parse_strip(
    s: str,
) -> list[tuple[tuple[int, int, int], tuple[int, int, int], str]]:
    out: list[tuple[tuple[int, int, int], tuple[int, int, int], str]] = []
    for m in _CELL_RE.finditer(s):
        r, g, b, fr, fg, fb, ch = m.groups()
        out.append(((int(r), int(g), int(b)), (int(fr), int(fg), int(fb)), ch))
    return out


def _pz(
    *,
    tier: str = "hard",
    goal: str = "win",
    min_length: int = 31,
    max_length: int = 33,
    starts: str = "XOXOX",
    human_seat: int = state.P1,
    catalog_index: int = 0,
) -> puzzle.PuzzleSpec:
    a, b = state.VARIANTS[1]
    mid, end = puzzle.opponent_depths_for_goal(goal)  # type: ignore[arg-type]
    return puzzle.PuzzleSpec(
        variant=1,
        tier=tier,  # type: ignore[arg-type]
        min_length=min_length,
        max_length=max_length,
        starts_with=starts,
        draw_mode="neither",
        goal=goal,  # type: ignore[arg-type]
        bot_depth=mid,
        human_seat=human_seat,
        role_p1=a,
        role_p2=b,
        solutions=2,
        bot_depth_mid=mid,
        bot_depth_end=end,
        mid_end=len(starts) + (max_length - len(starts)) // 2,
        catalog_index=catalog_index,
    )


class BrowserTapeStripTests(unittest.TestCase):
    def setUp(self) -> None:
        theme.enable_kissy(False)

    def test_prefix_columns_use_prefix_fairway_bg(self) -> None:
        p = _pz()
        cells = _parse_strip(setup_menu._browser_tape_strip(p))
        t = theme.get()
        self.assertEqual(len(cells), p.max_length)
        for i in range(len(p.starts_with)):
            bg, _fg, ch = cells[i]
            self.assertEqual(bg, t.stone_prefix_bg)
            self.assertEqual(ch, p.starts_with[i])

    def test_middle_columns_alternate_seat_fairway_bg(self) -> None:
        p = _pz()
        cells = _parse_strip(setup_menu._browser_tape_strip(p))
        t = theme.get()
        prefix_len = len(p.starts_with)
        zone_lo = p.min_length - 1
        for i in range(prefix_len, zone_lo):
            bg, _fg, ch = cells[i]
            expected = t.stone_p1_bg if i % 2 == 0 else t.stone_p2_bg
            self.assertEqual(bg, expected, msg=f"col {i}")
            self.assertEqual(ch, " ")

    def test_win_goal_finish_zone_writes_min_length_digits(self) -> None:
        p = _pz(goal="win", min_length=31, max_length=33)
        cells = _parse_strip(setup_menu._browser_tape_strip(p))
        self.assertEqual(len(cells), p.max_length)
        # "31" then · for the leftover zone column; finish BGs throughout.
        self.assertEqual(cells[30][2], "3")
        self.assertEqual(cells[30][0], ui.CHECKER_WHITE)  # (30+0) % 2 == 0
        self.assertEqual(cells[31][2], "1")
        self.assertEqual(cells[31][0], ui.CHECKER_BLACK)
        self.assertEqual(cells[32][2], "\u00b7")
        self.assertEqual(cells[32][0], ui.CHECKER_WHITE)

    def test_lose_goal_finish_zone_digits_on_opponent_seat(self) -> None:
        p = _pz(goal="lose", min_length=31, max_length=33, human_seat=state.P1)
        cells = _parse_strip(setup_menu._browser_tape_strip(p))
        self.assertEqual(cells[30][2], "3")
        self.assertEqual(cells[30][0], ui.CHECKER_WHITE)
        self.assertEqual(cells[31][2], "1")
        self.assertEqual(cells[32][2], "\u00b7")

    def test_survive_goal_writes_min_digit_in_single_column(self) -> None:
        p = _pz(goal="draw", min_length=20, max_length=24, starts="XOXO")
        cells = _parse_strip(setup_menu._browser_tape_strip(p))
        marker_col = p.min_length - 1
        bg, _fg, ch = cells[marker_col]
        # One-column survive zone: first digit of "20".
        self.assertEqual(ch, "2")
        self.assertIn(bg, (ui.SURVIVE_WHITE, ui.SURVIVE_GRAY))
        self.assertNotEqual(cells[marker_col + 1][2], "\u00b7")
        self.assertNotIn(
            cells[marker_col + 1][0], (ui.SURVIVE_WHITE, ui.SURVIVE_GRAY)
        )


class BrowserItemBgTests(unittest.TestCase):
    def test_alternates_between_two_distinct_colors(self) -> None:
        bg0 = setup_menu._browser_item_bg(0)
        bg1 = setup_menu._browser_item_bg(1)
        bg2 = setup_menu._browser_item_bg(2)
        self.assertNotEqual(bg0, bg1)
        self.assertEqual(bg0, bg2)


class ContrastFgTests(unittest.TestCase):
    def test_dark_bg_gets_light_fg(self) -> None:
        self.assertEqual(setup_menu._contrast_fg((10, 10, 10)), (245, 245, 245))

    def test_light_bg_gets_dark_fg(self) -> None:
        self.assertEqual(setup_menu._contrast_fg((230, 230, 230)), (22, 22, 22))


class FillBgTests(unittest.TestCase):
    def test_pads_visible_width_with_bg_color(self) -> None:
        out = setup_menu._fill_bg("abc", 10, (1, 2, 3))
        self.assertEqual(setup_menu._vis(out), 10)
        self.assertTrue(out.startswith("abc"))
        self.assertIn("\x1b[48;2;1;2;3m", out)

    def test_no_pad_when_already_wide_enough(self) -> None:
        out = setup_menu._fill_bg("abcdef", 4, (1, 2, 3))
        self.assertEqual(out, "abcdef")


class BrowserItemLinesTests(unittest.TestCase):
    def setUp(self) -> None:
        theme.enable_kissy(False)

    def test_two_lines_padded_to_item_width(self) -> None:
        p = _pz(tier="easy", min_length=16, max_length=19, starts="XOX")
        lines = setup_menu._browser_item_lines(
            p,
            solved=False,
            is_daily=False,
            is_selected=True,
            item_width=120,
            bg=(40, 30, 50),
        )
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertEqual(setup_menu._vis(line), 120)

    def test_layout_has_tier_condition_bot_prefix(self) -> None:
        p = _pz(
            tier="medium",
            goal="lose",
            min_length=17,
            max_length=20,
            starts="XOXO",
            human_seat=state.P1,
            catalog_index=42,
        )
        lines = setup_menu._browser_item_lines(
            p,
            solved=False,
            is_daily=False,
            is_selected=False,
            item_width=120,
            bg=(40, 30, 50),
        )
        # Strip ansi for assertions.
        plain = [re.sub(r"\x1b\[[0-9;]*m", "", line) for line in lines]
        self.assertIn("#42  ", plain[0])
        self.assertIn("medium", plain[0])
        self.assertIn("lose", plain[0])
        self.assertNotIn("score", plain[0])
        # Human is P1 → 7 spaces; bot is P2 → botM-E:
        self.assertIn("bot", plain[1])
        self.assertRegex(plain[1], r"bot\d+-\d+:")


if __name__ == "__main__":
    unittest.main()
