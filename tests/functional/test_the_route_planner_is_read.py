"""The game's route planner, read from the frames of the first route planned by hand (2026-12-17):
Port Royal -> Pernambuco -> Ushuaia -> Lima -> Ohlone, and before it a leg drawn red."""
import unittest
from pathlib import Path

from vision.region_detectors import route_planner as rp

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"
_NAMES = ("planner_red_leg", "planner_empty", "planner_first_stop", "planner_third_stop",
          "planner_four_stops", "planner_save_card", "planner_saved", "list_empty_slot",
          "expand_red_gems", "planner_reads_as_sea", "planner_green_leg_by_a_red_number",
          "planner_eleven_days", "planner_drag_by_a_castle", "planner_days_by_the_ship")
_PATHS = {n: _FRAMES / f"route_{n}.png" for n in _NAMES}


def _open(name):
    from PIL import Image
    return Image.open(_PATHS[name]).convert("RGB")


def _parse(frame):
    from vision.omniparser import parse_fast_cached
    return list(parse_fast_cached(frame))


@unittest.skipUnless(all(p.exists() for p in _PATHS.values()), "captured frames not present")
class TheLastStopIsRead(unittest.TestCase):
    def test_each_stop_its_days_and_its_colour(self):
        for name, at, days, sailable in (("planner_first_stop", (1438, 568), 9, True),
                                         ("planner_third_stop", (992, 332), 8, True),
                                         ("planner_four_stops", (1094, 286), 9, True),
                                         ("planner_red_leg", (1022, 574), 4, False),
                                         # a low port's red number beside it is not a red leg
                                         ("planner_green_leg_by_a_red_number", (1180, 524), 14, True),
                                         # '11d' reads 'lld'
                                         ("planner_eleven_days", (1099, 717), 11, True),
                                         # the green ship after '9d' read as '9dl'
                                         ("planner_days_by_the_ship", (1685, 743), 9, True)):
            stop = rp.read_last_stop(_open(name))
            self.assertIsNotNone(stop, name)
            self.assertTrue(abs(stop.at[0] - at[0]) <= 4 and abs(stop.at[1] - at[1]) <= 4, stop)
            self.assertEqual((stop.days, stop.sailable), (days, sailable), name)

    def test_no_stop_yet_and_no_planner_no_disc(self):
        """The fleet's own ship is gold too, in the middle of the empty planner."""
        self.assertIsNone(rp.last_disc(_open("planner_empty")))
        self.assertIsNone(rp.last_disc(_open("list_empty_slot")))


@unittest.skipUnless(all(p.exists() for p in _PATHS.values()), "captured frames not present")
class TheScreensRoundItAreTold(unittest.TestCase):
    def test_the_planner_is_open_only_in_the_planner(self):
        for name, is_open in (("planner_empty", True), ("planner_four_stops", True),
                              ("list_empty_slot", False), ("planner_saved", False)):
            self.assertEqual(rp.is_open(_parse(_open(name))), is_open, name)

    def test_the_resupplies_are_counted(self):
        self.assertEqual(rp.resupplies(_parse(_open("planner_four_stops"))), 3)

    def test_the_save_card_gives_its_name_and_its_ok(self):
        frame = _open("planner_save_card")
        name, ok = rp.save_dialog(_parse(frame), frame)
        self.assertEqual(name, "Sailing Route 1")
        self.assertTrue(abs(ok[0] - 1200) <= 10 and abs(ok[1] - 750) <= 10, ok)

    def test_the_empty_slot_and_the_saved_route(self):
        self.assertIsNotNone(rp.empty_slot(_parse(_open("list_empty_slot"))))
        rows = [n for n, _ in rp.route_rows(_parse(_open("planner_saved")))]
        self.assertEqual(rows[0], "Sailing Route 1")
        self.assertIsNone(rp.empty_slot(_parse(_open("planner_saved"))))

    def test_the_red_gem_card_is_known(self):
        self.assertTrue(rp.is_expand_dialog(_parse(_open("expand_red_gems"))))
        self.assertFalse(rp.is_expand_dialog(_parse(_open("planner_save_card"))))


@unittest.skipUnless(all(p.exists() for p in _PATHS.values()), "captured frames not present")
class TheReckoningIsPutRightByThePortsInView(unittest.TestCase):
    def test_a_drag_misjudged_by_four_hundred_px_is_corrected(self):
        """Long drags fling and `map_shift` misreads them (live 2026-12-17); the numbers drawn on
        the map say where the chart's ports really are."""
        from brain.activities.route_planner import RoutePlanning
        from brain.sea_distance import port_position
        for name, disc, port in (("planner_four_stops", (1094, 286), "Ohlone"),
                                 ("planner_first_stop", (1438, 568), "Pernambuco")):
            planning = RoutePlanning()
            planning.anchor = ((disc[0] + 60, disc[1] + 32 + 430), port_position(port))
            planning._reanchor(_open(name))
            (x, y), _ = planning.anchor
            self.assertTrue(abs(x - disc[0]) <= 12 and abs(y - disc[1] - 32) <= 12, (name, x, y))


@unittest.skipUnless(all(p.exists() for p in _PATHS.values()), "captured frames not present")
class ADragBeginsWhereNothingIsDrawn(unittest.TestCase):
    def test_not_on_a_castle_a_house_or_a_plate(self):
        """Live 2026-12-17 a drag begun at (1169,422), by Lima's castle and a village's house, put a
        stop in and moved nothing."""
        from brain.activities.route_planner import _quiet_start
        from vision.omniparser import parse_fast_cached
        frame = _open("planner_drag_by_a_castle")
        x, y = _quiet_start(frame, list(parse_fast_cached(frame)), (42, 250))
        for mark in ((1110, 322), (1110, 370), (1215, 445), (1220, 630), (1220, 672)):
            self.assertFalse(abs(x - mark[0]) < 45 and abs(y - mark[1]) < 45, ((x, y), mark))


@unittest.skipUnless(all(p.exists() for p in _PATHS.values()), "captured frames not present")
class ThePlannerIsTheWorldMap(unittest.TestCase):
    def test_its_words_do_not_make_it_the_sea(self):
        """"Sailing Routes can be drawn" and "Remaining Supply Count" are two sea-HUD words. Live
        2026-12-17 it read as `sea`, and the map opener tapped the minimap's place on it."""
        from brain.perceive import _classify_nav_state
        for name in ("planner_reads_as_sea", "planner_four_stops", "planner_empty"):
            self.assertEqual(_classify_nav_state(_open(name))["location"], "world_map", name)


if __name__ == "__main__":
    unittest.main()
