"""A map label under the open list is not one of its rows.

Live 2026-12-14 at Porto: the port list was open, 'Azores' stood on the map just under its last
row and in its column, and it was tapped as a row four times until the voyage was given up.
Skipped as a row, the search falls through to typing the name, which filters the list.
"""
import os
import unittest


class TheAzoresLabel(unittest.TestCase):
    STAGE = "tests/stage_suite/frames/world_map_azores_under_the_list.png"

    def setUp(self):
        if not os.path.exists(self.STAGE):
            self.skipTest("stage frame not available")
        from PIL import Image
        from brain.activities.world_map import WorldMapActivity
        self.act = WorldMapActivity()
        frame = Image.open(self.STAGE).convert("RGB")
        self.act._frame = lambda: frame

    def test_it_is_not_found_in_the_list(self):
        self.assertIsNone(self.act._find_on_screen("Azores", "port", in_list=True))

    def test_it_is_still_found_on_the_map(self):
        x, y = self.act._find_on_screen("Azores", "port")
        self.assertTrue(400 < x < 550 and 860 < y < 910, (x, y))

    def test_the_last_row_is_still_a_row(self):
        x, y = self.act._find_on_screen("Sofala", "port", in_list=True)
        self.assertTrue(730 < y < 770, (x, y))


if __name__ == "__main__":
    unittest.main()
