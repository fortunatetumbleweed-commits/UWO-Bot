"""The star before a menu item is not part of its name.

Live 2026-12-19 at Karibib: the first tap on Purchase did not open the tab, and left the item drawn
larger, touching its star. It was then read as '~Purchase', so the tap was never tried again and the
mission stopped with the word in plain sight.
"""
import unittest
from pathlib import Path

from PIL import Image

FRAME = (Path(__file__).resolve().parents[1] / "stage_suite" / "frames"
         / "market_landing_bullet_touches_purchase.png")


@unittest.skipUnless(FRAME.exists(), "captured frame not present")
class TheBulletIsNotPartOfTheName(unittest.TestCase):

    def test_purchase_and_sell_are_both_found(self):
        from actions.buy_materials import _purchase_menu_item, _sell_menu_item
        frame = Image.open(FRAME).convert("RGB")
        for find, y in ((_purchase_menu_item, 161), (_sell_menu_item, 275)):
            at = find(frame)
            self.assertIsNotNone(at)
            self.assertLess(abs(at[1] - y), 15)
            self.assertLess(at[0], 320)


if __name__ == "__main__":
    unittest.main()
