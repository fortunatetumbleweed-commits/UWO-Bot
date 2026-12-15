"""A port is only done when it holds the points AND is not falling faster than 5% a week.

User, 2026-12-12: a port invested in within the past two weeks loses 5% at the weekly
calculation; one that was not loses 7%, then 10%, 15%, 20%. The message at the foot of the
Invest page says which. Any investment resets it — the 2026-12-09 recording reads
`70 points(7%)` before one silver letter and `150 points(5%)` after.
"""
from __future__ import annotations

import types
import unittest
from pathlib import Path
from unittest.mock import patch

from brain.activities import bureau
from brain.activities.bureau import BureauActivity, Invest
from brain.dispatcher import FINISHED, UNREAD
from brain.invest_leg import BLOCKED, DONE, OPEN_DIALOG, UNREADABLE as LOOK_AGAIN, next_step
from brain.investment import (NOTHING_SPENT, RULE_BROKEN, SHORT, SUCCESS, UNREADABLE, Reading,
                              judge, plan_payment, points_to_aim_for)
from vision.region_detectors.invest_dialog import read_weekly_drop

_SESSIONS = Path(__file__).resolve().parents[1] / "data/learn/investment/sessions"
RICH = 200_000_000_000


def _line(label, y=909, x=479):
    return types.SimpleNamespace(label=label, x1=x, y1=y, x2=x + 1190, y2=y + 41)


class TheMessageIsRead(unittest.TestCase):
    LAPSED = ("With no investment records for the past 2 weeks, Investment points will fall by "
              "{} after")

    def test_both_wordings(self):
        self.assertEqual(read_weekly_drop([_line(self.LAPSED.format("70 points(7%)"))], 1_000), 7)
        self.assertEqual(read_weekly_drop(
            [_line("Investment points will fall by 2,551 points(5%) after calculations.")],
            51_004), 5)

    def test_a_percent_that_lost_a_digit_is_not_reported(self):
        """15% of 1,000 is 150 points: `150 points(5%)` is a misread, not a healthy port."""
        self.assertIsNone(read_weekly_drop([_line(self.LAPSED.format("150 points(5%)"))], 1_000))

    def test_a_misread_last_letter_does_not_lose_the_figures(self):
        """Edinburgh, 2026-12-15: `points(5%)` came back as `point: (5%)` every time."""
        self.assertEqual(read_weekly_drop(
            [_line("Investment points will fall by 100 point: (5%) after calculations:")],
            2_000), 5)

    def test_a_percent_pushed_onto_the_next_line(self):
        els = [_line("With no investment records for the past 2 weeks, Investment points will "
                     "fall by 10,000"), _line("points(10%) after calculations.", y=942)]
        self.assertEqual(read_weekly_drop(els, 100_000), 10)

    def test_no_message_or_no_holding_is_no_reading(self):
        self.assertIsNone(read_weekly_drop([_line("Until Calculations 3d left")], 1_000))
        self.assertIsNone(read_weekly_drop([_line(self.LAPSED.format("70 points(7%)"))], None))


class WhatToAimFor(unittest.TestCase):
    def test_short_of_target_the_target_whatever_the_drop(self):
        for drop in (None, 5, 20):
            self.assertEqual(points_to_aim_for(1_000, 2_000, drop), 2_000)

    def test_at_target_and_falling_fast_one_more_point(self):
        self.assertEqual(points_to_aim_for(9_000, 2_000, 7), 9_001)
        self.assertEqual(points_to_aim_for(9_000, 2_000, 5), 2_000)
        self.assertIsNone(points_to_aim_for(9_000, 2_000, None))

    def test_that_point_is_paid_with_the_smallest_deed_else_the_least_ducats(self):
        p = plan_payment(9_000, {"bronze": 4, "silver": 2}, ducats=RICH, target=9_001)
        self.assertEqual((p.certificates, p.ducats), ({"bronze": 1}, 0))
        self.assertEqual(plan_payment(9_000, {}, ducats=RICH, target=9_001).ducats, 50_000)


