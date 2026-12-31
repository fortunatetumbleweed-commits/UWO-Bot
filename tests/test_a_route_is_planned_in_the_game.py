"""A long voyage is planned in the game's route planner: the fewest stops, each one checked.

The chart and the stop picker are real. The planner's steps are driven against a pretend screen:
where the yellow disc of the last stop is, and what its chip says.
"""
from __future__ import annotations

import types
import unittest
from unittest.mock import patch

from PIL import Image

from brain import game_rules
from brain import sea_distance as sd
from brain.activities.route_planner import PlanRoute, RoutePlanning, step
from brain.activities.world_map import ChooseDestination, PlanRoute as MapPlanRoute, WorldMapActivity
from brain.dispatcher import BLOCKED, FINISHED, UNREAD, WORKING, ActivityResult
from brain.route_stops import next_stops


class TheChartKnowsWhatTheGameShowed(unittest.TestCase):
    def test_cape_horn_is_open(self):
        """The picture stopped at Ushuaia's row: Ushuaia to Lima came out 63 days, the game made it 8."""
        self.assertLess(sd.sailing_days(sd.port_position("Ushuaia"), sd.port_position("Lima")), 15)

    def test_the_northwest_passage_and_tacoma_are_closed(self):
        self.assertIsNone(sd.sailing_days(sd.port_position("Nutak"),
                                          sd.port_position("Cambridge Bay")))
        self.assertTrue(sd.is_closed("Tacoma"))
        self.assertFalse(sd.is_closed("Ohlone"))


class TheFewestStops(unittest.TestCase):
    def test_port_royal_to_ohlone_in_three_or_four_legs(self):
        """By hand it took four (2026-12-17); the 20 a day is spared by every stop left out."""
        here, path = "Port Royal", []
        while here != "Ohlone" and len(path) < 8:
            options = next_stops(here, "Ohlone", 12)
            self.assertTrue(options, f"no stop after {here}")
            here = options[0]
            path.append(here)
        self.assertEqual(path[-1], "Ohlone")
        self.assertLessEqual(len(path), 4, path)

    def test_a_closed_port_is_never_offered(self):
        self.assertNotIn("Tacoma", next_stops("Ohlone", "Tacoma", 30))

    def test_what_the_game_says_of_one_leg_narrows_the_next_offers(self):
        """From Buenos Aires the game made Port Royal 16 days against the chart's 16: the Caribbean
        ports it then offered one by one, at 13 to 16 days, are not offered at all (2026-12-17)."""
        from brain.route_stops import reach_from
        reach = reach_from("Buenos Aires", "Port Royal", 16, 12)
        offered = next_stops("Buenos Aires", "Port Royal", 12, reach=reach)
        self.assertTrue(offered)
        for port in ("Santiago de Cuba", "Southside", "Cartagena", "Port Royal"):
            self.assertNotIn(port, offered)

    def test_a_refused_port_is_not_offered_again(self):
        first = next_stops("Port Royal", "Ohlone", 12)
        self.assertNotIn(first[0], next_stops("Port Royal", "Ohlone", 12, refused=[first[0]]))


class TheRedGemSlotAndTheBinAreRefused(unittest.TestCase):
    def test_the_expand_card_is_cancelled(self):
        self.assertEqual(game_rules.answer_dialog(["Ok", "Cancel"], ["Expand", "Currency Used",
                                                                     "1,400"]), "Cancel")

    def test_a_delete_nobody_asked_for_is_cancelled(self):
        self.assertEqual(game_rules.answer_dialog(["Ok", "Cancel"], ["Delete Sailing Route"]),
                         "Cancel")


# ── the planner, against a pretend screen ────────────────────────────────────

