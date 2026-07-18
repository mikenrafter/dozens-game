"""Setup-menu paste debounce / navigation — regressions from manual TUI testing."""

from __future__ import annotations

import time
import unittest
from unittest import mock

from setup_menu import (
    _PASTE_IDLE_S,
    _PASTE_SETTLE_S,
    _apply_arrow_burst,
    _apply_import_text,
    _burst_is_import_paste,
    _burst_text,
    _should_paste_settle,
    _settle_burst,
    default_setup,
)


def _keys(s: str) -> list[str]:
    return ["space" if c == " " else c for c in s]


class BurstTextTests(unittest.TestCase):
    def test_burst_text_joins_printables_and_space(self) -> None:
        self.assertEqual(_burst_text(["K", "i", "space", "x"]), "Ki x")
        self.assertEqual(_burst_text(["left", "K", "up"]), "K")


class PasteDetectionTests(unittest.TestCase):
    SAVE = "Kissytape [0:0:0+0:374957, 3(4O)-4(3O):1, 3(O4)-4(3X):4, N]"

    def test_full_save_is_paste_off_import_focus(self) -> None:
        keys = _keys(self.SAVE)
        self.assertTrue(_burst_is_import_paste(keys, "advanced"))
        self.assertEqual(_burst_text(keys), self.SAVE)

    def test_truncated_issytape_still_detected_as_paste(self) -> None:
        keys = _keys(self.SAVE[1:])
        self.assertTrue(_burst_is_import_paste(keys, "advanced"))
        self.assertTrue(_burst_text(keys).startswith("issytape"))

    def test_arrows_never_count_as_paste(self) -> None:
        self.assertFalse(_burst_is_import_paste(["left"] * 10, "import"))
        self.assertFalse(_burst_is_import_paste(["up", "up", "down"], "advanced"))
        self.assertEqual(_burst_text(["left", "right"]), "")

    def test_solo_leading_k_is_not_yet_paste(self) -> None:
        self.assertFalse(_burst_is_import_paste(["K"], "advanced"))
        self.assertFalse(_burst_is_import_paste(["K"], "import"))


class PasteSettleGateTests(unittest.TestCase):
    def test_arrows_never_trigger_settle(self) -> None:
        self.assertFalse(_should_paste_settle(["left"], "import"))
        self.assertFalse(_should_paste_settle(["left", "left", "right"], "import"))
        self.assertFalse(_should_paste_settle(["up", "up"], "advanced"))

    def test_mixed_text_and_nav_does_not_block_on_settle(self) -> None:
        self.assertFalse(_should_paste_settle(["K", "left"], "advanced"))

    def test_pastable_text_triggers_settle(self) -> None:
        # Single char no longer debounces — paste needs 2+ chars arriving together.
        self.assertFalse(_should_paste_settle(["K"], "advanced"))
        self.assertTrue(_should_paste_settle(["K", "i", "s"], "advanced"))
        self.assertTrue(_should_paste_settle(_keys("Dozens [0:0:0+0:1, N]"), "p1"))


class SettleBurstTests(unittest.TestCase):
    def test_idle_ends_well_under_max_settle(self) -> None:
        with mock.patch("ui.poll_key") as pk:
            seq = list("iss")

            def side(timeout: float = 0.0) -> str | None:
                if seq:
                    return seq.pop(0)
                if timeout:
                    time.sleep(min(timeout, 0.01))
                return None

            pk.side_effect = side
            t0 = time.monotonic()
            burst, leftover = _settle_burst(["K"], _PASTE_SETTLE_S, _PASTE_IDLE_S)
            elapsed = time.monotonic() - t0

        self.assertEqual("".join(burst), "Kiss")
        self.assertEqual(leftover, [])
        self.assertLess(elapsed, 0.12)
        self.assertLess(elapsed, _PASTE_SETTLE_S)

    def test_nav_aborts_immediately_without_waiting_out_settle(self) -> None:
        with mock.patch("ui.poll_key") as pk:
            calls = {"n": 0}

            def side(timeout: float = 0.0) -> str | None:
                calls["n"] += 1
                if calls["n"] == 1:
                    return "left"
                return None

            pk.side_effect = side
            t0 = time.monotonic()
            burst, leftover = _settle_burst(["K"], _PASTE_SETTLE_S, _PASTE_IDLE_S)
            elapsed = time.monotonic() - t0

        self.assertEqual(burst, ["K"])
        self.assertEqual(leftover, ["left"])
        self.assertLess(elapsed, 0.05)

    def test_nav_drains_following_arrows_same_abort(self) -> None:
        with mock.patch("ui.poll_key") as pk:
            seq: list[str | None] = ["left", "left", "right", None]

            def side(timeout: float = 0.0) -> str | None:
                if seq:
                    return seq.pop(0)
                return None

            pk.side_effect = side
            burst, leftover = _settle_burst(["K"], _PASTE_SETTLE_S, _PASTE_IDLE_S)

        self.assertEqual(burst, ["K"])
        self.assertEqual(leftover, ["left", "left", "right"])


class ArrowBurstTests(unittest.TestCase):
    def test_import_left_right_repeat(self) -> None:
        focus, cur, unhandled = _apply_arrow_burst(
            ["left", "left", "right"],
            focus=3,
            focus_id="import",
            focusable_ids=["a", "b", "import"],
            import_cursor=5,
            import_len=10,
        )
        self.assertEqual(unhandled, [])
        self.assertEqual(cur, 4)  # 5 - 2 + 1
        self.assertEqual(focus, 3)

    def test_up_down_moves_focus(self) -> None:
        ids = ["a", "b", "c"]
        focus, cur, unhandled = _apply_arrow_burst(
            ["down", "down"],
            focus=0,
            focus_id="a",
            focusable_ids=ids,
            import_cursor=0,
            import_len=0,
        )
        self.assertEqual(unhandled, [])
        self.assertEqual(focus, 2)


class ImportApplyTests(unittest.TestCase):
    def tearDown(self) -> None:
        import theme

        theme.enable_kissy(False)

    def test_full_kissytape_import_keeps_leading_k(self) -> None:
        save = "Kissytape [0:0:0+0:374957, 3(4O)-4(3O):1, 3(O4)-4(3X):4, N]"
        setup = _apply_import_text(default_setup(), save)
        self.assertEqual(setup.import_text, save)
        self.assertTrue(setup.import_text.startswith("Kissytape"))
        self.assertEqual(setup.role_p1, "3(4O)-4(3O)")
        self.assertEqual(setup.role_p2, "3(O4)-4(3X)")


if __name__ == "__main__":
    unittest.main()
