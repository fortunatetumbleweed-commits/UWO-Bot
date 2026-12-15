"""2026-12-14: Narvik's route crosses ice, and this ship has no parts for it."""
import os
import unittest
from unittest import mock

_FRAME = "tests/stage_suite/frames/world_map_ice_breaking_notice.png"


class TheShipCannotGoThere(unittest.TestCase):

    def setUp(self):
        if not os.path.exists(_FRAME):
            self.skipTest("stage frame not available")
        from PIL import Image
        self.frame = Image.open(_FRAME).convert("RGB")

    def test_the_card_is_cancelled_and_never_confirmed(self):
        from actions.sail_actions import confirm_departure_notice
        taps = []
        with mock.patch("actions.sail_actions.capture_screen", return_value=self.frame), \
             mock.patch("actions.ui.tap_text", side_effect=lambda _f, t, **_k: taps.append(t)):
            res = confirm_departure_notice("Narvik")
        self.assertEqual(taps, ["cancel"])
        self.assertTrue(res["cannot_sail"])
        self.assertFalse(res["confirmed"])

    def test_the_task_is_told_why_at_once(self):
        from brain.activities.world_map import WorldMapActivity
        from brain.dispatcher import BLOCKED, UNREAD
        act = WorldMapActivity()
        with mock.patch("actions.sail_actions.destination_commit_control",
                        return_value=(1282, 1010)), \
             mock.patch("actions.sail_actions.confirm_departure_notice",
                        return_value={"seen": True, "confirmed": False, "cannot_sail": True,
                                      "reason": "the ship lacks the parts"}), \
             mock.patch.object(act, "_tap_at"), mock.patch.object(act, "_frame"):
            self.assertFalse(act._commit_departure("Narvik"))
        res = act._not_committed("Narvik", "no button")
        self.assertEqual((res.status, res.detail), (BLOCKED, "the ship lacks the parts"))
        self.assertEqual(act._not_committed("Palma", "no button").status, UNREAD,
                         "it says nothing about the next port")


if __name__ == "__main__":
    unittest.main()
