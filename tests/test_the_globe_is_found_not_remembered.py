"""Opening the world map from a port taps the globe where it IS.

Live 2026-12-12 at Jolo the phone was in the other landscape, the right panel was drawn 117px
further right, and the remembered point opened the port map instead.
"""
import unittest
from unittest.mock import patch

from PIL import Image

from actions import sail_actions
from vision.region_detectors.port_globe import _TEMPLATE, find_port_globe


def _port(at):
    frame = Image.new("RGB", (2400, 1080), (40, 60, 50))
    globe = Image.open(_TEMPLATE).convert("RGB")
    frame.paste(globe, (at[0] - globe.width // 2, at[1] - globe.height // 2))
    return frame


class TheGlobeIsFound(unittest.TestCase):
    def test_in_either_landscape(self):
        for at in ((2227, 360), (2344, 357)):
            with self.subTest(at=at):
                self.assertEqual(find_port_globe(_port(at)), at)

    def test_no_globe_is_none(self):
        self.assertIsNone(find_port_globe(Image.new("RGB", (2400, 1080), (40, 60, 50))))

    def _tap(self, frame):
        taps = []
        with patch.object(sail_actions, "where_am_i",
                          return_value={"location": "port_overworld"}), \
             patch.object(sail_actions, "_looks_like_a_village", return_value=False), \
             patch.object(sail_actions, "tap", side_effect=lambda x, y: taps.append((x, y))):
            return sail_actions.tap_world_map_control(frame), taps

    def test_the_tap_goes_where_it_was_found(self):
        res, taps = self._tap(_port((2344, 357)))
        self.assertTrue(res["tapped"])
        self.assertEqual(taps, [(2344, 357)])

    def test_no_globe_is_a_refusal_not_a_guess(self):
        res, taps = self._tap(Image.new("RGB", (2400, 1080)))
        self.assertFalse(res["tapped"])
        self.assertEqual(taps, [])


if __name__ == "__main__":
    unittest.main()