def _el(label, x, y, w=190, h=64):
    return types.SimpleNamespace(label=label, x1=x - w // 2, x2=x + w // 2, y1=y - h // 2,
                                 y2=y + h // 2, cx=x, cy=y, element_type="button")


_PLANNER = [_el("Cancel", 940, 1009), _el("Undo", 1139, 1009), _el("Save", 1337, 1009),
            _el("My Location", 250, 1009)]
_CHART = {"A": (1000, 1000), "B": (1200, 1000), "C": (1100, 1000), "D": (1100, 1300)}
_K = 1.98 * 0.352


class _Map:
    """The map activity's zoom and tab, as far as the planner uses them."""
    _zoom = 1.0
    _tick_frame = object()

    def __init__(self):
        self.zooms = []

    def _set_zoom(self, level, frame, why):
        self.zooms.append(level)
        self._zoom = level

    def _zoom_was_lost(self, frame):
        return False

    def _ensure_tab(self, tab, goal):
        return True

    def _to_invest_mode(self, mode):
        return ""


class _Screen:
    """What the planner shows: a disc where the game drew the last stop, with its chip."""

    def __init__(self, legs):
        self.legs = legs              # port -> (days, sailable): what the game says of each leg
        self.stops = []               # discs, oldest first
        self.taps = []
        self.offers = {"A": ["B", "C"], "C": ["D"]}

    def tap_at(self, x, y, *, why="", **_):
        self.taps.append(("tap", (x, y), why))
        for name, (px, py) in _CHART.items():
            sx, sy = 1200 + (px - 1000) * _K, 540 + (py - 1000) * _K - 32
            label = _label_one_level_in(name)
            if (abs(sx - x) < 5 and abs(sy - y) < 5) or (label.cx, label.cy) == (x, y):
                self.stops.append((name, (round(sx), round(sy))))

    def level(self):
        z = [t[1] for t in self.taps if t[0] == "zoom"]
        return z.count("in") - z.count("out")

    def tap_element(self, e, *, why="", **_):
        self.taps.append(("press", e.label, why))
        if e.label == "Undo" and self.stops:
            self.stops.pop()

    def last_disc(self, frame, ignore=()):
        if not self.stops:
            return None
        x, y = self.stops[-1][1]
        k = 0.352 if self.level() == 1 else 1.0
        return (round(1200 + (x - 1200) / k), round(540 + (y - 540) / k))

    def name_label(self, name, frame, els):
        return _label_one_level_in(name)

    def resupplies(self, els):
        return len(self.stops) - 1 if self.stops else None

    def plate_of(self, name, frame, els):
        return _named_one_level_in(name, frame, els)

    def leg_days(self, frame, at, ocr=None):
        return self.legs[self.stops[-1][0]][0]

    def leg_is_sailable(self, frame, at):
        return self.legs[self.stops[-1][0]][1]


def _named_one_level_in(name, frame, els):
    """Where the map one level in draws `name`'s number: 1/0.352 further out, and nearer its castle."""
    px, py = _CHART[name]
    return (1200 + (px - 1000) * _K / 0.352, 540 + ((py - 1000) * _K - 20) / 0.352)


def _label_one_level_in(name):
    x, y = _named_one_level_in(name, None, None)
    return types.SimpleNamespace(cx=round(x) + 30, cy=round(y) - 51)


def _plan(screen, goal, steps=60, after_the_card=0, castle=0.3):
    planning, act = RoutePlanning(), _Map()
    frame = Image.new("RGB", (2400, 1080), (60, 80, 60))
    rp = "vision.region_detectors.route_planner"
    rpa = "brain.activities.route_planner"
    with patch("actions.ui.tap_at", screen.tap_at), \
            patch("actions.ui.tap_element", screen.tap_element), \
            patch("actions.ui.zoom_map_in", lambda **kw: screen.taps.append(("zoom", "in", kw.get("why")))), \
            patch("actions.ui.zoom_map_out", lambda **kw: screen.taps.append(("zoom", "out", kw.get("why")))), \
            patch(f"{rp}.plate_of", screen.plate_of), \
            patch(f"{rp}.name_label", screen.name_label), \
            patch(f"{rp}.resupplies", screen.resupplies), \
            patch(f"{rp}.castle_under", lambda frame, at: castle), \
            patch(f"{rpa}._ZOOM_SAFE", (0.13, 0.17, 0.78, 0.80)), \
            patch(f"{rp}.last_disc", screen.last_disc), \
            patch(f"{rp}.leg_days", screen.leg_days), \
            patch(f"{rp}.leg_is_sailable", screen.leg_is_sailable), \
            patch("brain.sea_distance.port_position", _CHART.get), \
            patch("brain.route_stops.next_stops",
                  lambda here, to, days, refused=(), reach=None: [n for n in screen.offers.get(here, ())
                                                      if n not in refused]):
        for _ in range(steps):
            result = step(planning, act, goal, frame, _PLANNER)
            if result.status != WORKING or ("press", "Save", f"route: save the "
                                            f"{len(planning.stops)} stops to {goal.to}") in screen.taps:
                planning.saved = bool(after_the_card)
                for _ in range(after_the_card):          # the card answered, the planner lingers
                    result = step(planning, act, goal, frame, _PLANNER)
                return planning, result, act
    return planning, result, act


class ThePlannerChecksEachStop(unittest.TestCase):
    def test_a_leg_too_long_is_taken_back_and_the_next_port_tried(self):
        screen = _Screen({"B": (14, True), "C": (9, True), "D": (10, True)})
        planning, result, act = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(planning.stops, ["C", "D"])
        self.assertEqual(planning.days, [9, 10])
        self.assertIn(("press", "Undo"), [t[:2] for t in screen.taps])
        self.assertEqual(act.zooms[:2], [1.0, 1.98 * 0.352 / 1.98])

    def test_a_red_leg_is_taken_back_however_short(self):
        screen = _Screen({"B": (5, False), "C": (9, True), "D": (10, True)})
        planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(planning.stops, ["C", "D"])
        self.assertEqual(planning.refused["A"], ["B"])

    def test_a_tap_that_adds_nothing_is_tried_once_more_then_passed_over(self):
        screen = _Screen({"C": (9, True), "D": (10, True)})
        real = screen.tap_at
        screen.tap_at = lambda x, y, **kw: (screen.taps.append(("tap", (x, y), kw.get("why")))
                                            if "add B" in kw.get("why", "") else real(x, y, **kw))
        planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(sum("add B" in (t[2] or "") for t in screen.taps), 2)
        self.assertEqual(planning.stops, ["C", "D"])

    def test_a_covered_badge_is_vouched_for_by_the_resupply_count(self):
        """Live 2026-12-21: Calais's cost tag covered Antwerp's badge, a day away."""
        screen = _Screen({"C": (9, True), "D": (91, True)})       # 91: the chip misread
        screen.offers = {"A": ["C"], "C": ["D"]}
        shown = screen.last_disc
        screen.last_disc = lambda frame, ignore=(): None if len(screen.stops) > 1 else shown(frame)
        with patch("vision.region_detectors.route_planner.resupplies",
                   lambda els: len(screen.stops) - 1 if screen.stops else None), \
                patch("brain.sea_distance.sailing_days", lambda a, b: 1.2):
            planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(planning.stops, ["C", "D"])
        self.assertEqual(planning.days, [9, 1])
        self.assertEqual(sum("add D" in (t[2] or "") for t in screen.taps), 1)

    def test_an_undo_is_pressed_once_when_the_good_stop_is_out_of_view(self):
        """Live 2026-12-17: Buenos Aires's disc was out of view once the map had moved to Port Royal,
        its absence read as a failed Undo, and two more Undos took back the two good stops."""
        screen = _Screen({"C": (9, True), "B": (14, True), "D": (10, True)})
        screen.offers = {"A": ["C"], "C": ["B", "D"]}
        shown = screen.last_disc
        screen.last_disc = lambda frame, ignore=(): (
            None if any("add B" in (t[2] or "") for t in screen.taps)
            and screen.stops and screen.stops[-1][0] == "C" else shown(frame))
        planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(sum(t[:2] == ("press", "Undo") for t in screen.taps), 1)
        self.assertEqual(planning.stops, ["C", "D"])

    def test_each_port_is_found_by_its_name_before_it_is_tapped(self):
        """Live 2026-12-18 the chart put San Juan as near Santo Domingo, and the tap went between."""
        screen = _Screen({"C": (9, True), "D": (10, True)})
        screen.offers = {"A": ["C"], "C": ["D"]}
        with patch.object(RoutePlanning, "_predict",
                          lambda self, name, frame: (1200 + (_CHART[name][0] - 1000) * _K + 35,
                                                     540 + (_CHART[name][1] - 1000) * _K)):
            planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(planning.stops, ["C", "D"])
        kinds = [t[:2] for t in screen.taps]
        self.assertLess(kinds.index(("zoom", "in")), next(i for i, t in enumerate(screen.taps)
                                                          if t[0] == "tap"))

    def test_days_that_cannot_be_read_are_taken_from_the_chart_when_short(self):
        """Live 2026-12-20: Ceylon's resupply cost lay over Kochi's chip, a day away; the unread
        leg was taken for a long one and the route could not be planned."""
        screen = _Screen({"B": (None, True), "D": (10, True)})
        screen.offers = {"A": ["B"], "B": ["D"]}
        with patch("brain.sea_distance.sailing_days", lambda a, b: 1.4):
            planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(planning.stops[:1], ["B"])
        self.assertEqual(planning.days[:1], [1])

    def test_days_that_cannot_be_read_on_a_long_leg_are_taken_back(self):
        screen = _Screen({"B": (None, True), "C": (9, True), "D": (10, True)})
        with patch("brain.sea_distance.sailing_days", lambda a, b: 20.0):
            planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertNotIn("B", planning.stops)

    def test_a_5_read_as_an_s_is_a_5(self):
        frame = Image.new("RGB", (2400, 1080), (30, 30, 30))
        from vision.region_detectors import route_planner as rp
        self.assertEqual(rp.leg_days(frame, (1170, 501), ocr=lambda img, min_conf=0.3: [("Sd",)]), 5)
        self.assertEqual(rp.leg_days(frame, (1192, 499), ocr=lambda img, min_conf=0.3: [("8c",)]), 8)

    def test_a_chip_covered_past_its_flag_still_marks_the_stop(self):
        """The resupply tag of the stop before lies over the new chip from the flag on."""
        import numpy as np
        from vision.region_detectors import route_planner as rp
        rgb = np.full((1080, 2400, 3), 150, dtype=np.int16)
        rgb[495:507, 1190:1214] = 20                 # the flag's dark chip, beside the disc
        self.assertFalse(rp._chip_is_dark(rgb, 1170, 501), "dark with no flag is an icon's rim")
        rgb[497:505, 1200:1210] = 255                # the white flag on it
        self.assertTrue(rp._chip_is_dark(rgb, 1170, 501))
        rgb[495:507, 1190:1220] = 150
        self.assertFalse(rp._chip_is_dark(rgb, 1170, 501))

    def test_hidden_days_are_read_one_level_in(self):
        """The user, 2026-12-21: zoom in to separate what covers what, before asking the chart."""
        screen = _Screen({"C": (9, True), "D": (3, True)})
        screen.offers = {"A": ["C"], "C": ["D"]}
        shown = screen.last_disc

        def is_in():
            return [t[1] for t in screen.taps if t[0] == "zoom"][-1:] == ["in"]

        def last_disc(frame, ignore=()):
            if len(screen.stops) < 2 or not is_in():
                return None if len(screen.stops) > 1 else shown(frame)
            x, y = screen.stops[-1][1]
            return (1200 + (x - 1200) / 0.352, 540 + (y - 540) / 0.352)

        screen.last_disc = last_disc
        with patch("vision.region_detectors.route_planner.resupplies",
                   lambda els: len(screen.stops) - 1 if screen.stops else None), \
                patch("brain.sea_distance.sailing_days", lambda a, b: 1.2):
            planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual((planning.stops, planning.days), (["C", "D"], [9, 3]))

    def test_ports_whose_names_cover_their_numbers_are_crowded(self):
        """Live 2026-12-21: Antwerp among Dover and London, no number in sight."""
        from types import SimpleNamespace as E

        from vision.region_detectors import route_planner as rp
        antwerp = E(label="Antwerp", cx=1248, cy=414)
        self.assertTrue(rp.crowded((1218, 465), [antwerp, E(label="Dova", cx=1135, cy=394)]))
        self.assertFalse(rp.crowded((1218, 465), [antwerp, E(label="Dublin", cx=780, cy=130)]))

    def test_a_crowded_port_is_tapped_by_its_name_one_level_in(self):
        """User, 2026-12-20: where ports crowd, zoom in and tap the name. A tap there that adds
        nothing is made again by the name, never on a castle that may be another port's."""
        screen = _Screen({"C": (9, True), "D": (10, True)})
        screen.offers = {"A": ["C"], "C": ["D"]}
        self._swallow_the_first_tap(screen)
        with patch("vision.region_detectors.route_planner.crowded", lambda at, els: True):
            planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(planning.stops, ["C", "D"])
        taps = [t for t in screen.taps if t[0] == "tap"]
        self.assertEqual(len(taps), 3)
        self.assertTrue(all("by its name" in t[2] for t in taps))

    def _swallow_the_first_tap(self, screen):
        real, swallowed = screen.tap_at, []

        def tap_at(x, y, **kw):
            real(x, y, **kw)
            if not swallowed:
                swallowed.append(screen.stops.pop())

        screen.tap_at = tap_at

    def test_a_port_standing_alone_is_tried_again_on_its_castle(self):
        screen = _Screen({"C": (9, True), "D": (10, True)})
        screen.offers = {"A": ["C"], "C": ["D"]}
        self._swallow_the_first_tap(screen)
        planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(planning.stops, ["C", "D"])
        taps = [t for t in screen.taps if t[0] == "tap"]
        self.assertEqual(["by its name" in t[2] for t in taps], [True, False, True])

    def test_a_stop_plainly_good_is_taken_zoomed_in_and_the_next_one_from_there(self):
        """User, 2026-12-26: the ports stand apart one level in, so why zoom out to set each stop?"""
        screen = _Screen({"C": (9, True), "D": (10, True)})
        screen.offers = {"A": ["C"], "C": ["D"]}
        planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual((planning.stops, planning.days), (["C", "D"], [9, 10]))
        self.assertEqual([t[1] for t in screen.taps if t[0] == "zoom"], ["in"])
        self.assertEqual([t[0] for t in screen.taps][-4:], ["zoom", "tap", "tap", "press"])

    def test_a_next_port_further_off_is_reached_from_further_out(self):
        screen = _Screen({"C": (9, True), "D": (10, True)})
        screen.offers = {"A": ["C"], "C": ["D"]}
        planning, real = None, RoutePlanning._predict
        # D is out of the middle until a drag has brought it there
        far = lambda self, name, frame: ((2300, 540) if name == "D" and not self.drags
                                         else real(self, name, frame))
        with patch.object(RoutePlanning, "_predict", far), patch.object(RoutePlanning, "_measure"), \
                patch("actions.ui.drag", lambda *a, **kw: screen.taps.append(("drag", screen.level()))):
            planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(planning.stops, ["C", "D"])
        self.assertEqual([t for t in screen.taps if t[0] == "drag"], [("drag", 0)])

    def test_a_red_leg_zoomed_in_is_judged_from_further_out(self):
        screen = _Screen({"B": (9, True), "C": (9, True), "D": (10, True)})
        screen.leg_is_sailable = lambda frame, at: (screen.stops[-1][0] != "B" if screen.level() == 0
                                                    else None)
        planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(planning.stops, ["C", "D"])
        self.assertEqual([t[1] for t in screen.taps if t[0] == "press"].count("Undo"), 1)

    def test_a_count_that_did_not_go_up_is_not_a_stop(self):
        """The badge seen zoomed in can be the stop before's, when the new tap missed."""
        planning, frame = RoutePlanning(), Image.new("RGB", (2400, 1080))
        planning.stops, planning.trying, planning.tap_frame = ["C"], ("D", (1200, 540)), frame
        rp = "vision.region_detectors.route_planner"
        for count, goes_in in ((0, False), (None, False), (1, True)):
            planning.trying, planning.stops = ("D", (1200, 540)), ["C"]
            with patch(f"{rp}.last_disc", lambda f: (1200, 540)), \
                    patch(f"{rp}.leg_days", lambda f, d: 1), \
                    patch(f"{rp}.leg_is_sailable", lambda f, d: True), \
                    patch(f"{rp}.castle_under", lambda f, d: 0.3), \
                    patch(f"{rp}.resupplies", lambda els: count), \
                    patch("brain.route_stops.position", _CHART.get):
                self.assertEqual(planning._goes_in_close_up(
                    PlanRoute(to="D", origin="A", leg_days=12), frame, []), goes_in, count)

    def test_a_stop_on_the_sea_is_taken_back(self):
        screen = _Screen({"C": (9, True), "D": (10, True)})
        screen.offers = {"A": ["C"], "C": ["D"]}
        planning, result, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12), castle=0.0)
        self.assertEqual(planning.stops, [])
        self.assertIn(("press", "Undo"), [t[:2] for t in screen.taps])

    def test_a_map_that_did_not_move_is_believed(self):
        """Live 2026-12-17 the map stopped at the edge of the world short of Valparaíso; taking the
        asked move over the read (0, 0) put the reckoning 430 px out and the taps hit land."""
        planning = RoutePlanning()
        planning.anchor = ((1200, 540), (0, 0))
        planning.dragged, planning.moving = object(), (0, -430)
        with patch("vision.region_detectors.map_shift.map_shift", lambda a, b: (0, 0)), \
                patch.object(RoutePlanning, "_reanchor", lambda self, frame: None):
            planning._measure(None)
        self.assertEqual(planning.anchor[0], (1200, 540))
        self.assertTrue(planning.at_edge)

    def test_a_stop_a_drag_put_in_is_seen(self):
        """The count is one fewer than the stops from two up; with none, any disc is a stray."""
        rp = "vision.region_detectors.route_planner"
        planning = RoutePlanning()
        planning.stops = ["C", "B"]
        for count, stray in ((1, False), (2, True), (None, False)):
            with patch(f"{rp}.resupplies", lambda els, c=count: c):
                self.assertEqual(planning._stray(None, []), stray, count)
        planning.stops = []
        for disc, stray in (((900, 400), True), (None, False)):
            with patch(f"{rp}.last_disc", lambda frame, ignore=(), d=disc: d):
                self.assertEqual(planning._stray(None, []), stray, disc)

    def test_the_map_is_put_in_the_mode_that_draws_the_numbers_first(self):
        """In `Momentum` mode the ports have no numbers, so the reckoning was not put right and both
        taps missed Cambridge Bay's castle (live 2026-12-31)."""
        planning, act, frame = RoutePlanning(), _Map(), Image.new("RGB", (2400, 1080))
        todo = ["opened the map's modes", "picked Invest mode", ""]
        act._to_invest_mode = lambda mode: todo.pop(0)
        goal = PlanRoute(to="C", origin="A")
        did = [planning.on_planner(act, goal, frame, _PLANNER).observed["did"] for _ in range(3)]
        self.assertEqual(did, ["opened the map's modes", "picked Invest mode", "set the map's zoom"])
        self.assertEqual(act.zooms, [1.0])

    def test_save_is_pressed_once(self):
        """Live 2026-12-17 a second Save, pressed as the planner gave way to the route list, landed
        on "Go to City" and put the fleet to sea."""
        screen = _Screen({"C": (9, True), "D": (10, True)})
        screen.offers = {"A": ["C"], "C": ["D"]}
        _, result, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12), after_the_card=3)
        self.assertEqual(sum(t[:2] == ("press", "Save") for t in screen.taps), 1)
        self.assertEqual(result.status, WORKING)

    def test_nowhere_to_go_is_blocked_not_guessed(self):
        screen = _Screen({"B": (14, True), "C": (14, True)})
        _, result, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))
        self.assertEqual(result.status, BLOCKED)


