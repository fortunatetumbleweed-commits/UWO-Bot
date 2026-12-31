"""The Gifting page at Apache Village, 2026-08-14: before the gift, at its question, and after.

No frame has a price in gems, so the two gems are cut from the bar at the top of the screen and put
in the place of the token. That checks what is refused, not how the game draws such a price."""
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from vision.region_detectors import gifting as g

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"
_MENU, _TOKEN, _ASKED, _AFTER = (_FRAMES / f"village_gifting_{n}.png"
                                 for n in ("menu", "token", "question", "friendly"))


def _page(path):
    from vision.omniparser import parse_fast_cached
    frame = Image.open(path).convert("RGB")
    return g.read_gifting_page(frame, list(parse_fast_cached(frame)))


def _with(gem):
    """The price bar, with the picture at `gem` of the top bar over the chest."""
    frame = Image.open(_TOKEN).convert("RGB")
    cut = np.asarray(frame.crop(gem)).astype(int)
    drawn = (np.abs(cut - cut[0, 0]).max(2) > 45)[..., None]
    ground = np.asarray(frame)[930, 1860]
    frame.paste(Image.fromarray(np.where(drawn, cut, ground).astype("uint8")), (1944, 906))
    return frame


@unittest.skipUnless(_TOKEN.exists(), "captured frames not present")
class TheGiftingPage(unittest.TestCase):

    def test_the_grade_is_the_villages_and_the_gift_takes_one_token(self):
        page = _page(_TOKEN)
        self.assertEqual((page.grade, page.points, page.blue_gems), ("Favorable", 73_485, 112_437))
        self.assertEqual([(x.paid_in, x.price) for x in page.gifts], [(g.TOKEN, 1)])
        self.assertGreater(page.gifts[0].button.cy, 850)

    def test_behind_its_question_it_is_not_the_page(self):
        self.assertIsNone(_page(_ASKED))

    def test_at_the_top_nothing_can_be_given(self):
        page = _page(_AFTER)
        self.assertEqual((page.grade, page.points, page.gifts), ("Friendly", 100_000, ()))

    def test_a_gem_is_known_by_its_colour_and_a_ducat_is_neither(self):
        bar = (1859, 901, 2101, 952)
        for at, kind in (((1896, 28, 1938, 70), g.BLUE_GEM), ((2092, 28, 2130, 70), g.RED_GEM)):
            self.assertEqual(g.currency_in(_with(at), bar), kind)
        from brain.work_dialogs import WorkDialogs, WorkInHand
        for paid_in in (g.TOKEN, g.BLUE_GEM):                 # a red gem on the button itself
            button = SimpleNamespace(label="Yes", x1=1850, y1=890, x2=2110, y2=962)
            self.assertFalse(WorkDialogs._payable(WorkInHand("", "", "", paid_in), button,
                                                  _with((2092, 28, 2130, 70))))
        self.assertNotIn(g.currency_in(_with((1600, 28, 1642, 70)), bar), (g.TOKEN, g.BLUE_GEM))

    def test_from_the_villages_menu_to_friendly_through_the_dispatcher(self):
        """The four screens in the order the taps bring them up. Only Claude's answer is made up."""
        import tempfile
        from unittest.mock import patch

        from brain import work_dialogs as wd
        from brain.activities.gifting import AmityAtLeast
        from brain.dispatcher import FINISHED, Dispatcher
        from brain.run_goal import default_activities

        shown = [Image.open(p).convert("RGB") for p in (_MENU, _TOKEN, _ASKED, _AFTER)]
        tapped, came_of_it, prompts = [], [], []

        def tap(el, **_):
            tapped.append(el["label"] if isinstance(el, dict) else (el.label, el.cx, el.cy))
            shown.pop(0)
            return True

        def ask(_frame, prompt):
            prompts.append(prompt)
            ids = {ln.split("] ")[1].split(") ", 1)[1]: ln[1:].split("]")[0]
                   for ln in prompt.splitlines() if ln.startswith(("[L", "[C"))}
            yes = next(i for text, i in ids.items() if i[0] == "C" and "Yes" in text)
            return {"name": "give_gifts", "what_it_is": "a question", "action": "tap_control",
                    "signature": [ids["Give gifts to the villagers?"], ids["No"]] if ids["No"][0] == "L"
                    else [ids["Give gifts to the villagers?"], "L4"],
                    "control_id": yes, "control": "Yes", "uses_up": "only_what_the_work_may_use", "why": ""}

        def next_goal(result, _state):
            came_of_it.append(result)
            return None if getattr(result, "status", None) == FINISHED else AmityAtLeast("Friendly", "Apache")

        with tempfile.TemporaryDirectory() as learned, patch.object(wd, "LEARNED_DIR", Path(learned)), \
                patch("actions.ui.tap_element", side_effect=tap):
            d = Dispatcher(perceive=lambda: SimpleNamespace(state="village", port=None, frame=shown[0]),
                           activities=default_activities(), next_goal=next_goal,
                           to_intent=lambda g, s: None, dispatch=lambda i: None,
                           work_dialogs=wd.WorkDialogs(ask_fn=ask))
            for _ in range(8):
                d.step()
                if came_of_it and getattr(came_of_it[-1], "status", None) == FINISHED:
                    break
            self.assertEqual(len(list(Path(learned).glob("*.json"))), 1)      # kept: it worked
        self.assertEqual(tapped[0], "Gifting")
        self.assertEqual(tapped[1][0], "Gifting")
        self.assertTrue(tapped[2][0].startswith("Yes"))
        self.assertEqual((len(tapped), len(prompts)), (3, 1))
        self.assertEqual(came_of_it[-1].observed["amity_grade"], "Friendly")
        self.assertIn("1 Friendship Token(s)", prompts[0])


if __name__ == "__main__":
    unittest.main()