class TheLegNeedsBothHalves(unittest.TestCase):
    def _step(self, held, target, drop):
        return next_step(held=held, target=target, drop=drop, deeds_known=False,
                         payment=plan_payment(held, {}, ducats=RICH, target=target)).action

    def test_done_only_when_the_drop_is_read_and_small(self):
        self.assertEqual(self._step(2_500, 2_000, 5), DONE)
        self.assertEqual(self._step(2_500, 2_000, None), LOOK_AGAIN)

    def test_falling_fast_opens_the_dialog(self):
        self.assertEqual(self._step(2_500, 2_501, 7), OPEN_DIALOG)

    def test_a_drop_that_did_not_move_is_not_paid_for_twice(self):
        self.assertEqual(self._step(2_520, 2_501, 7), BLOCKED)


class TheAimIsSettledOnce(unittest.TestCase):
    def _step(self, act, held, drop):
        frame = types.SimpleNamespace(width=2400, height=1080, size=(2400, 1080))
        with patch.object(bureau, "parse_fast_cached", return_value=[]), \
                patch.object(bureau, "detect_overlay",
                             return_value=types.SimpleNamespace(kind="none", bbox=None)), \
                patch.object(bureau, "_front_card", return_value=None), \
                patch("actions.market_actions.detect_keypad_grid", return_value={}), \
                patch.object(bureau, "read_point_goal", return_value=(held, 500)), \
                patch.object(bureau, "read_weekly_drop", return_value=drop), \
                patch.object(bureau, "_ducats_seen", return_value=RICH), \
                patch.object(bureau, "_category_button", return_value=None):
            return act.work(Invest(2_000), types.SimpleNamespace(state="sub_menu:invest",
                                                                 frame=frame)).status

    def test_one_more_point_then_never_another(self):
        act = BureauActivity()
        self._step(act, 2_500, 7)
        self.assertEqual((act._s["aim"], act._s["need"]), (2_501, 1))
        self.assertEqual(self._step(act, 2_520, 7), BLOCKED)
        self.assertEqual(act._s["aim"], 2_501)

    def test_an_unread_drop_settles_nothing_and_spends_nothing(self):
        act = BureauActivity()
        self.assertEqual(self._step(act, 2_500, None), UNREAD)
        self.assertNotIn("aim", act._s)
        self.assertNotIn("before", act._s)
        self.assertEqual(self._step(act, 2_500, 5), FINISHED)


class TheRunIsJudgedOnBoth(unittest.TestCase):
    def test_one_bronze_that_resets_the_drop_is_success(self):
        j = judge(Reading(2_500, RICH, {"bronze": 4}, 7), Reading(2_520, RICH, None, 5))
        self.assertEqual(j.verdict, SUCCESS, j.why)

    def test_points_without_the_drop_is_not_success(self):
        before = Reading(2_500, RICH, {"bronze": 4}, 7)
        self.assertEqual(judge(before, Reading(2_500, RICH, None, 7)).verdict, NOTHING_SPENT)
        self.assertEqual(judge(before, Reading(2_520, RICH, None, 7)).verdict, SHORT)
        self.assertEqual(judge(before, Reading(2_520, RICH)).verdict, UNREADABLE)

    def test_ducats_for_the_one_point_while_deeds_were_held_breaks_the_rule(self):
        j = judge(Reading(2_500, RICH, {"bronze": 4}, 7), Reading(2_501, RICH - 50_000, None, 5))
        self.assertEqual(j.verdict, RULE_BROKEN)


@unittest.skipUnless((_SESSIONS / "deed_only/frame_0003.png").exists(), "recording not on disk")
class OnTheRecordedFrames(unittest.TestCase):
    def test_seven_before_the_deed_five_after(self):
        from PIL import Image
        from vision.omniparser import parse_fast_cached
        from vision.region_detectors.invest_dialog import read_point_goal
        got = []
        for name in ("deed_only/frame_0003.png", "deed_only/frame_0012.png",
                     "invest/frame_0003.png"):
            els = list(parse_fast_cached(Image.open(_SESSIONS / name).convert("RGB")))
            held, _ = read_point_goal(els)
            got.append((held, read_weekly_drop(els, held)))
        self.assertEqual(got, [(1_000, 7), (3_000, 5), (9_002, 5)])


if __name__ == "__main__":
    unittest.main()
