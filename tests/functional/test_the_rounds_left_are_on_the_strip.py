"""What Svear's own screens said on 2026-12-13, read back off the recorded frames.

Round five left materials for most of a sixth, with slot 6 open. The bot dumped them, and went
on dumping after the last cookie was aboard. Both answers were on screen.
"""
import os
import unittest

_FRAMES = "tests/stage_suite/frames/"


def _frame(test, name):
    path = _FRAMES + name
    if not os.path.exists(path):
        test.skipTest("stage frame not available")
    from PIL import Image
    return Image.open(path).convert("RGB")


class TheDayIsSpent(unittest.TestCase):
    """2026-12-14: rows boxed two ways hid Barter, and its red `Cannot Exchange` with it."""

    def test_barter_is_in_the_menu_and_locked(self):
        frame = _frame(self, "svear_barter_cannot_exchange.png")
        from vision.omniparser import parse_fast_cached
        from vision.region_detectors.left_menu import detect_left_menu
        menu = detect_left_menu(list(parse_fast_cached(frame)), frame.width, frame.height,
                                frame=frame)
        self.assertEqual(menu.labels(), ["Explore", "Gifting", "Loot", "Recruit Crew", "Barter"])
        self.assertTrue(menu.find("Barter")["is_locked"])
        self.assertFalse(menu.find("Loot")["is_locked"])


class TheOpenSlotsAreCounted(unittest.TestCase):

    def test_four_spent_two_open_two_locked(self):
        from actions.barter_reader import read_open_rounds
        self.assertEqual(read_open_rounds(_frame(self, "svear_trade_count_two_open.png")), 2)

    def test_the_SEA_beside_the_strip_is_not_a_slot(self):
        """Here the parser also boxed the village at x[0,452], level with the strip."""
        from actions.barter_reader import read_open_rounds
        self.assertEqual(read_open_rounds(_frame(self, "svear_trade_count_three_open.png")), 3)

    def test_the_same_visit_always_plans_for_the_same_six(self):
        """Berber, 2026-12-14: 4 slots at Neutral, 4 at Favorable, 5 at Trusting, 6 at Friendly."""
        from actions.barter_reader import read_open_rounds
        from brain.barter_quantity import slots_amity_can_open
        for grade, used, slots in (("neutral", 0, 4), ("favorable", 1, 4),
                                   ("trusting", 2, 5), ("friendly", 3, 6)):
            with self.subTest(grade):
                left = read_open_rounds(_frame(self, f"berber_slots_{grade}.png"))
                self.assertEqual(used + left, slots)
                self.assertEqual(slots + slots_amity_can_open(grade), 6)

    def test_the_leftovers_of_round_five_are_kept(self):
        from brain.activities.village import VillageActivity
        act = VillageActivity()
        act._tick_frame = _frame(self, "svear_trade_count_two_open.png")
        panel = act._panel()
        act._funded_rounds = panel.rounds_remaining
        act._rounds_after = act._rounds_after_this()
        act._next_round_makes = act._reduced_round_after_this(panel)
        self.assertEqual(act._funded_rounds, 1)
        self.assertGreater(act._next_round_makes, 700)
        self.assertIs(act._is_last_round(330), False)


class SpareIsKnownBeforeTheLastRound(unittest.TestCase):
    """2026-12-14, round four of six: 125 cookies waiting, and 447 Flour no round could use."""

    def test_the_card_shows_the_tile_the_panel_said_was_spare(self):
        from actions.overflow_dialog import _spare_tiles, read_overflow
        from brain.activities.village import VillageActivity
        from vision.omniparser import parse_fast_cached
        act = VillageActivity()
        act._tick_frame = _frame(self, "svear_round_four_of_six.png")
        act._rounds_after = act._rounds_after_this()
        self.assertEqual(act._rounds_after, 2)
        spare = act._spare_after_this()
        self.assertEqual(spare, [(829, 447), (680, 424), (340, 212), (484, 336)])
        card = read_overflow(parse_fast_cached(_frame(self, "svear_round_four_overflow.png")))
        self.assertEqual(card.pending, 125)
        self.assertEqual([(t.qty, n) for t, n in _spare_tiles(card, spare)], [(829, 447)])


class TheCardSaysWhenItIsDone(unittest.TestCase):

    def test_frame_119_has_nothing_waiting(self):
        from actions.overflow_dialog import nothing_waits, read_overflow
        from vision.omniparser import parse_fast_cached
        card = read_overflow(parse_fast_cached(
            _frame(self, "svear_overflow_nothing_waits.png")))
        self.assertEqual(card.free_space, 479)
        self.assertTrue(nothing_waits(card))


if __name__ == "__main__":
    unittest.main()