class PlacesThatCoverEachOtherAreSeparated(unittest.TestCase):
    """User, 2026-12-22: zoom in to separate the places, and then select. Live that day the name of
    Lusitanian Village lay over Porto's one level in, and its house over Porto's castle further out."""

    def _plan(self, unchanged=(), deep_safe=(0, 0, 1, 1), steps=60):
        screen = _Screen({"C": (9, True), "D": (3, True)})
        screen.offers = {"A": ["C"], "C": ["D"]}
        levels, real = [], screen.tap_at
        still = list(unchanged)

        def level():
            z = [t[1] for t in screen.taps if t[0] == "zoom"]
            return z.count("in") - z.count("out")

        def tap_at(x, y, **kw):
            if (x, y) == (777, 333):
                levels.append(level())
                screen.taps.append(("tap", (x, y), kw.get("why")))
                px, py = _named_one_level_in("D", None, None)
                screen.stops.append(("D", (round(1200 + (px - 1200) * 0.352),
                                           round(540 + (py - 540) * 0.352) - 12)))
                return
            real(x, y, **kw)

        def plate_of(name, frame, els):
            at = _named_one_level_in(name, frame, els)
            if name != "D":
                return at
            return (1200 + (at[0] - 1200) * 3.07, 540 + (at[1] - 540) * 3.07) if level() >= 2 else None

        label = screen.name_label
        screen.name_label = lambda name, frame, els: (
            types.SimpleNamespace(cx=777, cy=333) if name == "D" else label(name, frame, els))
        screen.tap_at, screen.plate_of = tap_at, plate_of
        rp, rpa = "vision.region_detectors.route_planner", "brain.activities.route_planner"
        with patch(f"{rpa}._DEEP_SAFE", deep_safe), \
                patch(f"{rpa}._unchanged", lambda a, b: still.pop(0) if still else False), \
                patch("actions.ui.drag", lambda *a, **kw: screen.taps.append(("drag", a, kw.get("why")))):
            planning, _, _ = _plan(screen, PlanRoute(to="D", origin="A", leg_days=12), steps=steps)
        return planning, screen, levels, level()

    def test_it_goes_to_the_closest_level_and_taps_the_name_there(self):
        planning, _, levels, end = self._plan()
        self.assertEqual(planning.stops, ["C", "D"])
        self.assertEqual((levels, end, planning.short), ([2], 1, False))

    def test_the_port_is_brought_to_the_middle_first(self):
        _, screen, _, _ = self._plan(deep_safe=(0.499, 0.499, 0.501, 0.501), steps=16)
        self.assertIn("route: bring D into view", [t[2] for t in screen.taps if t[0] == "drag"])

    def test_a_zoom_that_was_swallowed_is_made_again(self):
        _, screen, _, _ = self._plan(unchanged=[True])
        self.assertIn("route: the last zoom changed nothing", [t[2] for t in screen.taps])


