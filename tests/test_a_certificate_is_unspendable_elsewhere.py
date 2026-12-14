"""The investment payment rule: reach the target, keep the ducats.

Every currency buys points at the same rate, so preferring certificates is NOT a discount —
it is refusing to spend the one currency that has other uses. These pin that, and the
remainder case that the obvious greedy gets wrong.
"""
import unittest

from brain.investment import (DEFAULT_TARGET, DUCATS_PER_POINT, DUCAT_RESERVE,
                              Payment, plan_payment)


# These pin the rule on the 2,000 target they were written at; the target is now 1,000 and
# the ducat floor 10 billion (user, 2026-12-10). Both are passed explicitly where it matters.
T = 2_000
RICH = 50_000_000_000          # well above the 10-billion floor


class TestPaymentPlan(unittest.TestCase):

    def test_a_red_port_is_cleared_by_one_silver(self):
        """The common case: 43 points, target 2,000. A silver covers it and costs no ducats.

        It is also the case a no-overshoot greedy FAILS — 1,957 is less than a silver, so a
        rule that refuses to overshoot takes no certificate and spends 97.85M instead.
        """
        p = plan_payment(43, {"silver": 5, "bronze": 0}, ducats=5_000_000_000)
        self.assertEqual(p.certificates, {"silver": 1})
        self.assertEqual(p.ducats, 0)
        self.assertTrue(p.reaches_target)

    def test_bronze_is_preferred_when_it_can_do_the_whole_job(self):
        """200 bronze is 4,000 points — enough, and it saves the silver for another port."""
        p = plan_payment(43, {"silver": 5, "bronze": 200}, ducats=RICH, target=T)
        self.assertEqual(p.certificates, {"bronze": 98})     # 97 exact + 1 for the remainder
        self.assertNotIn("silver", p.certificates)
        self.assertEqual(p.ducats, 0)

    def test_without_certificates_it_pays_the_exact_ducats(self):
        p = plan_payment(43, {}, ducats=RICH, target=T)
        self.assertEqual(p.certificates, {})
        self.assertEqual(p.ducats, 1_957 * DUCATS_PER_POINT)
        self.assertTrue(p.reaches_target)

    def test_the_reserve_is_never_broken_into(self):
        """Ten billion is kept for running the fleet. What is above it is all that may be spent."""
        ducats = DUCAT_RESERVE + 10_000_000          # 200 points' worth above the reserve
        p = plan_payment(0, {}, ducats=ducats)
        self.assertEqual(p.ducats, 10_000_000)
        self.assertEqual(p.points, 200)
        self.assertEqual(p.shortfall, DEFAULT_TARGET - 200)
        self.assertFalse(p.reaches_target)

    def test_a_fleet_at_the_reserve_spends_nothing(self):
        p = plan_payment(0, {}, ducats=DUCAT_RESERVE)
        self.assertTrue(p.is_empty)
        self.assertEqual(p.shortfall, DEFAULT_TARGET)

    def test_gold_is_ten_ports_worth_and_is_not_spent_on_one(self):
        p = plan_payment(43, {"gold": 3}, ducats=DUCAT_RESERVE, target=T)
        self.assertEqual(p.certificates, {})
        self.assertEqual(p.shortfall, 1_957)

    def test_gold_is_spent_when_the_board_makes_it_right(self):
        p = plan_payment(43, {"gold": 3}, ducats=DUCAT_RESERVE, allow_gold=True)
        self.assertEqual(p.certificates, {"gold": 1})
        self.assertTrue(p.reaches_target)

    def test_a_port_already_at_target_is_not_work(self):
        self.assertTrue(plan_payment(2_000, {"silver": 5}, ducats=5_000_000_000).is_empty)
        self.assertTrue(plan_payment(39_954, {"silver": 5}, ducats=5_000_000_000).is_empty)

    def test_certificates_cover_first_and_ducats_only_finish(self):
        """One silver plus ducats for what it leaves, never ducats for the whole."""
        p = plan_payment(0, {"silver": 1}, ducats=RICH, target=3_000)
        self.assertEqual(p.certificates, {"silver": 1})
        self.assertEqual(p.ducats, 1_000 * DUCATS_PER_POINT)
        self.assertTrue(p.reaches_target)

    def test_part_of_a_point_buys_nothing(self):
        """Ducats are spent in whole points — 50,000 each — never a remainder that buys 0."""
        ducats = DUCAT_RESERVE + 70_000             # one point and a bit
        p = plan_payment(0, {}, ducats=ducats)
        self.assertEqual(p.ducats, DUCATS_PER_POINT)
        self.assertEqual(p.points, 1)


def test_a_deed_the_bigger_one_made_needless_is_kept():
    """Massawa, live 2026-12-13: 537 held, the last 50 bronze AND a silver were paid."""
    from brain.investment import plan_payment
    plan = plan_payment(537, {"bronze": 50, "silver": 9, "gold": 3}, 202_000_000_000)
    assert (plan.certificates, plan.ducats, plan.shortfall) == ({"silver": 1}, 0, 0)


def test_only_the_needless_ones_are_kept():
    """3,900 short: a silver, all 50 bronze, and still 900 to go. The second silver makes the
    bronze needless and not the first silver."""
    from brain.investment import plan_payment
    plan = plan_payment(100, {"bronze": 50, "silver": 9}, 0, target=4000)
    assert plan.certificates == {"silver": 2}


if __name__ == "__main__":
    unittest.main()
