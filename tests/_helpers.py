"""Shared unittest helpers for kissytape tests."""

from __future__ import annotations

import state
import theme


class StateCleanupMixin:
    """Reset global game flags after each test."""

    def tearDown(self) -> None:
        theme.enable_kissy(False)
        state.IGNORED_PATTERNS.clear()
        state.MOVER_ADVANTAGE = False
        state.RARE_DRAWS = False
