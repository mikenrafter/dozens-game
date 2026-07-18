"""Puzzle-mode setup helpers: focus, paste, annotations, day travel."""

from __future__ import annotations

import datetime as dt
import io
import unittest
from dataclasses import replace
from unittest import mock

import puzzle
import setup_menu
import state
from setup_menu import (
    GameSetup,
    _burst_is_import_paste,
    _focusable_ids_for,
    _puzzle_day_window,
    _puzzle_variant_annotation,
    _should_ignore_paste,
    apply_puzzle_to_setup,
    default_setup,
)


def _keys(s: str) -> list[str]:
    return ["space" if c == " " else c for c in s]


def _pz(
    variant: int = 1,
    *,
    solved: bool = False,
    tier: str = "hard",
    catalog_index: int = 0,
) -> puzzle.PuzzleSpec:
    a, b = state.VARIANTS[variant]
    sols = 2 if tier == "hard" else puzzle._tier_solution_placeholder(tier)  # type: ignore[arg-type]
    starts = "XOXOX" if tier == "hard" else "XOXO"
    if tier == "easy":
        min_length, max_length = 16, 19
    elif tier == "medium":
        min_length, max_length = 21, 25
    else:
        min_length, max_length = 31, 33
    mid, end = puzzle.opponent_depths_for_goal("win")
    return puzzle.PuzzleSpec(
        variant=variant,
        tier=tier,  # type: ignore[arg-type]
        min_length=min_length,
        max_length=max_length,
        starts_with=starts,
        draw_mode="neither",
        goal="win",
        bot_depth=mid,
        human_seat=state.P1,
        role_p1=a,
        role_p2=b,
        solutions=sols,
        solved=solved,
        bot_depth_mid=mid,
        bot_depth_end=end,
        mid_end=len(starts) + (max_length - len(starts)) // 2,
        catalog_index=catalog_index,
    )


class FocusableIdsTests(unittest.TestCase):
    def test_dailies_view_excludes_match_rows_and_browse_ids(self) -> None:
        setup = replace(default_setup(), puzzle_mode=True, puzzle_view="dailies")
        ids = _focusable_ids_for(setup, puzzles=[_pz(catalog_index=i) for i in range(5)])
        for rid in ("p1", "p2", "start", "normal", "rare", "mover"):
            self.assertNotIn(rid, ids)
        self.assertIn("puzzle", ids)
        self.assertNotIn("puzzle_view", ids)  # view is now the box-title tab strip
        self.assertIn("puzzle_day", ids)
        self.assertIn("puzzle_skip_solved", ids)
        self.assertIn("daily0", ids)
        self.assertIn("import", ids)
        self.assertNotIn("variant1", ids)
        # Browse-only ids must be absent while the dailies view is active.
        for rid in (
            "browse0",
            "filter_tier",
            "filter_variant",
            "filter_goal",
            "puzzle_index",
            "puzzle_random",
        ):
            self.assertNotIn(rid, ids)

    def test_browse_view_excludes_match_rows_and_daily_ids(self) -> None:
        setup = replace(default_setup(), puzzle_mode=True, puzzle_view="browse")
        ids = _focusable_ids_for(setup, puzzles=[_pz(catalog_index=i) for i in range(5)])
        for rid in ("p1", "p2", "start", "normal", "rare", "mover"):
            self.assertNotIn(rid, ids)
        self.assertIn("puzzle", ids)
        self.assertNotIn("puzzle_view", ids)  # view is now the box-title tab strip
        self.assertIn("filter_tier", ids)
        self.assertIn("filter_variant", ids)
        self.assertIn("filter_goal", ids)
        self.assertIn("puzzle_index", ids)
        self.assertIn("puzzle_random", ids)
        self.assertIn("browse0", ids)
        self.assertIn("import", ids)
        self.assertNotIn("variant1", ids)
        # Dailies-only ids must be absent while the browse view is active.
        for rid in ("puzzle_day", "puzzle_skip_solved", "daily0"):
            self.assertNotIn(rid, ids)

    def test_standard_mode_includes_match_rows(self) -> None:
        setup = default_setup()
        ids = _focusable_ids_for(setup, puzzles=None)
        self.assertIn("p1", ids)
        self.assertIn("import", ids)
        self.assertNotIn("puzzle_day", ids)
        self.assertNotIn("puzzle_view", ids)


