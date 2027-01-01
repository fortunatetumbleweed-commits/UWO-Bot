"""A trade event turns its port's castle yellow on the route map. Edinburgh was refused twice as open
sea on the way to its own bazaar (2026-12-29)."""
import unittest
from pathlib import Path

from brain.activities.route_planner import _CASTLE_UNDER
from vision.region_detectors.route_planner import castle_under, emblem_over

_FRAME = Path(__file__).resolve().parents[1] / "stage_suite/frames/route_two_yellow_castles.png"


@unittest.skipUnless(_FRAME.exists(), "needs the captured frame")
class TestAYellowCastle(unittest.TestCase):

    def setUp(self):
        from PIL import Image
        self.frame = Image.open(_FRAME).convert("RGB")

    def test_a_port_with_an_event_and_one_without_are_both_ports(self):
        for name, at in (("Edinburgh", (1084, 402)), ("Copenhagen", (1376, 441)),
                         ("London", (1149, 547)), ("Dublin", (1011, 494))):
            self.assertGreater(castle_under(self.frame, at), 2 * _CASTLE_UNDER, name)

    def test_the_sea_the_ice_and_a_nations_emblem_are_not(self):
        for name, at in (("sea", (700, 600)), ("pale ice", (1500, 430)), ("desert", (2000, 960)),
                         ("emblem", (1466, 962))):
            self.assertLess(castle_under(self.frame, at), _CASTLE_UNDER, name)

    def test_an_emblem_is_told_from_everything_else(self):
        """It hid Algiers' castle, and the stop was refused as open sea (2027-01-01)."""
        self.assertTrue(emblem_over(self.frame, (1466, 962)))
        for at in ((1084, 402), (1376, 441), (1149, 547), (700, 600), (1500, 430), (2000, 960)):
            self.assertFalse(emblem_over(self.frame, at), at)


if __name__ == "__main__":
    unittest.main()
