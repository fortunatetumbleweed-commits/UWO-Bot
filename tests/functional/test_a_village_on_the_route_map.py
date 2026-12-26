"""The Gulf in the route planner, 2026-12-25: Qashqai Village, a house between the ports."""
import os
import unittest

from PIL import Image

_FRAMES = "tests/stage_suite/frames"
_HOUSE = (1224, 509)          # Qashqai's, where routes are planned


def _open(name):
    path = os.path.join(_FRAMES, name)
    if not os.path.exists(path):
        raise unittest.SkipTest(f"stage frame not available: {path}")
    return Image.open(path).convert("RGB")


class TheVillage(unittest.TestCase):
    def test_the_chart_puts_it_on_its_house(self):
        from brain.activities.route_planner import RoutePlanning, _lower
        from brain.sea_distance import port_position
        p = RoutePlanning()
        p.anchor = ((1195, 571), port_position("Doha"))
        x, y = p._predict("Qashqai Village", _open("route_planner_gulf_out.png"))
        self.assertLess(max(abs(x - _HOUSE[0]), abs(y - _lower() - _HOUSE[1])), 5)

    def test_its_name_one_level_in_leads_to_the_same_house(self):
        from brain.activities.route_planner import _CASTLE_OVER_NAMED
        from brain.activities.world_map import _ONE_LEVEL_OUT
        from vision.omniparser import parse_fast_cached
        from vision.region_detectors import route_planner as rp
        frame = _open("route_planner_gulf_in.png")
        els = parse_fast_cached(frame)
        at = rp.village_plate_of("Qashqai Village", frame, els)
        out = (1200 + (at[0] - 1200) * _ONE_LEVEL_OUT,
               540 + (at[1] - 540) * _ONE_LEVEL_OUT - _CASTLE_OVER_NAMED)
        self.assertLess(max(abs(out[0] - _HOUSE[0]), abs(out[1] - _HOUSE[1])), 6)
        self.assertTrue(rp.crowded(at, els))

    def test_a_house_is_told_from_the_water(self):
        from brain.activities.route_planner import _HOUSE_UNDER
        from vision.region_detectors.route_planner import castle_under
        frame = _open("route_planner_gulf_out.png")
        for down in (0, 10, 20):
            self.assertGreater(castle_under(frame, (_HOUSE[0], _HOUSE[1] + down)), _HOUSE_UNDER)
        self.assertLess(castle_under(frame, (1400, 700)), _HOUSE_UNDER)


class TheWindowsOfANewDay(unittest.TestCase):
    """The news over the event window, both on a night sky: neither X was found (2026-12-25)."""

    def test_the_x_of_the_news(self):
        from brain.unexpected_dialog import find_announcement_close_x
        x, y = find_announcement_close_x(_open("news_over_event_window.png"))
        self.assertLess(max(abs(x - 1814), abs(y - 222)), 12)

    def test_the_news_gone_the_sky_is_no_x_and_the_window_has_its_own(self):
        from brain.unexpected_dialog import find_announcement_close_x, find_event_window_close_x
        frame = _open("event_window_night_sky.png")
        self.assertIsNone(find_announcement_close_x(frame))
        x, y = find_event_window_close_x(frame)
        self.assertLess(max(abs(x - 2056), abs(y - 71)), 12)


if __name__ == "__main__":
    unittest.main()
