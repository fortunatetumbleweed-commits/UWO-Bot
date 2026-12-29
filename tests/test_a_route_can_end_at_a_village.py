"""A route is planned to a village itself, not to the port beside it (user, 2026-12-25)."""
import types
import unittest
from unittest import mock

from brain.activities import route_planner as planner
from brain.activities.route_planner import PlanRoute, RoutePlanning, _limit
from brain.activities.world_map import ChooseDestination
from brain.dispatcher import BLOCKED, FINISHED, WORKING, ActivityResult
from brain.route_runner import DONE, FAILED, RouteRunner

VILLAGE = "Qashqai Village"


def _at(state, port=None):
    return types.SimpleNamespace(state=state, port=port)


class TheRunner(unittest.TestCase):
    def setUp(self):
        for name in ("kept_route", "keep_route"):
            p = mock.patch(f"brain.route_runner.{name}", return_value=None)
            p.start()
            self.addCleanup(p.stop)

    def _planned(self, stops, route="Sailing Route 1"):
        r = RouteRunner(to=VILLAGE, keep=True)
        self.assertEqual(r.next_goal(None, _at("port_overworld", "Hangzhou")).to, VILLAGE)
        goal = r.next_goal(ActivityResult(FINISHED, {"route": route, "stops": stops}), _at("world_map"))
        return r, goal

    def _come_in(self, r, state, port=None):
        r._voyage = types.SimpleNamespace(status="arrived", port=port, reason="", kind="route",
                                          next_goal=lambda *_: None)
        return r.next_goal(None, _at(state, port))

    def test_being_in_the_village_is_the_arrival(self):
        r, goal = self._planned(["Kozhikode", VILLAGE])
        self.assertEqual(goal, ChooseDestination(where="Sailing Route 1", kind="route",
                                                 ends_at=VILLAGE))
        self.assertIsNone(self._come_in(r, "village"))
        self.assertEqual(r.status, DONE)

    def test_the_village_screen_after_an_arrival_card(self):
        r, _ = self._planned(["Kozhikode", VILLAGE])
        self.assertIsNotNone(self._come_in(r, "transient"))
        self.assertIsNone(r.next_goal(ActivityResult(FINISHED, {}), _at("village")))
        self.assertEqual(r.status, DONE)

    def test_a_port_instead_is_not_the_arrival(self):
        r, _ = self._planned(["Kozhikode", VILLAGE])
        self._come_in(r, "port_overworld", "Muscat")
        self.assertEqual(r.status, FAILED)

    def test_a_route_a_leg_short_goes_on_to_the_village_as_a_village(self):
        r, _ = self._planned(["Kozhikode", "Doha"])
        self.assertEqual(self._come_in(r, "port_overworld", "Doha"),
                         ChooseDestination(where=VILLAGE, kind="village"))

    def test_stopped_at_sea_it_makes_for_the_village(self):
        r, _ = self._planned(["Kozhikode", VILLAGE])
        r._voyage._course_set = True
        r.next_goal(None, _at("sea"))
        self.assertEqual(r.next_goal(ActivityResult(BLOCKED, {"moving": False}), _at("sea")),
                         ChooseDestination(where=VILLAGE, kind="village"))


class ThePlanner(unittest.TestCase):
    goal = PlanRoute(to=VILLAGE, origin="Hangzhou", leg_days=12)

    def test_the_last_leg_keeps_the_days_back_to_a_harbour(self):
        self.assertEqual(_limit(self.goal, "Doha"), 12)
        with mock.patch("brain.route_stops.days_to_a_harbour", return_value=3.0):
            self.assertEqual(_limit(self.goal, VILLAGE), 9)

    def _pass_over(self, last):
        p = RoutePlanning()
        p.stops = [last]
        self.assertEqual(p._pass_over(self.goal, VILLAGE, "not on the map").status, WORKING)
        return p

    def test_a_village_the_map_does_not_show_ends_the_route_a_leg_short(self):
        self.assertTrue(self._pass_over("Kozhikode").short)

    def test_but_not_from_beyond_the_supplies(self):
        p = self._pass_over("Hangzhou")
        self.assertFalse(p.short)
        self.assertEqual(p.refused, {"Hangzhou": [VILLAGE]})


if __name__ == "__main__":
    unittest.main()
