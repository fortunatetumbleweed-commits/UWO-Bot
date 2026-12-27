"""Canals (user, 2026-12-26): used where they save days, and never paid for in red gems."""
import types
import unittest
from unittest import mock

from brain.activities import immigration as im
from brain.activities.immigration import ImmigrationActivity, UseCanal
from brain.activities.route_planner import PlanRoute
from brain.activities.sea import ArriveAshore
from brain.activities.world_map import ChooseDestination
from brain.canals import crossing, voyage_days
from brain.dispatcher import BLOCKED, FINISHED, UNREAD, WORKING, ActivityResult
from brain.game_rules import answer_dialog
from brain.intents import to_intent
from brain.mission import SubTask
from brain.mission_runner import MissionRunner, _RouteStep, _VoyageStep
from brain.route_runner import DONE, RouteRunner
from brain.sea_distance import port_position as at, sailing_days
from vision.region_detectors.canal_office import (BLUE_GEM, FREE, GOLD, RED_GEM, UNKNOWN,
                                                  CanalCard, CanalQuestion)


def _state(where, port=None):
    return types.SimpleNamespace(state=where, port=port, frame=object())


class WhenACanalIsWorthIt(unittest.TestCase):
    def test_it_is_taken_where_it_saves_days(self):
        for a, b, enter, leave in (("Malaga", "Kochi", "Port Said", "Suez"),
                                   ("Kochi", "Venice", "Suez", "Port Said"),
                                   ("San Juan", "Lima", "Portobelo", "Panama")):
            with self.subTest(a + " to " + b):
                way = crossing(at(a), at(b))
                self.assertEqual((way.enter, way.leave), (enter, leave))
                self.assertLess(way.days, sailing_days(at(a), at(b)))
                self.assertEqual(voyage_days(at(a), at(b)), way.days)

    def test_it_is_not_taken_where_it_does_not(self):
        for a, b in (("Lisboa", "London"), ("Malaga", "Alexandria"), ("Kochi", "Hormuz")):
            self.assertIsNone(crossing(at(a), at(b)))
            self.assertEqual(voyage_days(at(a), at(b)), sailing_days(at(a), at(b)))