class PasteIgnoreTests(unittest.TestCase):
    def test_paste_allowed_in_puzzle_mode(self) -> None:
        self.assertFalse(_should_ignore_paste(True))
        self.assertFalse(_should_ignore_paste(False))

    def test_burst_still_detects_puzzle_paste(self) -> None:
        keys = _keys("Dozens Puzzle [42, hard]")
        self.assertTrue(_burst_is_import_paste(keys, "advanced"))


class DayWindowTests(unittest.TestCase):
    def test_ten_days_ending_today(self) -> None:
        today = dt.date(2026, 7, 16)
        days = _puzzle_day_window(today)
        self.assertEqual(len(days), 10)
        self.assertEqual(days[0], today)
        self.assertEqual(days[-1], today - dt.timedelta(days=9))


class AnnotationTests(unittest.TestCase):
    def test_hard_uses_red_difficulty(self) -> None:
        text, color = _puzzle_variant_annotation(_pz(tier="hard"))
        self.assertIn("hard", text)
        self.assertEqual(color, puzzle.COLOR_HARD)

    def test_solved_is_unilaterally_green(self) -> None:
        text, color = _puzzle_variant_annotation(
            _pz(solved=True, tier="medium", catalog_index=3)
        )
        self.assertEqual(color, puzzle.COLOR_SOLVED)
        self.assertIn("solved", text.lower())
        self.assertIn("#3", text)


class ApplyPuzzleTests(unittest.TestCase):
    def test_applies_full_state(self) -> None:
        p = _pz(variant=2, tier="medium", catalog_index=17)
        p.human_seat = state.P2
        p.draw_mode = "rare"
        setup = apply_puzzle_to_setup(default_setup(), p)
        self.assertEqual(setup.variant, 2)
        self.assertEqual(setup.puzzle_index, 17)
        self.assertEqual(setup.puzzle_tier, "medium")
        self.assertEqual(setup.role_p1, p.role_p1)
        self.assertEqual(setup.role_p2, p.role_p2)
        self.assertEqual(setup.p2_depth, None)  # human
        self.assertEqual(setup.p1_depth, p.bot_depth_mid)  # bot mid depth
        self.assertEqual(setup.puzzle_bot_depth_mid, p.bot_depth_mid)
        self.assertEqual(setup.puzzle_bot_depth_end, p.bot_depth_end)
        self.assertEqual(setup.puzzle_mid_end, p.mid_end)
        self.assertTrue(setup.rare_draws)
        self.assertEqual("".join(setup.start_with), "".join(p.starts_with))
        self.assertTrue(setup.puzzle_mode)
        self.assertEqual(setup.puzzle_goal, "win")
        self.assertEqual(setup.puzzle_min_length, p.min_length)
        self.assertEqual(setup.puzzle_max_length, p.max_length)