class ADestinationThatCannotBeNamed(unittest.TestCase):
    """Live 2026-12-22: Lusitanian Village's name covered Porto's, one level in, and the mission
    ended in Kozhikode with Lisboa, two days from Porto, already in the route."""

    def _plan(self, days_left):
        screen = _Screen({"B": (9, True), "C": (9, True), "D": (3, True)})
        screen.offers = {"A": ["B"], "B": ["C"], "C": ["D"]}
        screen.plate_of = lambda name, frame, els: (
            None if name == "D" else _named_one_level_in(name, frame, els))
        with patch("brain.route_stops.position", _CHART.get), \
                patch("brain.sea_distance.sailing_days", lambda a, b: days_left):
            return _plan(screen, PlanRoute(to="D", origin="A", leg_days=12)), screen

    def test_the_route_is_saved_a_leg_short_of_it(self):
        (planning, result, _), screen = self._plan(3)
        self.assertEqual(planning.stops, ["B", "C"])
        self.assertIn("Save", [t[1] for t in screen.taps])

    def test_not_when_the_last_leg_is_beyond_the_supplies(self):
        (_, result, _), screen = self._plan(13)
        self.assertEqual(result.status, BLOCKED)
        self.assertNotIn("Save", [t[1] for t in screen.taps])


class ARouteEndsAtAVillage(unittest.TestCase):
    """User, 2026-12-25: the route view has villages too."""

    def test_the_village_goes_in_as_the_last_stop(self):
        screen = _Screen({"C": (9, True), "V": (4, True)})
        screen.offers = {"A": ["C"], "C": ["V"]}
        chart = {**_CHART, "V": (1100, 1200)}
        named = lambda name, frame, els: (1200 + (chart[name][0] - 1000) * _K / 0.352,
                                          540 + ((chart[name][1] - 1000) * _K - 20) / 0.352)
        with patch.dict(_CHART, chart), \
                patch("brain.sea_distance.village_position", {"V": chart["V"]}.get), \
                patch("brain.route_stops.is_village", lambda name: name == "V"), \
                patch("brain.route_stops.days_to_a_harbour", lambda name: 1.0), \
                patch("brain.activities.route_planner._VILLAGE_AT", (0, 0)), \
                patch("vision.region_detectors.route_planner.village_plate_of", named):
            planning, _, _ = _plan(screen, PlanRoute(to="V", origin="A", leg_days=12), castle=0.06)
        self.assertEqual(planning.stops[-1:], [])          # a port on 6% white is on the sea

        screen = _Screen({"V": (4, True)})
        screen.offers = {"A": ["V"]}
        with patch.dict(_CHART, chart), \
                patch("brain.sea_distance.village_position", {"V": chart["V"]}.get), \
                patch("brain.route_stops.is_village", lambda name: name == "V"), \
                patch("brain.route_stops.days_to_a_harbour", lambda name: 1.0), \
                patch("brain.activities.route_planner._VILLAGE_AT", (0, 0)), \
                patch("vision.region_detectors.route_planner.village_plate_of", named):
            planning, _, _ = _plan(screen, PlanRoute(to="V", origin="A", leg_days=12), castle=0.06)
        self.assertEqual((planning.stops, planning.days), (["V"], [4]))


