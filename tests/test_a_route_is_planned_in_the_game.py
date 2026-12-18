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
from brain.dispatcher import BLOCKED, FINISHED, WORKING, ActivityResult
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
            if abs(sx - x) < 5 and abs(sy - y) < 5:
                self.stops.append((name, (round(x), round(y))))

    def tap_element(self, e, *, why="", **_):
        self.taps.append(("press", e.label, why))
        if e.label == "Undo" and self.stops:
            self.stops.pop()

    def last_disc(self, frame, ignore=()):
        return self.stops[-1][1] if self.stops else None

    def leg_days(self, frame, at, ocr=None):
        return self.legs[self.stops[-1][0]][0]

    def leg_is_sailable(self, frame, at):
        return self.legs[self.stops[-1][0]][1]


def _plan(screen, goal, steps=30, after_the_card=0):
    planning, act = RoutePlanning(), _Map()
    frame = Image.new("RGB", (2400, 1080), (60, 80, 60))
    rp = "vision.region_detectors.route_planner"
    with patch("actions.ui.tap_at", screen.tap_at), \
            patch("actions.ui.tap_element", screen.tap_element), \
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


class TheRunnerPlansThenSails(unittest.TestCase):
    def test_it_plans_from_the_port_it_is_in_then_sails_the_saved_route(self):
        from brain.route_runner import RouteRunner
        runner = RouteRunner(to="Ohlone")
        ashore = types.SimpleNamespace(state="port_overworld", port="Port Royal")
        goal = runner.next_goal(None, ashore)
        self.assertEqual(goal, PlanRoute(to="Ohlone", origin="Port Royal", leg_days=12))
        done = ActivityResult(FINISHED, {"route": "Sailing Route 1", "stops": ["Lima", "Ohlone"]})
        world_map = types.SimpleNamespace(state="world_map", port=None)
        self.assertEqual(runner.next_goal(done, world_map),
                         ChooseDestination(where="Sailing Route 1", kind="route"))

    def test_one_leg_is_sailed_without_a_route(self):
        from brain.route_runner import RouteRunner
        runner = RouteRunner(to="Lima")
        runner.next_goal(None, types.SimpleNamespace(state="port_overworld", port="Callao"))
        nxt = runner.next_goal(ActivityResult(FINISHED, {"route": None, "stops": ["Lima"]}),
                               types.SimpleNamespace(state="world_map", port=None))
        self.assertEqual(nxt, ChooseDestination(where="Lima", kind="port"))


if __name__ == "__main__":
    unittest.main()