class EnterOnlyStartsInPuzzleModeTests(unittest.TestCase):
    """Enter must only start the game in puzzle mode — never select/load."""

    def _catalog(self) -> list[puzzle.PuzzleSpec]:
        return [_pz(catalog_index=i) for i in range(3)]

    def _drive(
        self, bursts: list[list[str]], *, day_puzzles_n: int = 1
    ) -> GameSetup | None:
        catalog = self._catalog()
        day_puzzles = catalog[:day_puzzles_n]
        it = iter(bursts)

        def fake_burst(*_a, **_kw):
            try:
                return next(it)
            except StopIteration:
                return ["quit"]

        setup = default_setup()
        setup.puzzle_mode = True
        with (
            mock.patch("puzzle_pool.load_puzzle_list", return_value=catalog),
            mock.patch("puzzles_cache.recover_staging"),
            mock.patch("puzzles_cache.solved_indices", return_value=set()),
            mock.patch(
                "puzzles_cache.ensure_day",
                side_effect=lambda day, **kw: list(day_puzzles),
            ),
            mock.patch("ui.read_key_burst", side_effect=fake_burst),
            mock.patch("sys.stdout", io.StringIO()),
        ):
            return setup_menu.prompt_game_setup(setup)

    def test_enter_on_browse_item_does_not_select_it(self) -> None:
        # focus 0 ("puzzle") -> down to "puzzle_view" -> space switches to
        # browse -> 7 more downs lands on "browse1" (catalog index 1).
        result = self._drive(
            [["down"], ["space"], ["down"] * 7, ["enter"]], day_puzzles_n=1
        )
        self.assertIsNotNone(result)
        assert result is not None
        # Daily auto-pick (index 0) stays selected — enter never touches browse1.
        self.assertEqual(result.puzzle_index, 0)

    def test_space_on_browse_item_selects_it_then_enter_starts(self) -> None:
        # right on tab (focus 0) switches Daily → Catalog; 7 downs lands on browse1.
        result = self._drive(
            [["right"], ["down"] * 7, ["space"], ["enter"]],
            day_puzzles_n=1,
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.puzzle_index, 1)

    def test_enter_on_daily_item_does_not_apply_it(self) -> None:
        # focus 0 -> 5 downs lands on "daily1" (catalog index 1), dailies
        # is the default view so no switch is needed.
        result = self._drive([["down"] * 5, ["enter"]], day_puzzles_n=2)
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.puzzle_index, 0)

    def test_space_on_daily_item_applies_it(self) -> None:
        result = self._drive(
            [["down"] * 4, ["space"], ["enter"]], day_puzzles_n=2
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.puzzle_index, 1)

    def test_enter_on_puzzle_index_field_does_not_load_typed_digits(
        self,
    ) -> None:
        # Switch to browse view, then land on "puzzle_index"; type "2" and
        # Enter — must not load index 2.
        result = self._drive(
            [["down"], ["space"], ["down"] * 4, ["2"], ["enter"]],
            day_puzzles_n=1,
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.puzzle_index, 0)

    def test_space_on_puzzle_index_field_loads_typed_digits(self) -> None:
        # right on tab switches Daily → Catalog; 4 downs lands on puzzle_index.
        result = self._drive(
            [["right"], ["down"] * 4, ["2"], ["space"], ["enter"]],
            day_puzzles_n=1,
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.puzzle_index, 2)


class ViewSwitcherTests(unittest.TestCase):
    """Roles box shows dailies XOR browse — never both."""

    def _catalog(self) -> list[puzzle.PuzzleSpec]:
        return [_pz(catalog_index=i) for i in range(3)]

    def _drive(
        self, bursts: list[list[str]], *, day_puzzles_n: int = 1
    ) -> GameSetup | None:
        catalog = self._catalog()
        day_puzzles = catalog[:day_puzzles_n]
        it = iter(bursts)

        def fake_burst(*_a, **_kw):
            try:
                return next(it)
            except StopIteration:
                return ["quit"]

        setup = default_setup()
        setup.puzzle_mode = True
        with (
            mock.patch("puzzle_pool.load_puzzle_list", return_value=catalog),
            mock.patch("puzzles_cache.recover_staging"),
            mock.patch("puzzles_cache.solved_indices", return_value=set()),
            mock.patch(
                "puzzles_cache.ensure_day",
                side_effect=lambda day, **kw: list(day_puzzles),
            ),
            mock.patch("ui.read_key_burst", side_effect=fake_burst),
            mock.patch("sys.stdout", io.StringIO()),
        ):
            return setup_menu.prompt_game_setup(setup)

    def test_default_view_is_dailies(self) -> None:
        setup = default_setup()
        self.assertEqual(setup.puzzle_view, "dailies")

    def test_space_on_switcher_toggles_to_browse_and_back(self) -> None:
        result = self._drive(
            [["down"], ["space"], ["space"], ["enter"]], day_puzzles_n=1
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.puzzle_view, "dailies")

    def test_arrow_on_switcher_toggles_view(self) -> None:
        # right on the tab row (focus 0) cycles Daily → Catalog (browse).
        result = self._drive([["right"], ["enter"]], day_puzzles_n=1)
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.puzzle_view, "browse")


