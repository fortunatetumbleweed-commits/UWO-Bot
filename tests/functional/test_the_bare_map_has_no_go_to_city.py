"""Toamasina, live 2026-12-13: a red `4` in the middle of the screen's foot, and the run said that no
port in sight was low. The place of `Go to City` was ignored, and that button was not there."""
import unittest
from pathlib import Path
from types import SimpleNamespace

from brain.activities.world_map import _map_furniture
from vision.region_detectors.investment_plates import LOW, read_plates

_FRAME = Path(__file__).resolve().parents[1] / "stage_suite" / "frames" / "map_toamasina_low.png"


@unittest.skipUnless(_FRAME.exists(), "captured frame not present")
class TheBareMapHasNoGoToCity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PIL import Image
        from vision.omniparser import parse_fast_cached
        from vision.region_detectors.map_mode import read_map_mode
        cls.img = Image.open(_FRAME).convert("RGB")
        cls.els = list(parse_fast_cached(cls.img))
        cls.mode = read_map_mode(cls.img, cls.els)

    def _low(self, els):
        ignore = _map_furniture(self.img, els, self.mode)
        return [p.centre for p in read_plates(self.img, ignore=ignore) if p.verdict == LOW]

    def test_toamasina_is_seen(self):
        self.assertEqual(self._low(self.els), [(1335, 1008)])

    def test_under_the_button_it_is_still_passed_over(self):
        button = SimpleNamespace(label="Go to City", x1=1150, y1=980, x2=1370, y2=1040)
        self.assertEqual(self._low(self.els + [button]), [])


@unittest.skipUnless((_FRAME.parent / "map_flag_beside_my_location.png").exists(),
                     "captured frames not present")
class TheModeButtonIsTheOneBesideMyLocation(unittest.TestCase):
    def test_not_a_flag_under_the_buttons_and_not_go_to_city(self):
        """Live 2026-12-17: the flag was tapped twice, and opened Venice."""
        from PIL import Image
        from vision.region_detectors.map_mode import read_map_mode
        for name in ("map_flag_beside_my_location", "map_go_to_city_beside_invest"):
            mode = read_map_mode(Image.open(_FRAME.parent / f"{name}.png").convert("RGB"))
            self.assertTrue(mode.is_mode("Invest"), (name, mode.current))


if __name__ == "__main__":
    unittest.main()
