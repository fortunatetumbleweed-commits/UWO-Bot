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
    total_after: Optional[int] = None
    rows: Dict[str, FakeRow] = field(default_factory=dict)

    def row(self, name):
        for k, v in self.rows.items():
            if k.lower().startswith(name.strip().lower()):
                return v
        return None


def _dialog(bronze_entered=0, bronze_available=1651, total_after=87):
    return FakeDialog(total_after=total_after,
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
                      dialog=_dialog(bronze_entered=96, total_after=2_006))
        self.assertEqual(s.action, COMMIT)

    def test_the_pre_filled_minimum_does_not_block_the_commit(self):
        """87 + 1,920 planned + 1 from the pre-filled 50,000 = 2,008-ish. An equality gate
        against the plan would refuse this forever over one point worth 50,000 ducats; a
        condition on the RESULTING TOTAL accepts it."""
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=96, total_after=2_006))
        self.assertEqual(s.action, COMMIT)
        self.assertEqual(s.expect, 2_006)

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
                      dialog=_dialog(bronze_entered=96, total_after=192_000))
        self.assertEqual(s.action, BLOCKED)
        self.assertIn("overshoot", s.why)

    def test_a_commit_that_falls_short_is_refused(self):
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=96, total_after=400))
        self.assertEqual(s.action, BLOCKED)
        self.assertIn("only reach", s.why)

    def test_an_unread_total_is_a_failed_look_not_a_refusal(self):
        """A refusal and a failed look are not the same answer. BLOCKED means the world said
        no and the leg should stop; UNREADABLE means the figure is on the screen and this
        parse did not return it. Live 2026-10-07 OmniParser emitted `Investment Point` and
        `Total Investment` either side of the number and not the number itself, having
        returned it minutes earlier — stopping there would have been wrong."""
        from brain.invest_leg import UNREADABLE
        s = next_step(held=86, payment=_plan(86), need=1_914,
                      dialog=_dialog(bronze_entered=96, total_after=None))
        self.assertEqual(s.action, UNREADABLE)
        self.assertNotEqual(s.action, BLOCKED)

    def test_the_dialog_phase_needs_no_holding(self):
        """The dialog states the RESULTING TOTAL, so the covered panel costs nothing."""
        s = next_step(held=None, payment=_plan(86),
                      dialog=_dialog(bronze_entered=96, total_after=2_006))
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
                       dialog=_dialog(bronze_entered=96, total_after=2_000 + MAX_OVERSHOOT))
        self.assertEqual(ok.action, COMMIT)
        bad = next_step(held=86, payment=_plan(86), need=1_914,
                        dialog=_dialog(bronze_entered=96, total_after=2_000 + MAX_OVERSHOOT + 1))
        self.assertEqual(bad.action, BLOCKED)


if __name__ == "__main__":
    unittest.main()


class TestTheActionIsHeldToItsPromise(unittest.TestCase):
    """Guiding Principle #9. Re-perceiving is not verifying.

    This loop already perceived every tick and assumed nothing, and that was not enough:
    live 2026-10-07 a Back meant to close the dialog took the game to the Android launcher,
    and the next tick reported `cannot read what this port holds` — true, and about the
    wrong thing. Nothing asked what the action had promised.
    """

    def test_a_failure_that_moves_the_world_is_caught(self):
        """THE CASE THAT PROMPTED THIS. Both existing guards are negative — `_in_flight` and
        the stall detector only notice that NOTHING changed — so an action that changed a
        great deal was invisible to both."""
        from brain.invest_leg import CLOSE_DIALOG, LOST, Seen, Step, verify
        v, why = verify(Step(CLOSE_DIALOG), Seen(in_game=False, modal=False))
        self.assertEqual(v, LOST)
        self.assertIn("not in front", why)

    def test_a_swallowed_tap_is_not_a_loss(self):
        """The pair that matters. A dropped tap wants the SAME action again; a LOST wants
        anything but, because repeating a Back that left the game presses Back on a
        launcher."""
        from brain.invest_leg import NO_CHANGE, OPEN_DIALOG, Seen, Step, verify
        v, _ = verify(Step(OPEN_DIALOG), Seen(in_game=True, modal=False))
        self.assertEqual(v, NO_CHANGE)

    def test_the_dialog_opening_is_what_open_dialog_promised(self):
        from brain.invest_leg import LANDED, OPEN_DIALOG, Seen, Step, verify
        v, _ = verify(Step(OPEN_DIALOG), Seen(modal=True, dialog=_dialog()))
        self.assertEqual(v, LANDED)

    def test_some_other_modal_is_elsewhere_not_a_retry(self):
        """A popup arrived instead. Tapping again would tap through it."""
        from brain.invest_leg import ELSEWHERE, OPEN_DIALOG, Seen, Step, verify
        v, _ = verify(Step(OPEN_DIALOG), Seen(modal=True, dialog=None))
        self.assertEqual(v, ELSEWHERE)

    def test_typing_promises_the_row_reads_the_amount(self):
        from brain.invest_leg import LANDED, NO_CHANGE, SET_AMOUNT, Seen, Step, verify
        step = Step(SET_AMOUNT, row="Bronze Share Certificate", amount=96)
        ok, _ = verify(step, Seen(modal=True, dialog=_dialog(bronze_entered=96)))
        self.assertEqual(ok, LANDED)
        bad, why = verify(step, Seen(modal=True, dialog=_dialog(bronze_entered=9)))
        self.assertEqual(bad, NO_CHANGE)
        self.assertIn("wanted 96", why)

    def test_the_commits_promise_is_the_goal_and_waits_for_a_readable_screen(self):
        """The one action whose effect IS the goal, so it is checked from a screen where the
        holding is readable — never from inside the dialog, which covers that panel."""
        from brain.invest_leg import COMMIT, LANDED, NO_CHANGE, Seen, Step, verify
        pending, _ = verify(Step(COMMIT), Seen(modal=True, held=None))
        self.assertEqual(pending, NO_CHANGE)
        done, _ = verify(Step(COMMIT), Seen(modal=False, held=2_006))
        self.assertEqual(done, LANDED)
        short, _ = verify(Step(COMMIT), Seen(modal=False, held=87))
        self.assertEqual(short, NO_CHANGE)