class TheOffice(unittest.TestCase):
    def setUp(self):
        self.activity = ImmigrationActivity()
        self.card = CanalCard("Suez", "Port Said", True, (1950, 777), "use")
        self.question = None
        for name, value in (("parse_fast_cached", lambda f: []),
                            ("read_canal_card", lambda f, e: self.card),
                            ("read_canal_question", lambda f, e: self.question)):
            p = mock.patch.object(im, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.taps = []
        for name in ("tap_element", "tap_at"):
            p = mock.patch(f"actions.ui.{name}", lambda *a, **k: self.taps.append(a))
            p.start()
            self.addCleanup(p.stop)

    def work(self, to="Port Said", **kw):
        return self.activity.work(UseCanal(to, **kw), _state("building:office"))

    def asked(self, *fees, **kw):
        self.question = CanalQuestion(fees, "ok", "cancel")
        self.activity.on_tick_frame(object())
        return self.activity.on_dialog(object(), UseCanal("Port Said", **kw))

    def test_one_action_a_step(self):
        self.assertEqual(self.work().status, WORKING)
        self.assertEqual(self.taps, [("use",)])

    def test_it_ok_s_a_fee_it_may_pay(self):
        for fees in ((FREE,), (GOLD, GOLD), (GOLD, BLUE_GEM)):
            self.taps.clear()
            self.assertEqual(self.asked(*fees).status, FINISHED)
            self.assertEqual(self.taps, [("ok",)])

    def test_it_never_ok_s_red_gems_or_a_fee_it_cannot_read(self):
        for fees in ((RED_GEM,), (GOLD, RED_GEM), (FREE, UNKNOWN), ()):
            self.taps.clear()
            self.assertEqual(self.asked(*fees).status, BLOCKED)
            self.assertEqual(self.taps, [("cancel",)])

    def test_a_dry_run_cancels(self):
        self.assertEqual(self.asked(FREE, dry_run=True).status, FINISHED)
        self.assertEqual(self.taps, [("cancel",)])

    def test_the_cargo_is_never_left_behind(self):
        self.card = CanalCard("Suez", "Port Said", False, (1950, 777), "use")
        self.assertEqual([self.work().status for _ in range(3)], [WORKING, WORKING, BLOCKED])
        self.assertEqual(self.taps, [(1950, 777)] * 2)

    def test_with_no_goods_the_box_cannot_be_ticked_and_need_not_be(self):
        self.card = CanalCard("Suez", "Port Said", False, (1950, 777), "use", cargo=0)
        self.assertEqual(self.work().status, WORKING)
        self.assertEqual(self.taps, [("use",)])

    def test_across_already_the_wrong_canal_and_an_unread_card(self):
        self.assertEqual(self.work("Suez").status, FINISHED)
        self.assertEqual(self.work("Panama").status, BLOCKED)
        self.card = None
        self.assertEqual(self.work().status, UNREAD)
        self.assertEqual(self.taps, [])

    def test_nobody_else_ok_s_the_card(self):
        self.assertEqual(answer_dialog(["Cancel", "OK"], ["Notice", "Use the canal?"]), "Cancel")

    def test_the_goal_is_routed_to_the_office(self):
        intent = to_intent(UseCanal("Port Said"), _state("port_overworld", "Suez"))
        self.assertEqual((intent.name, intent.extras["name"]),
                         ("ENTER_BUILDING", "immigration office"))
        self.assertIsNone(to_intent(UseCanal("Port Said"), _state("building:office")))
        self.assertEqual(to_intent(UseCanal("Port Said"), _state("building:market")).name,
                         "EXIT_BUILDING")


class AVoyageThroughACanal(unittest.TestCase):
    def crossed(self, runner):
        """From the office's OK to the far port, with the near port's loading screen first."""
        look = runner.next_goal(ActivityResult(FINISHED, {"fees": (FREE,)}), _state("building:office"))
        self.assertIsInstance(look, ArriveAshore)
        again = runner.next_goal(ActivityResult(FINISHED), _state("port_overworld"))
        self.assertIsInstance(again, ArriveAshore)
        self.assertNotEqual(str(again), str(look))
        return runner.next_goal(ActivityResult(FINISHED), _state("port_overworld", "Port Said"))

    def test_from_the_near_end_it_crosses_and_sails_on_straight(self):
        runner = RouteRunner(to="Beirut")
        self.assertEqual(runner.next_goal(None, _state("port_overworld", "Suez")),
                         UseCanal("Port Said"))
        self.assertEqual(self.crossed(runner), ChooseDestination(where="Beirut", kind="port"))

    def test_a_long_rest_is_planned_as_a_route_from_the_far_end(self):
        runner = RouteRunner(to="London", leg_days=8)
        runner.next_goal(None, _state("port_overworld", "Suez"))
        goal = self.crossed(runner)
        self.assertEqual((type(goal), goal.origin, goal.to), (PlanRoute, "Port Said", "London"))

    def test_the_far_end_itself_is_the_arrival(self):
        runner = RouteRunner(to="Port Said")
        runner.next_goal(None, _state("port_overworld", "Suez"))
        self.assertIsNone(self.crossed(runner))
        self.assertEqual(runner.status, DONE)

    def test_from_elsewhere_it_sails_to_the_near_end_first(self):
        goal = RouteRunner(to="Beirut").next_goal(None, _state("port_overworld", "Jeddah"))
        self.assertEqual(goal, ChooseDestination(where="Suez", kind="port"))

    def test_refused_it_goes_by_sea(self):
        runner = RouteRunner(to="Beirut")
        runner.next_goal(None, _state("port_overworld", "Suez"))
        goal = runner.next_goal(ActivityResult(BLOCKED, detail="the fee is RED GEM"),
                                _state("building:office"))
        self.assertEqual((type(goal), goal.origin, goal.to), (PlanRoute, "Suez", "Beirut"))

    def test_a_crossing_that_did_not_take_is_tried_once_more(self):
        runner = RouteRunner(to="Beirut")
        runner.next_goal(None, _state("port_overworld", "Suez"))
        ok, there = ActivityResult(FINISHED), _state("port_overworld", "Suez")
        runner.next_goal(ok, _state("building:office"))
        self.assertEqual(runner.next_goal(ok, there), UseCanal("Port Said"))
        runner.next_goal(ok, _state("building:office"))
        self.assertIsInstance(runner.next_goal(ok, there), PlanRoute)

    def test_by_sea_when_told_to(self):
        goal = RouteRunner(to="Beirut", canals=False).next_goal(
            None, _state("port_overworld", "Suez"))
        self.assertIsInstance(goal, PlanRoute)


class AMissionGoesThroughOne(unittest.TestCase):
    def test_a_leg_a_canal_shortens_is_given_to_the_route_runner(self):
        from brain.barter_mission_live import catalogue_coords
        for supply in (None, 40):
            mission = MissionRunner(subtasks=[], coords=catalogue_coords(), good="x",
                                    village="Qashqai Village", days_fn=voyage_days,
                                    supply_days=supply)
            mission._from, mission._last_world = "Malaga", "port"
            for port, step in (("Kochi", _RouteStep), ("Lisboa", _VoyageStep)):
                leg = SubTask(id="g", kind="gather", location="", params={"port": port})
                self.assertIsInstance(mission._runner_for(leg)[0], step, (supply, port))


if __name__ == "__main__":
    unittest.main()