class AKnownRouteIsPlannedFromItsStops(unittest.TestCase):
    """User, 2026-12-19: save the stops, so a route that was deleted is rebuilt faster."""

    def _with_known(self, stops, screen):
        with patch("brain.activities.route_planner._bot_routes_file",
                   lambda: {"stops": {"A -> D": stops}}):
            return _plan(screen, PlanRoute(to="D", origin="A", leg_days=12))[0]

    def test_its_stops_are_placed_without_trying_another_port(self):
        screen = _Screen({"B": (14, True), "C": (9, True), "D": (10, True)})
        planning = self._with_known(["C", "D"], screen)
        self.assertEqual(planning.stops, ["C", "D"])
        self.assertNotIn("add B", " ".join(str(t[2]) for t in screen.taps if len(t) > 2))

    def test_a_stop_that_no_longer_does_falls_back_to_the_search(self):
        screen = _Screen({"B": (14, True), "C": (9, True), "D": (10, True)})
        planning = self._with_known(["B", "D"], screen)
        self.assertEqual(planning.stops, ["C", "D"])
        self.assertEqual(planning.refused["A"], ["B"])

    def test_the_stops_are_saved_by_leg_and_outlive_the_route(self):
        import json
        import tempfile
        from pathlib import Path
        from brain.activities import route_planner as rpl
        with tempfile.TemporaryDirectory() as d, \
                patch.object(rpl, "_BOT_ROUTES", Path(d) / "routes.json"):
            planning = RoutePlanning()
            planning.name, planning.stops, planning.days = "Sailing Route 1", ["C", "D"], [9, 10]
            row = [_el("Sailing Route 1", 410, 140, w=526)]
            self.assertEqual(planning.on_list(PlanRoute(to="D", origin="A"), row).status, FINISHED)
            rpl._write_bot_routes([], {})                       # the route is deleted
            self.assertEqual(json.loads(rpl._BOT_ROUTES.read_text())["routes"], [])
            self.assertEqual(rpl.known_stops("A", "D"), ["C", "D"])
            self.assertEqual(rpl.known_stops("B", "D"), [], "a route is planned from its port")


