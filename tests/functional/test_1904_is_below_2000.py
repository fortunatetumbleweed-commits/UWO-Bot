"""`1,904` and `2,000` are equally wide, so below 2,000 the first digit decides."""
import unittest
from pathlib import Path

from vision.region_detectors.city_info import CityInfo
from vision.region_detectors.investment_plates import LOW, read_plates

_FRAME = Path(__file__).resolve().parents[1] / "stage_suite" / "frames" / "map_aden_1904.png"


@unittest.skipUnless(_FRAME.exists(), "captured frame not present")
class OnTheMap(unittest.TestCase):
    """Off Mogadishu, 2026-12-13: Aden at 1,904 and the rest at 2,000."""

    def _low(self, **kw):
        from PIL import Image
        return [p.centre for p in read_plates(Image.open(_FRAME), **kw) if p.verdict == LOW]

    def test_only_aden_is_below_2000(self):
        low = self._low(below=2000)
        self.assertEqual(len(low), 1, low)
        self.assertLess(low[0][1], 108)

    def test_none_is_below_1000(self):
        self.assertEqual(self._low(), [])

    def test_no_other_line_can_be_asked_for(self):
        with self.assertRaises(ValueError):
            self._low(below=1500)


class InCityInfo(unittest.TestCase):
    def test_the_points_decide_and_unread_points_do_not(self):
        self.assertTrue(CityInfo(below_1000=False, points=1904).below(2000))
        self.assertFalse(CityInfo(below_1000=False, points=2000).below(2000))
        self.assertTrue(CityInfo(below_1000=True).below(2000))
        self.assertIsNone(CityInfo(below_1000=False).below(2000))
        self.assertFalse(CityInfo(below_1000=False).below(1000))


if __name__ == "__main__":
    unittest.main()
