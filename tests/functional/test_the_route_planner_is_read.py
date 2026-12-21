"""The game's route planner, read from the frames of the first route planned by hand (2026-12-17):
Port Royal -> Pernambuco -> Ushuaia -> Lima -> Ohlone, and before it a leg drawn red."""
import unittest
from pathlib import Path

from vision.region_detectors import route_planner as rp

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"
_NAMES = ("planner_red_leg", "planner_empty", "planner_first_stop", "planner_third_stop",
          "planner_four_stops", "planner_save_card", "planner_saved", "list_empty_slot",
          "expand_red_gems", "planner_reads_as_sea", "planner_green_leg_by_a_red_number",
          "planner_eleven_days", "planner_drag_by_a_castle", "planner_days_by_the_ship",
          "list_empty_slot_under_a_plate", "list_empty_slot_boxed_with_a_plate",
          "save_card_hint_over_the_field", "stop_chip_over_plates",
          "tab_names_one_level_in", "before_a_tap_between_two_ports",
          "before_the_tap_on_cayenne", "list_four_routes_over_ports", "planner_over_cloud",
          "planner_before_a_zoom", "planner_after_a_zoom", "before_a_tap_on_san_juan", "list_four_routes_at_cayenne",
          "list_over_suez_at_doha", "list_over_the_gulf_after_a_save")
_PATHS = {n: _FRAMES / f"route_{n}.png" for n in _NAMES}


def _open(name):
    from PIL import Image
    return Image.open(_PATHS[name]).convert("RGB")


def _parse(frame):
    from vision.omniparser import parse_fast_cached
    return list(parse_fast_cached(frame))


