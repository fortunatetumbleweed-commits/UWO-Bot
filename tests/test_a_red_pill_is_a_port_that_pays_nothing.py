"""Which ports still need investing in — read by COLOUR, proposed by the parse.

In Invest mode the world map gives every INVESTABLE port a light plate under its name holding
the player's own points there. Red means under 500, dark means 500 or more, and no plate at
all means the port belongs to another nation and cannot be invested in.

500 is not an arbitrary line: the bottom tier of the weekly ranking table is literally
`Over 500 Private Investment Points`, so a red port pays NOTHING. Clearing one converts it
from zero into roughly 61 gems a week.

WHY TWO SIGNALS. Colour alone cannot do it, and the first measurement said otherwise only
because it never looked at anything but pills. Against the Spanish flags on the same map:

    pill glyph core   rgb(228, 33, 33)   r-b = 194-196
    flag red core     rgb(208, 27, 28)   r-b = 180-182

Thirteen points apart — the game draws both from one palette. And the parse alone cannot do it
either: OmniParser returned Seville's pill as `'2,098 eutaso'`, merged with half of Ceuta's
name. Together they are clean. The parse proposes bare-number candidates, which no flag ever
is, and the colour decides. Measured on one live frame: 236-436 red pixels in a red pill's
box, exactly 0 in a dark one.

Verified on that frame, where the two signals agreed on all ten pills — every value under 500
read red, every value at or above read dark.
"""
from __future__ import annotations

import types
import unittest

import numpy as np
from PIL import Image

from vision.region_detectors.investment_pill import (detect_investment_pills,
                                                     ports_needing_investment)

PILL_RED = (228, 33, 33)      # measured at four pills
PILL_DARK = (98, 99, 109)     # measured at two
FLAG_RED = (208, 27, 28)      # measured at two Spanish flags — 13 points away
PLATE = (218, 202, 197)


def _frame(boxes):
    """A frame with a plate per box, inked in the given colour."""
    a = np.full((1080, 2400, 3), (46, 57, 45), dtype=np.uint8)      # the map's green
    for (x1, y1, x2, y2), ink in boxes:
        a[y1:y2, x1:x2] = PLATE
        a[y1 + 6:y2 - 6, x1 + 6:x2 - 6] = ink                       # the glyphs
    return Image.fromarray(a)


def _el(label, box):
    x1, y1, x2, y2 = box
    return types.SimpleNamespace(label=label, element_type="text", x1=x1, y1=y1, x2=x2, y2=y2,
                                 cx=(x1 + x2) // 2, cy=(y1 + y2) // 2)


class TheColourDecidesNotTheNumber(unittest.TestCase):

    def test_a_red_pill_needs_investment(self):
        box = (1440, 420, 1495, 460)
        pills = detect_investment_pills(_frame([(box, PILL_RED)]), [_el("43", box)])
        self.assertEqual(len(pills), 1)
        self.assertTrue(pills[0].needs_investment)
        self.assertEqual(pills[0].value, 43)

    def test_a_dark_pill_does_not(self):
        box = (1830, 20, 1940, 60)
        pills = detect_investment_pills(_frame([(box, PILL_DARK)]), [_el("76,226", box)])
        self.assertFalse(pills[0].needs_investment)
        self.assertEqual(pills[0].value, 76226)

    def test_THE_COLOUR_WINS_OVER_THE_NUMBER(self):
        """If the two ever disagree the colour is the authority — the number is OCR, which
        has dropped a leading digit on this game three times (85,108 read as 108; a 495 badge
        read as 4495; a 1,344 material count read as 344)."""
        box = (1440, 420, 1495, 460)
        pills = detect_investment_pills(_frame([(box, PILL_RED)]), [_el("9,999", box)])
        self.assertTrue(pills[0].needs_investment, "red ink means under 500 whatever it reads")


class AFlagIsNotAPill(unittest.TestCase):

    def test_flag_red_is_not_offered_as_a_candidate(self):
        """Not because the colour excludes it — it nearly does not — but because a flag is
        never a bare number. The parse proposes, the colour disposes."""
        box = (1360, 320, 1400, 350)
        pills = detect_investment_pills(_frame([(box, FLAG_RED)]), [_el("icon", box)])
        self.assertEqual(pills, [])

    def test_nor_is_any_other_labelled_thing(self):
        box = (900, 900, 1100, 940)
        pills = detect_investment_pills(_frame([(box, PILL_RED)]),
                                        [_el("Trade Event Schedule", box)])
        self.assertEqual(pills, [])

    def test_A_MERGED_LABEL_IS_A_MISS_NOT_A_GUESS(self):
        """`'2,098 eutaso'` is Seville's pill wearing half of Ceuta's name. Dropped, because
        guessing which port it belonged to is the fallback that fires when guessing is worst.
        It costs nothing here: only RED pills are work."""
        box = (1474, 370, 1588, 402)
        pills = detect_investment_pills(_frame([(box, PILL_DARK)]), [_el("2,098 eutaso", box)])
        self.assertEqual(pills, [])


class TheWorkListIsTheRedOnes(unittest.TestCase):

    def test_only_red_pills_are_work(self):
        red_a = (1440, 420, 1495, 460)
        red_b = (1310, 558, 1360, 595)
        dark = (1830, 20, 1940, 60)
        frame = _frame([(red_a, PILL_RED), (red_b, PILL_RED), (dark, PILL_DARK)])
        els = [_el("43", red_a), _el("43", red_b), _el("76,226", dark)]
        self.assertEqual(len(detect_investment_pills(frame, els)), 3)
        self.assertEqual(len(ports_needing_investment(frame, els)), 2)

    def test_no_pills_at_all_is_an_empty_list_not_an_error(self):
        """A port with no plate is another nation's territory. A map with none of them
        showing is the mission's DONE condition for this view — it must not raise."""
        self.assertEqual(detect_investment_pills(_frame([]), []), [])


if __name__ == "__main__":
    unittest.main()
