"""The world map over Arabia looks like a port to the CNN, and castles sit behind its title."""
import unittest
from pathlib import Path

from PIL import Image

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite/frames"
_MAP = _FRAMES / "world_map_over_arabia.png"
_OTHER = _FRAMES / "sale_result_ok_0065.png"


@unittest.skipUnless(_MAP.exists() and _OTHER.exists(), "recorded frames are not here")
class TestTheTitle(unittest.TestCase):

    def test_the_map_is_the_world_map(self):
        from brain.perceive import _classify_nav_state
        self.assertEqual(_classify_nav_state(Image.open(_MAP).convert("RGB"))["location"],
                         "world_map")

    def test_a_market_is_not(self):
        from brain.perceive import _title_says_world_map
        self.assertFalse(_title_says_world_map(Image.open(_OTHER).convert("RGB")))


if __name__ == "__main__":
    unittest.main()
