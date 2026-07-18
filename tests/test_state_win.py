"""Role notation, contested patterns, draw modes, lookahead ghosts."""

from __future__ import annotations

import unittest

import state
import theme
import ui
from win import is_contested


class RoleNotationTests(unittest.TestCase):
    def test_variant1_effective_masks(self) -> None:
        a, b = state.VARIANTS[1]
        state.set_seat_roles(a, b)
        theme.enable_kissy(False)
        w = theme.get().wild  # ⋅
        self.assertEqual(
            state.format_role_goals(a, b),
            f"(4   {w}{w}Os) (3  X{w}{w}Os)",
        )
        self.assertEqual(
            state.format_role_goals(b, a),
            f"(4   {w}{w}Xs) (3  O{w}{w}Xs)",
        )

    def test_kissy_masks_use_hearts(self) -> None:
        a, b = state.VARIANTS[1]
        theme.enable_kissy(True)
        try:
            w = theme.get().wild  # ♥
            self.assertEqual(w, "\u2665")
            text = state.format_role_goals(a, b)
            self.assertIn(w, text)
            self.assertNotIn("-", text.replace("3-", "").replace("4-", ""))
        finally:
            theme.enable_kissy(False)

    def test_sixteen_roles(self) -> None:
        self.assertEqual(len(state.ROLE_GOALS), 16)

    def test_valid_pair_rejects_overlap(self) -> None:
        roles = list(state.ROLE_GOALS)
        # Same role always overlaps itself.
        self.assertFalse(state.is_valid_pair(roles[0], roles[0]))
        a, b = state.VARIANTS[1]
        self.assertTrue(state.is_valid_pair(a, b))


class ContestedTests(unittest.TestCase):
    def test_length4_shared_patterns_contested(self) -> None:
        a, b = state.VARIANTS[1]
        state.set_seat_roles(a, b)
        # Both seats can claim end-O / start-O length-4 patterns like OOOO.
        self.assertTrue(is_contested("OOOO"))
        self.assertTrue(is_contested("OXXO"))
        self.assertFalse(is_contested("XXO"))


class DrawModeTests(unittest.TestCase):
    def test_flags_roundtrip(self) -> None:
        self.assertEqual(state.draw_mode_flags("neither"), (False, False))
        self.assertEqual(state.draw_mode_flags("rare"), (True, False))
        self.assertEqual(state.draw_mode_flags("mover"), (False, True))
        self.assertEqual(
            state.active_draw_mode(rare_draws=False, mover_advantage=False), "neither"
        )
        self.assertEqual(
            state.active_draw_mode(rare_draws=True, mover_advantage=False), "rare"
        )
        self.assertEqual(
            state.active_draw_mode(rare_draws=False, mover_advantage=True), "mover"
        )


class LookaheadTests(unittest.TestCase):
    def tearDown(self) -> None:
        theme.enable_kissy(False)

    def test_ghost_slots(self) -> None:
        a, b = state.VARIANTS[1]
        state.set_seat_roles(a, b)
        self.assertEqual(ui.lookahead_display("XO", state.P1, "X"), "XOx")
        self.assertEqual(ui.lookahead_display("XO", state.P2, "O"), "XO o")
        self.assertEqual(ui.lookahead_display("X", state.P1, "X"), "X x")
        self.assertEqual(ui.lookahead_display("X", state.P2, "O"), "Xo")


class CensusStrikeTests(unittest.TestCase):
    def test_contested_cell_uses_strike(self) -> None:
        a, b = state.VARIANTS[1]
        state.set_seat_roles(a, b)
        cell = ui.format_census_cell("OOOO", 0, 4, "end", state.P1)
        self.assertIn(ui.STRIKE, cell)


if __name__ == "__main__":
    unittest.main()