class TheSlot(unittest.TestCase):
    def _list(self, names):
        return [_el(n, 410, 140 + 62 * i, w=526) for i, n in enumerate(names)]

    def test_the_route_is_finished_once_the_list_shows_it(self):
        planning = RoutePlanning()
        planning.name, planning.stops, planning.days = "Sailing Route 1", ["C", "D"], [9, 10]
        with patch("brain.activities.route_planner._write_bot_routes") as wrote:
            result = planning.on_list(PlanRoute(to="D", origin="A"),
                                      self._list(["Sailing Route 1", "san to london"]))
        self.assertEqual(result.status, FINISHED)
        self.assertEqual(result.observed["route"], "Sailing Route 1")
        self.assertIn("Sailing Route 1", wrote.call_args[0][0])

    def test_a_name_the_card_did_not_give_is_the_new_row(self):
        """Live 2026-12-17 the save card's name read None, the saved route was not known for the
        bot's, and the run ended with "every saved route is the user's"."""
        planning = RoutePlanning()
        planning.saved, planning.name = True, None
        planning.before = ["Empty Slot", "san to london", "ea suetz", "jakatalondon"]
        with patch("brain.activities.route_planner._write_bot_routes") as wrote:
            result = planning.on_list(PlanRoute(to="D", origin="A"), self._list(
                ["Sailing Route 1", "san to london", "ea suetz", "jakatalondon"]))
        self.assertEqual(result.status, FINISHED)
        self.assertEqual(result.observed["route"], "Sailing Route 1")
        self.assertIn("Sailing Route 1", wrote.call_args[0][0])

    def test_a_row_misread_before_does_not_make_an_old_route_the_new_one(self):
        """Live 2026-12-25: Route 1 was read as a second Route 2 before the planner opened, and the
        new Route 2 was then recorded as Route 1, the way to Hangzhou."""
        planning = RoutePlanning()
        with patch("actions.ui.tap_element"):
            planning.on_list(PlanRoute(to="D", origin="A"), self._list(
                ["Empty Slot", "Sailing Route 2", "Sailing Route 4", "Sailing Route 3"]))
        planning.saved, planning.name = True, "Sailing Route 2"
        with patch("brain.activities.route_planner._write_bot_routes"):
            result = planning.on_list(PlanRoute(to="D", origin="A"), self._list(
                ["Sailing Route 2", "Sailing Route 1", "Sailing Route 4", "Sailing Route 3"]))
        self.assertEqual(result.observed["route"], "Sailing Route 2")

    def test_the_new_row_outranks_a_card_misread_as_another_route(self):
        """Live 2026-12-19: "Sailing Route 2" and its typing cursor read as 4, a route already kept."""
        planning = RoutePlanning()
        planning.saved, planning.name = True, "Sailing Route 4"
        planning.before = ["Empty Slot", "Sailing Route 1", "Sailing Route 3", "Sailing Route 4"]
        with patch("brain.activities.route_planner._write_bot_routes"):
            result = planning.on_list(PlanRoute(to="D", origin="A"), self._list(
                ["Sailing Route 2", "Sailing Route 1", "Sailing Route 3", "Sailing Route 4"]))
        self.assertEqual(result.observed["route"], "Sailing Route 2")

    def test_a_piece_of_a_known_name_is_not_the_new_row(self):
        """Live 2026-12-19, over the Persian Gulf: "Sailing Route 1" read "Route", 4 not at all."""
        planning = RoutePlanning()
        planning.saved, planning.name = True, "Sailing Route 4"
        planning.before = ["Empty Slot", "Sailing Route 1", "Sailing Route 3", "Sailing Route 4"]
        with patch("brain.activities.route_planner._write_bot_routes"):
            result = planning.on_list(PlanRoute(to="D", origin="A"), self._list(
                ["Sailing Route 2", "Route", "Sailing Route 3"]))
        self.assertEqual(result.observed["route"], "Sailing Route 2")

    def test_nothing_is_deleted_once_save_was_pressed(self):
        planning = RoutePlanning()
        planning.saves, planning.name = 1, None
        planning.before = ["Empty Slot", "Sailing Route 1", "Sailing Route 3"]
        taps = []
        with patch("brain.activities.route_planner.bot_routes",
                   lambda: ["Sailing Route 1", "Sailing Route 3"]), \
                patch("actions.ui.tap_at", lambda x, y, **kw: taps.append(kw["why"])):
            result = planning.on_list(PlanRoute(to="D", origin="A"), self._list(
                ["Sailing Route 1", "Sailing Route 3"]))
        self.assertEqual(taps, [])
        self.assertEqual(result.status, UNREAD)

    def test_a_card_answered_by_someone_else_still_saves(self):
        """Live 2026-12-18: the save card came up over a screen read as unknown and the dispatcher
        answered it. Save had been pressed; the new row is the route, and it is not deleted."""
        planning = RoutePlanning()
        planning.saves, planning.name = 1, None
        planning.before = ["Empty Slot", "san to london", "ea suetz", "jakatalondon"]
        taps = []
        with patch("brain.activities.route_planner._write_bot_routes"), \
                patch("brain.activities.route_planner.bot_routes", lambda: ["Sailing Route 1"]), \
                patch("actions.ui.tap_at", lambda x, y, **kw: taps.append(kw["why"])):
            result = planning.on_list(PlanRoute(to="D", origin="A"), self._list(
                ["Sailing Route 1", "san to london", "ea suetz", "jakatalondon"]))
        self.assertEqual(result.status, FINISHED)
        self.assertEqual(result.observed["route"], "Sailing Route 1")
        self.assertEqual(taps, [])

    def test_a_route_that_appeared_since_the_planner_opened_is_never_deleted(self):
        planning = RoutePlanning()
        planning.before = ["Empty Slot", "san to london"]
        taps = []
        with patch("brain.activities.route_planner.bot_routes",
                   lambda: ["Sailing Route 1", "san to london"]), \
                patch("actions.ui.tap_at", lambda x, y, **kw: taps.append(kw["why"])):
            planning.on_list(PlanRoute(to="D"), self._list(["Sailing Route 1", "san to london"]))
        self.assertEqual(len(taps), 1)
        self.assertIn("san to london", taps[0])

    def test_only_a_route_this_bot_saved_is_deleted(self):
        taps = []
        with patch("brain.activities.route_planner.bot_routes", lambda: ["Sailing Route 1"]), \
                patch("actions.ui.tap_at", lambda x, y, **kw: taps.append(kw["why"])):
            mine = RoutePlanning().on_list(PlanRoute(to="D"),
                                           self._list(["Sailing Route 1", "san to london"]))
            theirs = RoutePlanning().on_list(PlanRoute(to="D"),
                                             self._list(["san to london", "ea suetz"]))
        self.assertEqual(mine.status, WORKING)
        self.assertIn("Sailing Route 1", taps[0])
        self.assertEqual(theirs.status, BLOCKED)
        self.assertEqual(len(taps), 1)


