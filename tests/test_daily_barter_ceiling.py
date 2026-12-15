"""Plan against the DAY'S barter ceiling, not the total shown on arrival.

The Base tab's 'Daily Barter Progress N/M' is a snapshot at the CURRENT amity grade, and
amity climbs while you barter. Live at San Village 2026-08-24: the tab read 0/5 at Neutral
while the Amity Effect panel already promised "Increase Barter Count by 2", and over one
session amity went Neutral → Favorable → Trusting. Each grade opens more rounds.

A plan built on the arrival total therefore under-provisions the gather, and the fleet sails
away with rounds it was entitled to still unused. What actually stops the bartering is the
day's rounds being spent, or the materials running out — both re-checked at the panel every
round (user, 2026-08-24).
"""

from __future__ import annotations

import unittest

from actions.village_check import VillageCheck
from brain.barter_quantity import MAX_DAILY_BARTER_ROUNDS


def _check(used, total, grade=None):
    return VillageCheck(village="San Village", barters_used=used, barters_total=total,
                        amity_grade=grade)


class PlanForTheCeiling(unittest.TestCase):

    def test_AT_FRIENDLY_THE_VILLAGES_OWN_TOTAL_IS_THE_LIMIT(self):
        """Svear, 2026-12-14: 0/6 at Friendly, gathered for seven (user: *"the max is 6 not
        7 ... when Amity is friendly, the locked spots can no longer be unlocked"*)."""
        self.assertEqual(_check(0, 6, "Friendly").rounds_remaining, 6)
        self.assertEqual(_check(4, 6, "Friendly").rounds_remaining, 2)
        self.assertEqual(_check(0, 7, "Friendly").rounds_remaining, 7)

    def test_below_friendly_amity_may_still_open_two(self):
        """Svear, 2026-12-13: 0/4 at Neutral, and six were played."""
        self.assertEqual(_check(0, 4, "Neutral").rounds_remaining, 6)
        self.assertEqual(_check(0, 4, "Favorable").rounds_remaining, 6)
        self.assertEqual(_check(0, 5, "Trusting").rounds_remaining, 6)

    def test_the_nation_policy_and_the_season_pass_are_already_in_the_total(self):
        """One round each (user, 2026-12-14): 7 with the policy, 8 with both."""
        self.assertEqual(_check(0, 5, "Neutral").rounds_remaining, 7)
        self.assertEqual(_check(0, 6, "Neutral").rounds_remaining, 8)
        self.assertEqual(_check(0, 7, "Trusting").rounds_remaining, 8)
        self.assertEqual(_check(0, 8, "Friendly").rounds_remaining, 8)

    def test_favorable_is_a_grade_the_base_tab_can_show(self):
        import types
        from actions.village_check import parse_base_tab
        out = parse_base_tab([types.SimpleNamespace(label="Favorable", x1=1989, y1=313)])
        self.assertEqual(out["amity_grade"], "Favorable")

    def test_the_task_runner_answers_the_same(self):
        from brain.barter_runner import BarterTaskRunner
        runner = BarterTaskRunner(village="Svear Village", good="Holiday Cookie")
        runner.base = {"barters_used": 0, "barters_total": 6, "amity_grade": "Friendly"}
        self.assertEqual(runner.rounds_remaining, 6)

    def test_the_live_case_plans_for_seven_not_five(self):
        """0/5 shown at Neutral — the day allows 7 once amity rises."""
        self.assertEqual(_check(0, 5).rounds_remaining, 7)

    def test_rounds_already_spent_are_still_subtracted(self):
        """The ceiling raises the total; it does not forgive rounds already used."""
        self.assertEqual(_check(3, 7).rounds_remaining, 4)
        self.assertEqual(_check(2, 5).rounds_remaining, 5)

    def test_a_used_up_day_is_zero(self):
        """THE check that matters: do not sail for rounds that no longer exist."""
        self.assertEqual(_check(7, 7).rounds_remaining, 0)
        self.assertEqual(_check(9, 7).rounds_remaining, 0)

    def test_a_total_above_the_ceiling_is_believed(self):
        """A village (or a future buff) offering more than 7 is not clamped down to it."""
        self.assertEqual(_check(0, 9).rounds_remaining, 9)

    def test_unreadable_stays_unknown(self):
        """Never invent an allowance — unknown must stay unknown."""
        self.assertIsNone(_check(None, 7).rounds_remaining)
        self.assertIsNone(_check(0, None).rounds_remaining)

    def test_the_ceiling_is_seven(self):
        self.assertEqual(MAX_DAILY_BARTER_ROUNDS, 7)


if __name__ == "__main__":
    unittest.main()