def _slot(rows):
    return next((e for n, e in rows if "empty slot" in n.lower()), None)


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

    def test_a_stop_whose_chip_lies_over_investment_plates(self):
        """Live 2026-12-18: Kochi's chip lay over two light plates and the stop was missed."""
        disc = rp.last_disc(_open("stop_chip_over_plates"))
        self.assertIsNotNone(disc)
        self.assertTrue(abs(disc[0] - 1180) <= 4 and abs(disc[1] - 506) <= 4, disc)

    def test_a_badge_on_the_sea_covers_no_castle(self):
        """Live 2026-12-18 the San Juan stop went in on the water between two ports."""
        self.assertLess(rp.castle_under(_open("before_a_tap_between_two_ports"), (1142, 373)), 0.08)
        self.assertGreater(rp.castle_under(_open("before_the_tap_on_cayenne"), (1450, 643)), 0.15)

    def test_a_route_is_chosen_by_its_whole_name(self):
        """Live 2026-12-19 `Sailing Route 3` was tapped for `Sailing Route 4`: a 95% match."""
        from brain.activities.world_map import WorldMapActivity
        frame, act = _open("list_four_routes_at_cayenne"), WorldMapActivity()
        act._frame = lambda: frame
        rows = {n: act._find_on_screen(f"Sailing Route {n}", "route") for n in (1, 2, 3, 4, 5)}
        self.assertIsNone(rows.pop(5))
        for n, y in ((2, 149), (1, 210), (3, 268), (4, 328)):
            self.assertAlmostEqual(rows[n][1], y, delta=10)

    def test_a_named_port_is_tapped_on_its_castle_where_two_numbers_touch(self):
        """Live 2026-12-18 San Juan, named at (1210, 545), was tapped at x 1176, between two ports."""
        from types import SimpleNamespace
        from unittest import mock

        from brain.activities.route_planner import RoutePlanning
        frame, tapped = _open("before_a_tap_on_san_juan"), []
        planning = RoutePlanning()
        planning.stops, planning.named = ["Cayenne"], ("San Juan", (1210, 545))
        planning.centred, planning.zoom_steps = True, 9
        with mock.patch("actions.ui.tap_at", lambda x, y, **kw: tapped.append((x, y))), \
                mock.patch("brain.route_stops.next_stops", lambda *a, **k: ["San Juan"]):
            planning.on_planner(mock.Mock(_zoom_was_lost=lambda f: False),
                                SimpleNamespace(to="San Juan", origin="Kochi", leg_days=12), frame, [])
        self.assertGreater(rp.castle_under(frame, tapped[0]), 0.15)

    def test_a_port_is_found_by_its_name_one_level_in(self):
        frame = _open("tab_names_one_level_in")
        els = _parse(frame)
        at = rp.plate_of("San Juan", frame, els)
        self.assertIsNotNone(at)
        self.assertTrue(abs(at[0] - 1200) <= 8 and abs(at[1] - 543) <= 8, at)
        self.assertIsNotNone(rp.plate_of("Santo Domingo", frame, els))
        self.assertIsNone(rp.plate_of("Kochi", frame, els))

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
        self.assertIsNotNone(_slot(rp.route_rows(_parse(_open("list_empty_slot")))))
        rows = [n for n, _ in rp.route_rows(_parse(_open("planner_saved")))]
        self.assertEqual(rows[0], "Sailing Route 1")
        self.assertIsNone(_slot(rp.route_rows(_parse(_open("planner_saved")))))

    def test_the_empty_slot_with_a_plate_showing_through_it(self):
        """Live 2026-12-18: the row read "2.801 Empty Slot", an investment plate behind it."""
        self.assertIsNotNone(_slot(rp.route_rows(_parse(_open("list_empty_slot_under_a_plate")))))

    def test_the_name_field_under_a_hint_boxed_over_the_card(self):
        """Live 2026-12-18: the hint was one box over most of the card, centred on the name."""
        field = rp.save_name_field(_parse(_open("save_card_hint_over_the_field")))
        self.assertEqual(field.label, "Sailing Route 1")

    def test_an_empty_slot_the_parse_lost_is_read_closely(self):
        """Live 2026-12-18: the row and a "451" plate were one box labelled "451"."""
        frame = _open("list_empty_slot_boxed_with_a_plate")
        els = _parse(frame)
        self.assertIsNone(_slot(rp.route_rows(els)))
        slot = _slot(rp.route_rows_read_closely(frame, els))
        self.assertIsNotNone(slot)
        self.assertAlmostEqual(slot.cy, 142, delta=20)
        frame = _open("planner_saved")
        self.assertNotIn("Empty Slot",
                         [n for n, _ in rp.route_rows_read_closely(frame, _parse(frame))])

    def test_every_saved_route_is_read_with_ports_showing_through(self):
        """Live 2026-12-18 at Cayenne: only the last of four was read, and it was deleted."""
        frame = _open("list_four_routes_over_ports")
        rows = rp.route_rows_read_closely(frame, _parse(frame))
        self.assertEqual([n for n, _ in rows], ["Sailing Route 2", "Sailing Route 1",
                                                "Sailing Route 3", "dohto aedinburgh"])

    def test_the_planner_over_cloud_is_the_world_map(self):
        """Live 2026-12-18 its title came back as two labels, and it read as the sea."""
        from vision.screen_classifier import classify_screen
        frame = _open("planner_over_cloud")
        self.assertEqual(classify_screen(frame, _parse(frame)).state, "world_map")

    def test_a_zoom_under_the_news_banner_is_seen(self):
        """Live 2026-12-18 the banner held still over a zoomed map, and it was zoomed again."""
        from vision.region_detectors.map_shift import map_shift
        self.assertNotEqual(map_shift(_open("planner_before_a_zoom"), _open("planner_after_a_zoom")),
                            (0, 0))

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


@unittest.skipUnless(_PATHS["list_over_suez_at_doha"].exists(), "captured frame not present")
class TheListOverACrowdedMap(unittest.TestCase):
    """Live 2026-12-19: ports' names and numbers show through the list, and were read for its rows.
    An empty slot came back as "70", so two routes kept for later were deleted."""

    def _names(self, name):
        frame = _open(name)
        return [n for n, _ in rp.route_rows_read_closely(frame, _parse(frame))]

    def test_the_empty_slot_is_found_among_the_ports_of_suez(self):
        self.assertEqual(self._names("list_over_suez_at_doha"),
                         ["Sailing Route 2", "Sailing Route 1", "Empty Slot", "Sailing Route 4"])

    def test_every_route_is_named_over_the_persian_gulf(self):
        self.assertEqual(self._names("list_over_the_gulf_after_a_save"),
                         [f"Sailing Route {n}" for n in (2, 1, 3, 4)])


if __name__ == "__main__":
    unittest.main()