class TheMapServesIt(unittest.TestCase):
    def test_the_goal_is_the_map_activitys(self):
        self.assertIs(PlanRoute, MapPlanRoute)
        self.assertIn(PlanRoute, WorldMapActivity.GOALS)


class ADetourDoesNotStartThePlanningOver(unittest.TestCase):
    """Live 2026-12-18: the route was saved, a consult sent the map another goal, and on the
    way back a fresh planner saw the next Empty Slot and planned the leg again."""

    def test_the_planning_for_a_leg_outlives_another_goal(self):
        act, seen = WorldMapActivity(), []
        goal = PlanRoute(to="Edinburgh", origin="Doha")
        with patch("brain.activities.world_map.plan_route_step",
                   lambda planning, *a: seen.append(planning) or
                   ActivityResult(WORKING, {}, detail="")), \
                patch.object(act, "_frame", lambda state: None), \
                patch("vision.omniparser.parse_fast_cached", lambda f: []):
            act.work(goal, types.SimpleNamespace(state="world_map"))
            act._goal_key = ("ChooseDestination", "Edinburgh", "port", None, None, None)
            act.work(goal, types.SimpleNamespace(state="world_map"))
            act.work(PlanRoute(to="Hangzhou", origin="Cape Town"),
                     types.SimpleNamespace(state="world_map"))
        self.assertIs(seen[0], seen[1], "the same leg keeps its planning")
        self.assertIsNot(seen[1], seen[2], "another leg starts its own")


class AFleetStoppedOnARouteMakesForThePort(unittest.TestCase):
    def test_the_course_is_set_for_the_port_not_the_route(self):
        """Live 2026-12-18 the route to San Juan ran out on the sea just short of it."""
        from brain.activities.world_map import ChooseDestination
        from brain.dispatcher import BLOCKED
        from brain.route_runner import RouteRunner
        from brain.sail_runner import SailRunner
        runner = RouteRunner(to="San Juan", route="Sailing Route 3")
        runner._voyage = SailRunner("Sailing Route 3", kind="route")
        runner._voyage._course_set = True
        sea = types.SimpleNamespace(state="sea", port=None)
        runner.next_goal(None, sea)
        goal = runner.next_goal(ActivityResult(BLOCKED, {"moving": False}), sea)
        self.assertEqual(goal, ChooseDestination(where="San Juan", kind="port"))


