"""A disabled row must not cut the dialog in half.

Live 2026-10-06, the Bureau's Industry Investment dialog. The player holds no Silver Share
Certificates, so the game greys that row out — and a greyed row carries almost no pixel above
`_SCRIM_HI`, which split the bright row-run. The dialog was measured at (691, 98, 1713, 583)
against a true extent of (691, 98, 1713, 998): the top half.

The truncated box then failed the centring test by ~200px in y, so `_modal_bbox` returned
None, and with no bbox `Overlay.blocks` blocks EVERY point. `ui.tap_element` refused the
dialog's own close X — and would have refused every control in the invest flow.

THE CENTRING TEST WAS RIGHT AND THE EXTENT WAS WRONG. The true card's centre y is 548
against the frame's 540; it only looked off-centre because half of it was missing.

The gap is IDENTIFIABLE, not merely tolerable. Measured inside the dialog's own columns:

    a disabled row     mean 64.6 / 65.3      (two frames, the row moved by a scroll)
    scrim above it     mean 27.9
    scrim below it     mean 26.7
    an active row      mean 202.5 / 214.5

so the bridge asks whether a gap is dimmed DIALOG or real scrim. Lowering the bright
threshold instead would not work: the scrim dims by x1.98, so a bright panel behind it still
reads ~111 and would flood in.
"""
from __future__ import annotations

import unittest

import numpy as np
from PIL import Image

from vision.overlay import detect_overlay

# Measured on the live dialog.
SCRIM = 17
DISABLED = 65
ACTIVE = 210

DIALOG = (691, 98, 1713, 998)
DISABLED_BAND = (584, 755)          # the Silver row — 171px, far past the 40px gap tolerance


# `scrim_state` judges the overlay from the LEFT GUTTER's 99.9th percentile, so a fixture
# whose gutter is uniformly dark reads as DARK (a full-screen takeover) and never reaches the
# extent measurement at all. The real frame has the Bureau's dimmed left menu there — this
# patch stands in for it, and without it this file tests nothing.
DIMMED_MENU = (108, 1026, 16, 288)
DIMMED = 150


def _frame(disabled_band=DISABLED_BAND, dialog=DIALOG):
    """A scrimmed frame with one centred dialog, optionally holding a greyed-out row."""
    a = np.full((1080, 2400), SCRIM, dtype=np.uint8)
    gy0, gy1, gx0, gx1 = DIMMED_MENU
    a[gy0:gy1, gx0:gx1] = DIMMED
    x1, y1, x2, y2 = dialog
    a[y1:y2, x1:x2] = ACTIVE
    if disabled_band:
        a[disabled_band[0]:disabled_band[1], x1:x2] = DISABLED
    return Image.fromarray(np.dstack([a] * 3))


class TestAGreyedRow(unittest.TestCase):

    def test_the_dialog_keeps_its_full_height(self):
        ov = detect_overlay(_frame())
        self.assertIsNotNone(ov.bbox, "a greyed row must not erase the dialog's extent")
        self.assertEqual(ov.bbox[1], DIALOG[1])
        self.assertAlmostEqual(ov.bbox[3], DIALOG[3], delta=4)

    def test_its_own_controls_are_tappable(self):
        """The close X, and a control BELOW the greyed row — the half that went missing."""
        ov = detect_overlay(_frame())
        self.assertFalse(ov.blocks(1684, 106), "the dialog's close X was refused")
        self.assertFalse(ov.blocks(1200, 500), "a control above the greyed row")
        self.assertFalse(ov.blocks(1200, 900), "a control below the greyed row")

    def test_outside_is_still_blocked(self):
        """The bridge must not grow the box — outside a dialog, a tap is the dismiss."""
        ov = detect_overlay(_frame())
        self.assertTrue(ov.blocks(200, 300), "the dimmed left menu")
        self.assertTrue(ov.blocks(2200, 800), "the dimmed right panel")
        self.assertTrue(ov.blocks(1200, 40), "above the dialog")
        self.assertTrue(ov.blocks(1200, 1050), "below the dialog")

    def test_a_dialog_without_a_greyed_row_is_unchanged(self):
        ov = detect_overlay(_frame(disabled_band=None))
        self.assertEqual(ov.bbox[1], DIALOG[1])
        self.assertAlmostEqual(ov.bbox[3], DIALOG[3], delta=4)

    def test_a_real_scrim_gap_still_ends_the_dialog(self):
        """The bridge is not 'tolerate any gap'. A gap at SCRIM level is the dialog ending,
        and bridging it would merge two separate bright things into one box."""
        a = np.full((1080, 2400), SCRIM, dtype=np.uint8)
        gy0, gy1, gx0, gx1 = DIMMED_MENU
        a[gy0:gy1, gx0:gx1] = DIMMED
        a[98:400, 691:1713] = ACTIVE
        a[700:998, 691:1713] = ACTIVE          # a second bright block, scrim in between
        ov = detect_overlay(Image.fromarray(np.dstack([a] * 3)))
        if ov.bbox is not None:
            self.assertLess(ov.bbox[3] - ov.bbox[1], 500,
                            "a scrim-level gap was bridged — the two blocks were merged")


if __name__ == "__main__":
    unittest.main()
