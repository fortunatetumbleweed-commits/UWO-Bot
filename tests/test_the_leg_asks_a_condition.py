"""One port's investment as a condition, not a sequence.

Every tick asks the same three questions against the world as it is, so a dialog that was
already open, a row that did not take, or a tap that was swallowed all need no recovery path.

The case that shapes the gate: the dialog opens PRE-FILLED with the Regular Investment
minimum — 50,000 ducats, one point — which the plan never asked for. A gate demanding the
readback EQUAL the plan would refuse every commit forever over one point worth 50,000 out of
a 98-billion balance. So the gate asks whether the TARGET is reached, bounded above so a
mis-typed amount is still caught.
"""
from __future__ import annotations

import unittest
from dataclasses import dataclass, field
from typing import Dict, Optional

from brain.invest_leg import (BLOCKED, COMMIT, DONE, OPEN_DIALOG, SET_AMOUNT,
                              MAX_OVERSHOOT, next_step)
from brain.investment import plan_payment


@dataclass
class FakeRow:
    entered: Optional[int]
    available: Optional[int]


@dataclass
class FakeDialog:
    points: Optional[int] = None
    rows: Dict[str, FakeRow] = field(default_factory=dict)

    def row(self, name):
        for k, v in self.rows.items():
            if k.lower().startswith(name.strip().lower()):
                return v
        return None


def _dialog(bronze_entered=0, bronze_available=1651, points=1):
    return FakeDialog(points=points,
                      rows={"Bronze Share Certificate": FakeRow(bronze_entered, bronze_available),
                            "Silver Share Certificate": FakeRow(0, 0),
                            "Gold Share Certificate": FakeRow(0, 8)})


INV = {"bronze": 1651, "silver": 0, "gold": 8}
DUCATS = 98_461_681_565


def _plan(held):
    return plan_payment(held, INV, ducats=DUCATS)


class TestTheLeg(unittest.TestCase):

    def test_a_port_at_target_is_done(self):
        s = next_step(held=2_005, payment=_plan(2_005))
        self.assertEqual(s.action, DONE)

    def test_a_red_port_with_no_dialog_opens_one(self):
        s = next_step(held=86, payment=_plan(86))
        self.assertEqual(s.action, OPEN_DIALOG)

    def test_it_types_the_planned_certificate_count(self):
        """Kilwa at 86 needs 1,914 — 96 bronze at 20 points each."""
        plan = _plan(86)
        self.assertEqual(plan.certificates, {"bronze": 96})
        s = next_step(held=86, payment=plan, need=1_914,
                      dialog=_dialog(bronze_entered=0))
        self.assertEqual((s.action, s.row, s.amount),
                         (SET_AMOUNT, "Bronze Share Certificate", 96))

    def test_a_row_already_set_is_not_typed_again(self):
        """The screen is re-read every tick, so a set row must not loop."""
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=96, points=1_921))
        self.assertEqual(s.action, COMMIT)

    def test_the_pre_filled_minimum_does_not_block_the_commit(self):
        """1,920 planned + 1 from the pre-filled 50,000 = 1,921. An equality gate would
        refuse this forever; a condition accepts it."""
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=96, points=1_921))
        self.assertEqual(s.action, COMMIT)
        self.assertEqual(s.expect, 1_921)

    def test_a_mis_typed_row_is_retyped_rather_than_refused(self):
        """96 typed as 9,600. The row comparison catches it BEFORE the gate and simply
        chooses that row again — the screen is re-read every tick, so a bad entry costs one
        tick rather than the leg. Nothing has been committed at this point."""
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=9_600))
        self.assertEqual((s.action, s.amount), (SET_AMOUNT, 96))

    def test_a_wrong_denomination_model_is_refused(self):
        """What the overshoot bound actually guards. Every row matches the plan, yet the
        game says they buy 192,000 — so our model of what a certificate is worth is wrong,
        and the plan cannot be trusted to have sized anything. Refuse."""
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=96, points=192_000))
        self.assertEqual(s.action, BLOCKED)
        self.assertIn("overshoot", s.why)

    def test_a_commit_that_falls_short_is_refused(self):
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=96, points=400))
        self.assertEqual(s.action, BLOCKED)
        self.assertIn("short", s.why)

    def test_an_unread_total_refuses_rather_than_committing(self):
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=96, points=None))
        self.assertEqual(s.action, BLOCKED)

    def test_the_need_must_have_been_measured_before_the_dialog_opened(self):
        """The dialog is drawn OVER the panel holding the port's points, so `held` is not
        readable from here. Arriving in the dialog phase without a need is a refusal, never
        an assumption about how much to buy."""
        s = next_step(held=None, payment=_plan(86), dialog=_dialog(bronze_entered=96))
        self.assertEqual(s.action, BLOCKED)
        self.assertIn("not measured", s.why)

    def test_the_dialog_phase_needs_no_holding(self):
        """With the need in hand, the covered panel costs nothing."""
        s = next_step(held=None, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=96, points=1_921))
        self.assertEqual(s.action, COMMIT)

    def test_an_unread_holding_refuses(self):
        """A wrong `held` sizes the payment wrongly, and the payment is irreversible."""
        s = next_step(held=None, payment=_plan(86))
        self.assertEqual(s.action, BLOCKED)
        self.assertIn("cannot read", s.why)

    def test_the_dialog_is_believed_over_the_plan_about_what_is_available(self):
        """The plan was sized from an inventory read elsewhere. If the dialog itself offers
        fewer, the dialog wins — it is the authority on its own rows."""
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=0, bronze_available=10))
        self.assertEqual(s.action, BLOCKED)
        self.assertIn("offers 10", s.why)

    def test_nothing_to_pay_with_is_a_refusal_not_a_loop(self):
        s = next_step(held=86, payment=plan_payment(86, {}, ducats=0))
        self.assertEqual(s.action, BLOCKED)

    def test_the_overshoot_bound_is_one_targets_worth(self):
        need = 2_000 - 86
        ok = next_step(held=86, payment=_plan(86), need=1_914,
                       dialog=_dialog(bronze_entered=96, points=need + MAX_OVERSHOOT))
        self.assertEqual(ok.action, COMMIT)
        bad = next_step(held=86, payment=_plan(86), need=1_914,
                        dialog=_dialog(bronze_entered=96, points=need + MAX_OVERSHOOT + 1))
        self.assertEqual(bad.action, BLOCKED)


if __name__ == "__main__":
    unittest.main()
