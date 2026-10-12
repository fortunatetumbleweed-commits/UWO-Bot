"""The bridge that saves a greyed row must not swallow what lies BELOW the card.

Live 2026-10-11, departing the world map for Turk Village with all three Çaydanlik
materials aboard. The `Moving to Turk Village after Auto Supply. Continue?` notice was up
and its OK sat at (1308,824) — exactly where the bot aimed. The tap was REFUSED:

    [ui] refusing to tap (1307,826) — a modal is up (scrim) but its EXTENT COULD NOT BE
         MEASURED, so every point is refused, this one included
    [mission_runner] could not set a course for 'Turk Village' after 2 attempts

The notice's bright rows end at y~919. Eighty pixels of SCRIMMED WORLD MAP lie below it,
and then the gold `Move to Village` banner at y~1000 — which sits inside the dialog's own
column span. `_PROFILE_GAP` (40px) could never bridge that, but `_is_dimmed_dialog` did:
it tests BRIGHTNESS, and the scrim's brightness depends on what is under it.

    scrimmed world map (this frame)      mean 56.7     <- above _DIALOG_DIM_MIN (45)
    scrimmed dark panel (invest frame)   mean 27.9     <- what the threshold was set against
    the invest dialog's greyed row       mean 64.6

So the run reached y=1074, the box came out 112px off centre against a 54px tolerance, and
`_modal_bbox` returned None — which blocks EVERY point, the notice's own OK included.

NOTHING ABOUT SIZE SEPARATES THE TWO: the greyed row this bridge exists for is 171px tall,
more than twice this false 80px gap. What separates them is that a disabled row leaves the
card CENTRED and a banner below the card does not. So the plain run is measured first and
the bridge is asked only when the plain answer is provably not a centred card — the layout
rule `_modal_bbox` already ends with, consulted while there is still a choice to make.
"""
from __future__ import annotations

import unittest

import numpy as np
from PIL import Image

from vision.overlay import detect_overlay

SCRIM = 17
SCRIMMED_MAP = 57          # measured: bright terrain under the same scrim
BANNER = 200
ACTIVE = 210
DIMMED_MENU = (108, 1026, 16, 288)
DIMMED = 150

NOTICE = (826, 231, 1574, 919)        # the Turk Village notice, as measured
BANNER_BAND = (1000, 1060)            # `Move to Village`, inside the notice's columns


def _frame():
    a = np.full((1080, 2400), SCRIM, dtype=np.uint8)
    gy0, gy1, gx0, gx1 = DIMMED_MENU
    a[gy0:gy1, gx0:gx1] = DIMMED
    x1, y1, x2, y2 = NOTICE
    a[y2:1080, x1:x2] = SCRIMMED_MAP          # the map under the scrim, below the card
    a[y1:y2, x1:x2] = ACTIVE
    a[BANNER_BAND[0]:BANNER_BAND[1], 1100:1250] = BANNER
    return Image.fromarray(np.dstack([a] * 3))


class TheNoticeKeepsItsOwnExtent(unittest.TestCase):

    def test_the_box_stops_at_the_card(self):
        ov = detect_overlay(_frame())
        self.assertIsNotNone(ov.bbox, "the extent must be measurable, or every tap is refused")
        self.assertAlmostEqual(ov.bbox[3], NOTICE[3], delta=8,
                               msg="the run reached the banner below the card")

    def test_the_OK_button_is_tappable(self):
        """The whole cost of the miss: a course that could not be set."""
        self.assertFalse(detect_overlay(_frame()).blocks(1308, 824))

    def test_the_banner_below_is_still_blocked(self):
        """It is outside the dialog, so a tap there is the DISMISS gesture."""
        ov = detect_overlay(_frame())
        self.assertTrue(ov.blocks(1171, 1011), "`Move to Village`, outside the notice")
        self.assertTrue(ov.blocks(300, 300), "the map to the left")


if __name__ == "__main__":
    unittest.main()
