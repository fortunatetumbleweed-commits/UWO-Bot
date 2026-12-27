"""Live 2026-12-26 at Venice: 263 of 287 Copper Plate bought, the shelf bought out, and its SOLD OUT
stamp read as the good's name. The bot left for Dover for the last 24 instead of refreshing."""
import types
import unittest
from pathlib import Path

from brain.activities.market_buy import _name_the_stamped

_FRAME = (Path(__file__).resolve().parents[1] / "stage_suite" / "frames"
          / "market_venice_stamp_over_the_name.png")


class TheStampIsNotTheName(unittest.TestCase):
    @unittest.skipUnless(_FRAME.exists(), "captured frame not present")
    def test_the_bought_out_tile_is_copper_plate_and_is_empty(self):
        from PIL import Image
        from vision.market_reader import read_market_page_omni
        rows = read_market_page_omni(Image.open(_FRAME).convert("RGB"), claude_fallback=False)
        goods = {g.name.lower(): g for g in rows}
        self.assertNotIn("out", goods)
        _name_the_stamped(goods, {"copper plate", "sugar"})
        self.assertTrue(goods["copper plate"].sold_out)
        self.assertNotIn("sugar", goods)

    def test_only_a_stamped_tile_and_only_by_its_end(self):
        def tile(sold_out):
            return types.SimpleNamespace(sold_out=sold_out)
        goods = {"copper plater": tile(False), "copper ore": tile(True), "iron ore": tile(True)}
        _name_the_stamped(goods, {"copper plate", "iron"})
        self.assertEqual(set(goods), {"copper plater", "copper ore", "iron ore"})


if __name__ == "__main__":
    unittest.main()