class GameSetupDefaultsTests(unittest.TestCase):
    def test_puzzle_fields_default_off(self) -> None:
        s = GameSetup()
        self.assertFalse(s.puzzle_mode)
        self.assertIsNone(s.puzzle_goal)
        self.assertFalse(s.puzzle_skip_solved)
        self.assertEqual(s.puzzle_view, "dailies")


class SetupHelpLinesTests(unittest.TestCase):
    """Footer spacing rule: single \\n within a group, one blank between groups."""

    def test_standard_mode_layout(self) -> None:
        setup = default_setup()
        lines = setup_menu._setup_help_lines(setup, True)
        blank_idx = [i for i, ln in enumerate(lines) if ln == ""]
        self.assertEqual(len(blank_idx), 1, msg=lines)
        # No blank line anywhere except the single group separator.
        nav = lines[: blank_idx[0]]
        start_quit = lines[blank_idx[0] + 1 :]
        self.assertEqual(len(nav), 5)
        self.assertEqual(len(start_quit), 2)
        self.assertTrue(all(ln for ln in nav))
        self.assertTrue(all(ln for ln in start_quit))
        self.assertIn("move focus", nav[0])
        self.assertIn("enter", start_quit[0])
        self.assertIn("quit", start_quit[1])

    def test_puzzle_mode_dailies_wording(self) -> None:
        setup = replace(
            default_setup(), puzzle_mode=True, puzzle_view="dailies"
        )
        lines = setup_menu._setup_help_lines(setup, True)
        self.assertEqual(lines.count(""), 1)
        joined = "\n".join(lines)
        self.assertIn("day", joined.lower())

    def test_puzzle_mode_browse_wording(self) -> None:
        setup = replace(default_setup(), puzzle_mode=True, puzzle_view="browse")
        lines = setup_menu._setup_help_lines(setup, True)
        self.assertEqual(lines.count(""), 1)
        joined = "\n".join(lines)
        self.assertIn("browse", joined.lower())

    def test_never_triple_blank(self) -> None:
        for puzzle_mode in (False, True):
            for view in ("dailies", "browse"):
                setup = replace(
                    default_setup(), puzzle_mode=puzzle_mode, puzzle_view=view
                )
                lines = setup_menu._setup_help_lines(setup, True)
                # No two consecutive blank lines.
                for a, b in zip(lines, lines[1:]):
                    self.assertFalse(a == "" and b == "", msg=lines)


class CompactPuzzleChromeTests(unittest.TestCase):
    """Puzzle mode collapses title art and hides Match rows except import."""

    def test_title_collapses_to_dozens_puzzle(self) -> None:
        import re

        import theme

        theme.enable_kissy(False)
        width = setup_menu._menu_width(puzzle_mode=True)
        full = setup_menu._title_box(width, puzzle_mode=False)
        compact = setup_menu._title_box(width, puzzle_mode=True)
        self.assertLess(len(compact), len(full))
        # Borders + one content row only (no tagline).
        self.assertEqual(len(compact), 3)
        plain = re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(compact))
        self.assertIn("DOZENS PUZZLE", plain)
        self.assertNotIn("run-building", plain)

    def test_title_collapses_to_kissytape_puzzle(self) -> None:
        import re

        import theme

        theme.enable_kissy(True)
        try:
            width = setup_menu._menu_width(puzzle_mode=True)
            compact = setup_menu._title_box(width, puzzle_mode=True)
            plain = re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(compact))
            self.assertIn("KISSYTAPE PUZZLE", plain)
            self.assertEqual(len(compact), 3)
        finally:
            theme.enable_kissy(False)


if __name__ == "__main__":
    unittest.main()
