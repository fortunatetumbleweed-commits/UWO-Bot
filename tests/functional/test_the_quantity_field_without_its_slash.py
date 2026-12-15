"""`1/596` read as `596` is still the quantity field — when the grid says 596 as well."""
import os
import unittest


class TheButterCard(unittest.TestCase):
    STAGE = "tests/stage_suite/frames/sell_card_butter_596.png"

    def _field(self, grid_owned):
        if not os.path.exists(self.STAGE):
            self.skipTest("stage frame not available")
        from PIL import Image
        from actions.sell_goods import _find_qty_field
        from vision.omniparser import parse_fast_cached
        from vision.overlay import detect_overlay
        frame = Image.open(self.STAGE).convert("RGB")
        return _find_qty_field(parse_fast_cached(frame), detect_overlay(frame).bbox, grid_owned)

    def test_it_is_the_field_and_not_the_badge_on_the_picture(self):
        cx, cy, owned = self._field(596)
        self.assertEqual(owned, 596)
        self.assertTrue(1290 < cx < 1770 and 690 < cy < 750, (cx, cy))

    def test_a_number_the_grid_does_not_confirm_is_refused(self):
        self.assertIsNone(self._field(96))
        self.assertIsNone(self._field(None))


if __name__ == "__main__":
    unittest.main()
