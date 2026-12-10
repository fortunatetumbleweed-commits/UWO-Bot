"""Two brown bars sharing rows, at two depths, are two bars (2026-12-09, Davao, rotation 90).

A Trade Goods Info card's title bar shared its rows with the dimmed cart panel's header
behind it: the card's bar at brightness ~50, the header beside it at ~27 — the scrim halving
it. Taken as one strip, the two depths made it "not flat" (std 8.5 against 8.0), no bar was
found, `detect_dialog` saw no card, and the market read the card as the Purchase page and sat
on it for the rest of its budget.
"""

from __future__ import annotations

import unittest

from PIL import Image, ImageDraw

from vision.region_detectors.dialog import find_title_bars

FRONT_BAR = (69, 45, 34)        # the card's bar, measured on the Confirm Purchase card
REAR_BAR = (35, 23, 17)         # the same brown under one scrim


def _frame(rear: bool):
    img = Image.new("RGB", (2400, 1080), (20, 20, 24))
    d = ImageDraw.Draw(img)
    d.rectangle([545, 97, 1850, 145], fill=FRONT_BAR)
    if rear:
        d.rectangle([1851, 97, 2250, 145], fill=REAR_BAR)
    return img


class TwoBarsInOneRow(unittest.TestCase):

    def test_the_front_bar_is_found_beside_a_dimmed_one(self):
        bars = find_title_bars(_frame(rear=True))
        front = [b for b in bars if b.bbox[0] <= 560 and b.bbox[2] >= 1830]
        self.assertEqual(len(front), 1, [b.bbox for b in bars])
        self.assertLess(front[0].bbox[2], 1860, "the rear header was merged into the bar")

    def test_the_front_bar_is_the_brightest(self):
        bars = find_title_bars(_frame(rear=True))
        self.assertLessEqual(bars[0].bbox[2], 1860)

    def test_a_bar_alone_is_unchanged(self):
        bars = find_title_bars(_frame(rear=False))
        self.assertEqual([b.bbox for b in bars], [(545, 97, 1850, 146)])


if __name__ == "__main__":
    unittest.main()
