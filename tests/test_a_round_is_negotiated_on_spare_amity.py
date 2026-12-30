"""When a barter round is negotiated (user, 2026-12-29): only at Friendly, only when the round gains
well over what it costs by itself (`NEGOTIATE_ABOVE`), and after a drop, plain rounds until the amity is back."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from brain.activities.village import NEGOTIATE_ABOVE, Barter, VillageActivity
from brain.dispatcher import FINISHED, ActivityResult, Dispatcher
from brain.village_context import BARTER_PANEL_READY, VILLAGE_TOP_MENU

_GOAL = Barter(good="Balas Ruby", village="Qashqai Village")
_STATE = SimpleNamespace(state="village", frame=None, port=None)


class _Village:
    """A panel that behaves: what is pressed decides what the next look shows."""

    def __init__(self, *, grade="Friendly", points=100_000, gain=9_438):
        self.grade, self.points, self.gain = grade, points, gain
        self.open, self.held, self.context = 7, 700, BARTER_PANEL_READY
        self.plain = self.bulk = 0
        self.activity = VillageActivity(
            context_fn=lambda s: self.context, read_panel_fn=self.panel, commit_fn=self.commit,
            open_rounds_fn=lambda: self.open, recipe_fn=lambda g: {}, overflow_fn=lambda: 0,
            saw_fn=dict)
        self.activity._bulk_button = lambda: SimpleNamespace(label="Bulk Exch.")
        self.activity._frame = lambda: None

    def panel(self):
        return SimpleNamespace(
            amity_grade=self.grade, amity_points=(self.points, 100_000), selected_good="Balas Ruby",
            good="Balas Ruby", total_amity_change=self.gain, rounds_remaining=self.open,
            output_quantity=400, materials=[SimpleNamespace(label="Jewelry", have=self.held, need=100)])

    def commit(self, before_state=None):
        self.plain += 1
        self.play(self.gain)
        return {"ok": True}

    def play(self, amity):
        self.open, self.held = self.open - 1, self.held - 100
        self.points = min(100_000, self.points + amity)

    def step(self):
        with patch("actions.ui.tap_element", side_effect=self._pressed):
            return self.activity.work(_GOAL, _STATE)

    def _pressed(self, el, **k):
        self.bulk += 1
        return True


class TestWhenARoundIsNegotiated(unittest.TestCase):

    def test_at_friendly_with_a_large_gain(self):
        v = _Village()
        v.step()
        self.assertEqual((v.bulk, v.plain), (1, 0))
        self.assertIn("sure from 91,500", v.activity.work_in_hand.need)

    def test_not_below_friendly_and_not_on_a_small_gain(self):
        for kw in (dict(grade="Trusting", points=84_000), dict(gain=4_616),
                   dict(gain=NEGOTIATE_ABOVE), dict(gain=None)):
            v = _Village(**kw)
            if kw.get("gain", 1) is None:
                v.play = lambda amity: None
            v.step()
            self.assertEqual((v.bulk, v.plain), (0, 1), kw)

    def test_after_a_drop_a_plain_round_and_then_again(self):
        v = _Village()
        v.step()
        v.play(-6_000)                                  # the dialogs were answered: 94,000 left
        work = v.activity.work_in_hand
        v.step()
        self.assertTrue(work.done)
        self.assertEqual((v.bulk, v.plain), (1, 1))     # back to 100,000 by the plain round
        v.step()
        self.assertEqual((v.bulk, v.plain), (2, 1))

    def test_no_drop_negotiates_the_next_round_too(self):
        v = _Village()
        v.step()
        v.play(0)
        v.step()
        self.assertEqual((v.bulk, v.plain), (2, 0))

    def test_when_no_round_was_played_the_rest_are_plain(self):
        v = _Village()
        v.step()
        work = v.activity.work_in_hand
        v.step()
        v.step()
        self.assertFalse(work.done)
        self.assertEqual((v.bulk, v.plain), (1, 2))

    def test_the_round_is_counted_when_the_strip_starts_again_at_midnight(self):
        v = _Village()
        v.step()
        v.play(0)
        v.open, work = 7, v.activity.work_in_hand
        v.step()
        self.assertTrue(work.done)

    def test_goods_waiting_for_room_mean_the_round_is_played(self):
        """2026-12-30: still in hand, the learner answered the discard notice with Cancel, for ever."""
        v = _Village()
        v.step()
        work = v.activity.work_in_hand
        v.activity._jettison = lambda pending: None
        v.activity._on_overflow(_GOAL)
        self.assertTrue(work.done)
        self.assertIsNone(v.activity.work_in_hand)
        self.assertEqual(v.activity._committed, 1)
        v.play(-500)                    # the negotiation cost amity, so a plain round comes next
        v.step()
        self.assertEqual((v.bulk, v.plain), (1, 1))


class TestTheDialogGoesToTheLearner(unittest.TestCase):

    def _dispatcher(self, activity, learner, dialog):
        return Dispatcher(perceive=lambda: _STATE, activities={"village": activity},
                          next_goal=lambda r, s: _GOAL, to_intent=lambda g, s: None,
                          dispatch=lambda i: None, dialog=lambda s: dialog, work_dialogs=learner)

    def _dialog(self):
        return SimpleNamespace(
            kind=lambda: "confirmation", actions=[SimpleNamespace(label="OK", bbox=(0, 0, 10, 10))],
            body_text=("Something new",), title_bar=None, close_button=(100, 100, 120, 120),
            bbox=None, anchors_fired=("actions",))

    def test_a_dialog_of_our_work_is_never_given_the_default_ok(self):
        v = _Village()
        v.step()
        learner = MagicMock()
        learner.step.return_value = "pressed a button"
        d = self._dispatcher(v.activity, learner, self._dialog())
        d.goal = _GOAL
        with patch("actions.ui.tap_at") as tapped:
            self.assertEqual(d.step()["did"], "pressed a button")
            tapped.assert_not_called()
            learner.step.return_value = None          # nothing safe to press: its X, not its OK
            d.step()
        self.assertEqual(tapped.call_args.args[:2], (110, 110))
        self.assertTrue(v.activity.work_in_hand.given_up)

    def test_the_last_round_closes_the_panel_and_the_dark_menu_is_not_a_dialog(self):
        v, learner = _Village(), MagicMock()
        v.open = 1
        v.step()
        v.context, work = VILLAGE_TOP_MENU, v.activity.work_in_hand
        v.activity._open_panel = lambda *a: "unavailable"
        v.activity._done = lambda goal, why, **k: ActivityResult(FINISHED, {}, detail=why)
        d = self._dispatcher(v.activity, learner, None)
        d.goal, d._dimmed = _GOAL, lambda s: True
        d.step()
        learner.step.assert_not_called()
        self.assertTrue(work.done)

    def test_without_work_in_hand_the_default_is_as_it_was(self):
        v, learner = _Village(), MagicMock()
        d = self._dispatcher(v.activity, learner, self._dialog())
        d.goal = _GOAL
        with patch("actions.ui.tap_at") as tapped:
            d.step()
        learner.step.assert_not_called()
        self.assertEqual(tapped.call_args.args[:2], (5, 5))


if __name__ == "__main__":
    unittest.main()
