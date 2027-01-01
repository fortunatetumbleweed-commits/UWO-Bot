"""A dialog the bot opened as part of its work is learned like any other screen: Claude chooses, the
bot refuses what may not be spent, and the steps are kept only when the work got done."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from brain import work_dialogs as wd
from brain.unknown_screens import named
from vision.omniparser import DetectedElement

_STATE = SimpleNamespace(frame=object(), state="village")


def _el(label, x, y):
    return DetectedElement(label=label, element_type="button", x1=x - 50, y1=y - 20, x2=x + 50,
                           y2=y + 20)


_ONE = ([("Trade Talk", 500, 100), ("Uses Amity", 500, 200)],
        [_el("All tries", 400, 400), _el("Cancel", 200, 400)])
_TWO = ([("Reckoning", 500, 100), ("Final Amity", 500, 200)],
        [_el("Confirm", 400, 400), _el("Cancel", 200, 400)])


def _answer(control="C0", action="tap_control", uses_up="only_what_the_work_may_use", name="talk"):
    return {"name": name, "what_it_is": "a dialog", "signature": ["L0", "L1"], "action": action,
            "control_id": control, "control": f"the button {control}", "uses_up": uses_up,
            "why": "because"}


class _Case(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.pressed, self.screen, self.asked = [], _ONE, []
        for p in (patch.object(wd, "LEARNED_DIR", Path(self.dir.name)),
                  patch("actions.ui.tap_element",
                        side_effect=lambda el, **k: self.pressed.append(el.label) or True),
                  patch("actions.ui.settle"),
                  patch("brain.commit_actions.has_positive_background",
                        side_effect=lambda f, el: el.label in ("All tries", "Confirm"))):
            p.start()
            self.addCleanup(p.stop)

    def learner(self, *answers):
        left = list(answers)

        def ask(_frame, prompt):
            self.asked.append(prompt)
            return left.pop(0) if left else None
        return wd.WorkDialogs(ask_fn=ask, read_lines=lambda f: self.screen[0],
                              read_controls=lambda f: self.screen[1])

    def work(self):
        return wd.WorkInHand("do the thing", "do one thing, and stay Friendly", "amity")


class TestLearning(_Case):

    def _through(self, learner, work):
        for self.screen in (_ONE, _TWO):
            self.assertIsNotNone(learner.step(_STATE, work))

    def test_steps_that_did_the_work_are_repeated_without_asking(self):
        learner, work = self.learner(_answer(), _answer(name="reckoning")), self.work()
        self._through(learner, work)
        work.done = True
        learner.settle()
        self.assertEqual(self.pressed, ["All tries", "Confirm"])
        self.assertEqual(len(self.asked), 2)
        self.assertIn("stay Friendly", self.asked[0])

        again, work = self.learner(), self.work()
        self._through(again, work)
        self.assertEqual(self.pressed, ["All tries", "Confirm"] * 2)
        self.assertEqual(len(self.asked), 2)

    def test_a_button_known_by_its_price_is_found_at_another_price(self):
        self.screen = (_ONE[0], [_el("9116", 400, 400), _el("Cancel", 200, 400)])
        learner, work = self.learner(_answer()), self.work()
        learner.step(_STATE, work)
        work.done = True
        learner.settle()
        self.screen = (_ONE[0], [_el("8729", 400, 400), _el("Cancel", 200, 400)])
        self.learner().step(_STATE, self.work())
        self.assertEqual(self.pressed, ["9116", "8729"])

    def test_work_that_did_not_get_done_teaches_nothing(self):
        learner, work = self.learner(_answer(), _answer()), self.work()
        self._through(learner, work)
        work.done = False
        learner.settle()
        self.assertEqual(list(Path(self.dir.name).iterdir()), [])

    def test_a_tap_that_changed_nothing_is_repeated_once_and_then_asked_about(self):
        learner, work = self.learner(_answer(), _answer("C1", "back_out")), self.work()
        for _ in range(3):
            learner.step(_STATE, work)
        self.assertEqual(self.pressed, ["All tries", "All tries", "Cancel"])
        self.assertIn("changed nothing", self.asked[1])


class TestAControlSeenOnlyAsItsWords(_Case):
    """Live 2026-12-31: the "Yes." of a gift was see-through over a crewmate, and came back as text."""

    def setUp(self):
        super().setUp()
        self.screen = (_ONE[0] + [("Yes.", 500, 300)], [_el("Gifting", 800, 300)])

    def test_it_is_pressed_by_its_line_and_learned(self):
        learner, work = self.learner(_answer("L2")), self.work()
        learner.step(_STATE, work)
        work.done = True
        learner.settle()
        self.learner().step(_STATE, self.work())          # asks nobody
        self.assertEqual(self.pressed, ["Yes.", "Yes."])
        self.assertEqual(len(self.asked), 1)

    def test_an_id_that_is_neither_presses_nothing(self):
        self.assertIsNone(self.learner(_answer("L9")).step(_STATE, self.work()))
        self.assertEqual(self.pressed, [])

    def test_a_price_beside_the_words_still_refuses_it(self):
        from vision.region_detectors.canal_office import RED_GEM
        work = wd.WorkInHand("gift", "", "", paid_in="Friendship Token")
        with patch("vision.region_detectors.gifting.currency_in", return_value=RED_GEM) as looked:
            self.assertIsNone(self.learner(_answer("L2")).step(_STATE, work))
        self.assertEqual(looked.call_args[0][1], (350, 288, 650, 312))
        self.assertEqual(self.pressed, [])


class TestWhatIsRefused(_Case):

    def test_gems_and_ducats_are_not_spent_whatever_the_answer_says(self):
        for uses_up in ("red_gems", "blue_gems", "ducats", "something_else"):
            self.pressed.clear()
            work = self.work()
            self.learner(_answer(uses_up=uses_up)).step(_STATE, work)
            self.assertEqual(self.pressed, ["Cancel"], uses_up)
            self.assertTrue(work.given_up)

    def test_a_screen_that_speaks_of_red_gems_is_left(self):
        self.screen = (_ONE[0] + [("Uses 10 Red Gems", 500, 300)], _ONE[1])
        self.learner(_answer()).step(_STATE, self.work())
        self.assertEqual(self.pressed, ["Cancel"])

    def test_with_no_answer_it_leaves_and_never_presses_the_positive_button(self):
        learner, work = self.learner(), self.work()
        learner.step(_STATE, work)
        learner.step(_STATE, work)
        self.assertEqual(self.pressed, ["Cancel", "Cancel"])
        self.assertEqual(len(self.asked), 1)

    def test_with_no_safe_way_out_it_says_so(self):
        self.screen = (_ONE[0], _ONE[1][:1])
        self.assertIsNone(self.learner().step(_STATE, self.work()))


class TestAButtonTheParseCouldNotRead(unittest.TestCase):

    def test_it_is_called_by_the_text_inside_it(self):
        ok, x = _el("icon", 1200, 866), _el("icon", 1555, 198)
        self.assertEqual([e.label for e in named([ok, x], [("OK", 1201, 867)])], ["OK", "icon"])

    def test_two_lines_inside_name_nothing(self):
        card = _el("icon", 500, 500)
        self.assertEqual(named([card], [("a", 490, 495), ("b", 510, 505)])[0].label, "icon")


if __name__ == "__main__":
    unittest.main()
