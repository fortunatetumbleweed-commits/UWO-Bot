"""Live 2026-12-22 at Hangzhou: the consult was shown the Attempt Negotiation card, read "Sweet
Olive" off the page behind it, called it unrelated to buying pottery, and pressed No."""
import types
import unittest
from unittest.mock import patch

from PIL import Image

from brain import perceive as P

TITLE = ("Attempt Negotiation", 1.0, 1200, 220)
OTHER = ("Exit Game?", 1.0, 1200, 220)


class TheHaggleIsNotTheConsults(unittest.TestCase):

    def _found(self, token):
        card = types.SimpleNamespace(kind="dialog", bbox=(150, 121, 2358, 1080), signals=[])
        says = types.SimpleNamespace(purpose="x", full_text="", dismissal="tap_decline",
                                     relates_to_goal=False, outcome_for_goal="blocks",
                                     confidence="high")
        frame = Image.new("RGB", (2400, 1080), (90, 60, 30))
        with patch("vision.screen_perception.parse_screen", return_value=object()), \
             patch("vision.obstruction_classifier.classify_obstruction", return_value=card), \
             patch("vision.obstruction_consult.consult_obstruction", return_value=says) as ask:
            found, _ = P._detect_interruptors(frame, [token])
        return found, ask.called

    def test_it_is_left_alone(self):
        found, asked = self._found(TITLE)
        self.assertEqual(([f for f in found if f.startswith("_consult")], asked), ([], False))

    def test_neither_is_a_card_whose_rule_is_cancel(self):
        """2026-12-26: the canal's fee may be red gems, and the consult's answer to it was OK."""
        for words in ("Use the canal?", "Expand Currency Used"):
            found, asked = self._found((words, 1.0, 1200, 220))
            self.assertEqual(([f for f in found if f.startswith("_consult")], asked), ([], False))

    def test_any_other_card_still_goes_to_it(self):
        found, asked = self._found(OTHER)
        self.assertTrue(asked)


if __name__ == "__main__":
    unittest.main()


def test_the_prompt_is_a_haggle_when_no_dialog_is_modelled():
    """Portobelo, 2026-12-28: the detector's box sat too far right to pass as a dialog, none was
    found, and the prompt was worked as the Sell page behind it."""
    from types import SimpleNamespace as NS
    from unittest import mock
    from brain import market_context as ctx
    labels = ["Sell", "Purchase", "Attempt Negotiation", "Remaining negotiation attempts", "73,066",
              "89,148", "Negotiation Success Rate", "No", "Use 1 chance", "Use all", "remaining chances"]
    els = [NS(label=t, x1=0, y1=0, x2=9, y2=9) for t in labels]
    with mock.patch.object(ctx, "_detect_dialog", return_value=None):
        assert ctx.classify(None, elements=els, tab="sell") == ctx.NEGOTIATION
        page = [e for e in els if "egotiation" not in e.label] + [NS(label="Nego. Chance", x1=0, y1=0, x2=9, y2=9)]
        assert ctx.classify(None, elements=page, tab="sell") == ctx.SELL_PAGE
