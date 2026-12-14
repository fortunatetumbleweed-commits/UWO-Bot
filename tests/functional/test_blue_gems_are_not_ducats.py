"""Elmina, 2026-12-13: the parse dropped the ducat balance and the blue gems were taken for it, so
99.8M ducats paid was reported as "deeds bought 1,996, ducats 0"."""
import types
import unittest
from pathlib import Path

from brain.activities.bureau import _ducats_seen
from brain.investment import Reading, SUCCESS, UNREADABLE, judge

_FRAME = Path(__file__).resolve().parents[1] / "stage_suite" / "frames" / "invest_balance_missed.png"


def _bar(*numbers):
    return [types.SimpleNamespace(label=n, x1=1400 + 200 * i, y1=30) for i, n in enumerate(numbers)]


class TheBalance(unittest.TestCase):
    def test_it_is_the_first_of_four(self):
        self.assertEqual(_ducats_seen(_bar("201,730", "912,017", "2,258", "733")), 201730)

    def test_with_one_missing_it_is_not_guessed(self):
        self.assertIsNone(_ducats_seen(_bar("112,017", "2,258", "733")))

    @unittest.skipUnless(_FRAME.exists(), "captured frame not present")
    def test_the_bar_is_read_again_when_one_is_missing(self):
        from PIL import Image
        from vision.omniparser import parse_fast_cached
        frame = Image.open(_FRAME).convert("RGB")
        self.assertEqual(_ducats_seen(parse_fast_cached(frame), frame), 201_730_253_877)


class TheJudge(unittest.TestCase):
    def test_points_nobody_paid_for_are_a_bad_reading(self):
        none_held = {"bronze": 0, "silver": 0, "gold": 0}
        j = judge(Reading(4, 112_017, none_held), Reading(2000, 201_630_453_877, drop=5.0))
        self.assertEqual(j.verdict, UNREADABLE)

    def test_read_right_it_is_a_success(self):
        none_held = {"bronze": 0, "silver": 0, "gold": 0}
        j = judge(Reading(4, 201_730_253_877, none_held), Reading(2000, 201_630_453_877, drop=5.0))
        self.assertEqual(j.verdict, SUCCESS, j.why)
        self.assertIn("ducats 1,996", j.why)


if __name__ == "__main__":
    unittest.main()