class AnArrivalWithNoNameReadIsLookedAt(unittest.TestCase):
    """Live 2026-12-18: in at Kochi on the arrival card, no name read, and the mission ended
    with "ashore at None, not Kochi"."""

    def _arrived(self, port):
        from brain.route_runner import RouteRunner
        from brain.sail_runner import ARRIVED
        runner = RouteRunner(to="Kochi", canals=False)
        runner._voyage = types.SimpleNamespace(status=ARRIVED, port=port, reason="",
                                               next_goal=lambda r, s: None)
        return runner

    def test_it_reads_the_name_then_judges(self):
        from brain.activities.sea import ArriveAshore
        from brain.route_runner import DONE
        runner = self._arrived(None)
        goal = runner.next_goal(None, types.SimpleNamespace(state="transient", port=None))
        self.assertIsInstance(goal, ArriveAshore)
        self.assertIsNone(runner.next_goal(ActivityResult(FINISHED, {}),
                                           types.SimpleNamespace(state="port_overworld",
                                                                 port="Kochi")))
        self.assertEqual(runner.status, DONE)

    def test_a_card_and_a_level_up_notice_are_looked_past(self):
        """Live 2026-12-20, Hangzhou: the arrival card twice, then "Adventure LV Increase"."""
        from brain.activities.sea import ArriveAshore
        from brain.dispatcher import UNRECOGNISED
        from brain.route_runner import DONE
        runner = self._arrived(None)
        card = types.SimpleNamespace(state="port_overworld", port=None)
        notice = types.SimpleNamespace(state="transient", port=None)
        runner.next_goal(None, card)
        self.assertIsInstance(runner.next_goal(ActivityResult(FINISHED, {}), notice), ArriveAshore)
        runner.next_goal(ActivityResult(UNRECOGNISED, {}),
                         types.SimpleNamespace(state="port_overworld", port="Kochi"))
        self.assertEqual(runner.status, DONE)

    def test_a_name_that_never_shows_ends_it(self):
        from brain.route_runner import FAILED
        runner = self._arrived(None)
        card = types.SimpleNamespace(state="port_overworld", port=None)
        goals = [runner.next_goal(None, card)]
        while goals[-1] is not None and len(goals) < 20:
            goals.append(runner.next_goal(ActivityResult(FINISHED, {}), card))
        self.assertEqual(runner.status, FAILED)
        self.assertEqual(len(goals) - 1, 3)

    def test_another_screen_starts_the_count_again(self):
        """User, 2026-12-20: the looks are at the SAME screen, and a notice is another one."""
        from brain.route_runner import FAILED, UNDER_WAY
        runner = self._arrived(None)
        card = types.SimpleNamespace(state="port_overworld", port=None)
        notice = types.SimpleNamespace(state="transient", port=None)
        for screen in (card, card, notice, card, card):      # two looks, a notice, two more
            self.assertIsNotNone(runner.next_goal(ActivityResult(FINISHED, {}), screen))
        self.assertEqual(runner.status, UNDER_WAY)
        self.assertIsNone(runner.next_goal(ActivityResult(FINISHED, {}), card))
        self.assertEqual(runner.status, FAILED)

    def test_a_name_read_that_is_another_port_still_fails(self):
        from brain.route_runner import FAILED
        runner = self._arrived(None)
        runner.next_goal(None, types.SimpleNamespace(state="transient", port=None))
        runner.next_goal(ActivityResult(FINISHED, {}),
                         types.SimpleNamespace(state="port_overworld", port="Ceylon"))
        self.assertEqual(runner.status, FAILED)


class TheRunnerPlansThenSails(unittest.TestCase):
    def test_it_plans_from_the_port_it_is_in_then_sails_the_saved_route(self):
        from brain.route_runner import RouteRunner
        runner = RouteRunner(to="Ohlone", canals=False)
        ashore = types.SimpleNamespace(state="port_overworld", port="Port Royal")
        goal = runner.next_goal(None, ashore)
        self.assertEqual(goal, PlanRoute(to="Ohlone", origin="Port Royal", leg_days=12))
        done = ActivityResult(FINISHED, {"route": "Sailing Route 1", "stops": ["Lima", "Ohlone"]})
        world_map = types.SimpleNamespace(state="world_map", port=None)
        self.assertEqual(runner.next_goal(done, world_map),
                         ChooseDestination(where="Sailing Route 1", kind="route", ends_at="Ohlone"))

    def _ashore_at(self, port):
        from brain.route_runner import RouteRunner
        from brain.sail_runner import ARRIVED
        runner = RouteRunner(to="Porto", canals=False)
        runner.next_goal(None, types.SimpleNamespace(state="port_overworld", port="Kozhikode"))
        runner.next_goal(ActivityResult(FINISHED, {"route": "Sailing Route 1",
                                                   "stops": ["Cape Town", "Lisboa"]}),
                         types.SimpleNamespace(state="world_map", port=None))
        runner._voyage = types.SimpleNamespace(
            status=ARRIVED, port=port, reason="", kind="route", next_goal=lambda r, s: None)
        return runner, runner.next_goal(None, types.SimpleNamespace(state="port_overworld", port=port))

    def test_a_route_that_ends_a_leg_short_is_followed_by_a_straight_leg(self):
        runner, goal = self._ashore_at("Lisboa")
        self.assertIsNotNone(goal)
        self.assertEqual((runner._voyage.kind, runner.status), ("port", "under-way"))

    def test_any_other_port_is_still_the_wrong_one(self):
        runner, goal = self._ashore_at("Faro")
        self.assertIsNone(goal)
        self.assertEqual(runner.status, "failed")

    def test_one_leg_is_sailed_without_a_route(self):
        from brain.route_runner import RouteRunner
        runner = RouteRunner(to="Lima", canals=False)
        runner.next_goal(None, types.SimpleNamespace(state="port_overworld", port="Callao"))
        nxt = runner.next_goal(ActivityResult(FINISHED, {"route": None, "stops": ["Lima"]}),
                               types.SimpleNamespace(state="world_map", port=None))
        self.assertEqual(nxt, ChooseDestination(where="Lima", kind="port"))


if __name__ == "__main__":
    unittest.main()
