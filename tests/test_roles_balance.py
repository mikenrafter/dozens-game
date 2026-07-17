"""Role pairing, overlap, cascade advantage, and goal notation."""

from __future__ import annotations

import unittest

import state
from tests._helpers import StateCleanupMixin


class UniqueEffectivePairsTests(StateCleanupMixin, unittest.TestCase):
    def test_keys_are_unique(self) -> None:
        pairs = state.unique_effective_pairs()
        keys = [state.effective_pair_key(a, b) for a, b in pairs]
        self.assertEqual(len(keys), len(set(keys)))

    def test_no_overlapping_roles_in_list(self) -> None:
        for a, b in state.unique_effective_pairs():
            self.assertFalse(state.roles_overlap(a, b))

    def test_collapses_fewer_than_raw_non_overlapping_pairs(self) -> None:
        roles = sorted(state.ROLE_GOALS)
        raw = sum(
            1
            for i, a in enumerate(roles)
            for b in roles[i + 1 :]
            if not state.roles_overlap(a, b)
        )
        self.assertLess(len(state.unique_effective_pairs()), raw)


class OverlapAndAdvantageTests(StateCleanupMixin, unittest.TestCase):
    def test_self_overlap_invalid_pair(self) -> None:
        role = next(iter(state.ROLE_GOALS))
        self.assertTrue(state.roles_overlap(role, role))
        self.assertFalse(state.is_valid_pair(role, role))

    def test_variant1_valid_non_overlapping_pair(self) -> None:
        a, b = state.VARIANTS[1]
        self.assertFalse(state.roles_overlap(a, b))
        self.assertTrue(state.is_valid_pair(a, b))

    def test_pair_advantage_has_cascade_text(self) -> None:
        a, b = state.VARIANTS[1]
        adv = state.pair_advantage(a, b)
        self.assertIsInstance(adv, str)
        self.assertTrue(len(adv) > 0)
        self.assertNotEqual(adv, "no cascade data for this pair")


class AdvancedRoleRoundtripTests(unittest.TestCase):
    def test_role_from_goals_goal_token_mapping(self) -> None:
        role = state.role_from_goals("O", "start", "X", "end")
        self.assertEqual(role, "3(O4)-4(3X)")

    def test_parse_role_goals_matches_role_goals(self) -> None:
        role = "3(O4)-4(3X)"
        self.assertEqual(state.parse_role_goals(role), state.ROLE_GOALS[role])

    def test_every_role_roundtrips_through_parse_role_goals(self) -> None:
        for role in state.ROLE_GOALS:
            self.assertEqual(state.parse_role_goals(role), state.ROLE_GOALS[role])


if __name__ == "__main__":
    unittest.main()
