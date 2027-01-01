"""A leg longer than the supplies is sailed by a route, planned once and kept (user, 2026-12-18).

The Balas Ruby run from Edinburgh gathers at Dover, Las Palmas, Cape Town and Hangzhou, barters at
Qashqai and sells at Edinburgh. Four of those legs are beyond twelve days of supply; the game's
route planner resupplies the fleet at every stop, and a task that repeats should plan each of them
once and sail the saved route every time after.
"""
from __future__ import annotations

import json
import types
import unittest
from unittest import mock

from brain.activities import route_planner as planner
from brain.activities.route_planner import PlanRoute
from brain.activities.world_map import ChooseDestination
from brain.barter_command import parse_barter_command
from brain.dispatcher import FINISHED, ActivityResult
from brain.mission import SubTask
from brain.mission_runner import MissionRunner, _OneGoalLeg, _RouteStep, _VoyageStep
from brain.route_runner import RouteRunner
from brain.sea_distance import sailing_days


class _RoutesFile(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "bot_routes.json"
        patcher = mock.patch.object(planner, "_BOT_ROUTES", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.dir.cleanup)

    def write(self, routes, kept=None):
        self.path.write_text(json.dumps({"routes": routes, "kept": kept or {}}))


class TheCommandSaysHowManyDaysOfSupply(unittest.TestCase):
    def test_the_supply_is_read_after_the_tail(self):
        cmd = parse_barter_command("barter Balas Ruby at Qashqai Village, and sail to Edinburgh, "
                                   "carrying 12 days of supply")
        self.assertEqual((cmd.tail_kind, cmd.tail_value, cmd.supply_days),
                         ("sail", "Edinburgh", 12.0))
        self.assertEqual(parse_barter_command(cmd.describe()), cmd)

    def test_without_it_the_days_are_calculated(self):
        cmd = parse_barter_command("barter Balas Ruby at Qashqai Village, and sail to Edinburgh")
        self.assertIsNone(cmd.supply_days)
        self.assertEqual(cmd.tail_value, "Edinburgh")

    def test_it_does_not_eat_the_do_not_sell(self):
        cmd = parse_barter_command("barter X at Y Village, and sail to Port Said but do not sell "
                                   "it, carrying 9.5 days' supply")
        self.assertEqual((cmd.tail_kind, cmd.tail_value, cmd.supply_days),
                         ("sail_only", "Port Said", 9.5))


class AKeptRouteIsSailedAgain(_RoutesFile):
    def test_a_route_planned_for_a_destination_is_kept_for_it(self):
        self.write(["Sailing Route 1"])
        runner = RouteRunner(to="Hangzhou", keep=True)
        goal = runner.next_goal(None, types.SimpleNamespace(state="port_overworld",
                                                            port="Cape Town"))
        self.assertEqual(goal, PlanRoute(to="Hangzhou", origin="Cape Town", leg_days=12))
        runner.next_goal(ActivityResult(FINISHED, {"route": "Sailing Route 2",
                                                   "stops": ["Mombasa", "Hangzhou"]}),
                         types.SimpleNamespace(state="world_map", port=None))
        self.assertEqual(planner.kept_route("Cape Town", "Hangzhou"), "Sailing Route 2")
        self.assertIsNone(planner.kept_route("Lisbon", "Hangzhou"), "a route is kept for its leg")
        self.assertIn("Sailing Route 2", planner.bot_routes())

    def test_the_next_voyage_there_sails_it_without_planning(self):
        self.write(["Sailing Route 2"], {"Cape Town -> Hangzhou": "Sailing Route 2"})
        runner = RouteRunner(to="Hangzhou", keep=True)
        goal = runner.next_goal(None, types.SimpleNamespace(state="port_overworld",
                                                            port="Cape Town"))
        self.assertEqual(goal, ChooseDestination(where="Sailing Route 2", kind="route",
                                                 ends_at="Hangzhou"))

    def test_without_keep_it_plans_as_before(self):
        self.write(["Sailing Route 2"], {"Cape Town -> Hangzhou": "Sailing Route 2"})
        runner = RouteRunner(to="Hangzhou")
        goal = runner.next_goal(None, types.SimpleNamespace(state="port_overworld",
                                                            port="Cape Town"))
        self.assertIsInstance(goal, PlanRoute)


class AKeptRouteIsDeletedLast(_RoutesFile):
    @staticmethod
    def rows(*names):
        return [(n, types.SimpleNamespace(x2=600, cy=100 + 60 * i)) for i, n in enumerate(names)]

    def test_routes_nobody_keeps_go_first_and_the_users_never(self):
        self.write(["Sailing Route 2", "ea suetz", "Sailing Route 1"],
                   {"Cape Town -> Hangzhou": "Sailing Route 2"})
        rows = self.rows("Sailing Route 2", "my own route", "ea suetz", "Sailing Route 1")
        self.assertEqual([n for n, _ in planner._may_delete(rows)],
                         ["ea suetz", "Sailing Route 1", "Sailing Route 2"])

    def test_a_route_given_to_the_bot_matches_whatever_case_was_read(self):
        self.write(["San to London"])
        self.assertEqual([n for n, _ in planner._may_delete(self.rows("san to london"))],
                         ["san to london"])


class TheMissionSailsTheLongLegsByRoute(unittest.TestCase):
    """The real chart, the real ports: the run as it will be sailed."""

    def setUp(self):
        from brain.barter_mission_live import catalogue_coords
        self.mission = MissionRunner(subtasks=[], coords=catalogue_coords(), good="Balas Ruby",
                                     village="Qashqai Village", keep=("Diamond",),
                                     days_fn=sailing_days, supply_days=12)

    @staticmethod
    def the_villages_port():
        """The Gulf ports under a day from Qashqai; the chart puts Doha nearest, then Hormuz."""
        return ("Doha", "Hormuz")

    def steps(self, start, kind, **params):
        self.mission._from = start
        self.mission._last_world = "port" if start else "village"
        return self.mission._runner_for(SubTask(id=kind, kind=kind, location="", params=params))

    @staticmethod
    def on_no_ratio(step):
        """How a long leg is sailed when no ratio of the harbour's covers it. By a canal, it is not asked."""
        (way,) = getattr(step, "otherwise", [step])
        return way

    def test_a_short_gather_is_sailed_straight(self):
        first = self.steps("Dover", "gather", port="Las Palmas")[0]
        self.assertIsInstance(first, _VoyageStep)
        self.assertEqual(first.destination, "Las Palmas")

    def test_a_gather_beyond_the_supplies_is_a_route(self):
        for start, port in (("Las Palmas", "Cape Town"), ("Cape Town", "Hangzhou")):
            first, _room, buy = self.steps(start, "gather", port=port)
            first = self.on_no_ratio(first)
            self.assertIsInstance(first, _RouteStep, f"{start} -> {port}")
            self.assertEqual((first.destination, first.leg_days), (port, 12))
            self.assertIsInstance(buy, _OneGoalLeg)

    def test_every_port_is_found_by_the_name_the_game_gives_it(self):
        """2026-12-27: leaving Mérida "cannot measure the way", so it sailed straight."""
        from brain.sea_distance import all_ports
        self.assertEqual([n for n, at in all_ports().items() if self.mission._position(n) != at], [])
        self.assertIsNone(self.mission._position(None))
        self.assertIsNone(self.mission._position("Lauless Waters"))

    def test_a_long_leg_from_a_port_with_an_accent_is_a_route(self):
        for start, port in (("Mérida", "Cape Town"), ("Rio de Janeiro", "Hangzhou"),
                            ("Dover", "Valparaíso")):
            first = self.on_no_ratio(self.steps(start, "gather", port=port)[0])
            self.assertIsInstance(first, _RouteStep, f"{start} -> {port}")

    def test_the_village_is_reached_by_a_route_of_its_own(self):
        """User, 2026-12-25: "The route view has both ports and villages"."""
        route, barter = self.steps("Hangzhou", "sail_to_village", village="Qashqai Village")
        route = self.on_no_ratio(route)
        self.assertIsInstance(route, _RouteStep)
        self.assertEqual(route.destination, "Qashqai Village")

    def test_from_the_village_the_sale_goes_by_its_port_then_the_route(self):
        hop, home, _sell = self.steps(None, "sail_to_sell", sell_port="Edinburgh")
        _room, route = home.otherwise
        self.assertIsInstance(hop, _VoyageStep)
        self.assertIn(hop.destination, self.the_villages_port())
        self.assertIsInstance(route, _RouteStep)
        self.assertEqual(route.destination, "Edinburgh")

    def test_a_leg_begun_where_no_port_is_named_measures_from_the_last_port_read(self):
        """Live 2026-12-18: the village leg began on a screen naming no port, was measured from
        the village itself — 0 days — and sailed straight from Hangzhou, 14 days on 13."""
        m = self.mission
        m.subtasks = [SubTask(id="sail_to_village", kind="sail_to_village", location="",
                              params={"village": "Qashqai Village"})]
        m._note_where(types.SimpleNamespace(state="port_overworld", port="Hangzhou"))
        m._note_where(types.SimpleNamespace(state="market", port=None))
        m._start_next_leg(types.SimpleNamespace(state="world_map", port=None))
        self.assertEqual(m._from, "Hangzhou")
        self.assertIsInstance(self.on_no_ratio(m._runner), _RouteStep)

    def test_with_no_port_read_it_goes_and_reads_the_overworld_first(self):
        """User, 2026-12-18: "it can check the port name on the overworld screen"."""
        from brain.activities.sea import ArriveAshore
        m = self.mission
        m.subtasks = [SubTask(id="sail_to_village", kind="sail_to_village", location="",
                              params={"village": "Qashqai Village"})]
        m._start_next_leg(types.SimpleNamespace(state="world_map", port=None))
        self.assertIsInstance(m._runner, _OneGoalLeg)
        self.assertIsInstance(m._runner.goal, ArriveAshore)
        asked = m.next_goal(None, types.SimpleNamespace(state="world_map", port=None))
        self.assertIsInstance(asked, ArriveAshore)
        goal = m.next_goal(types.SimpleNamespace(status="finished", observed={}, detail=""),
                           types.SimpleNamespace(state="port_overworld", port="Hangzhou"))
        self.assertEqual(m._from, "Hangzhou")
        self.assertIsInstance(self.on_no_ratio(m._runner), _RouteStep)
        self.assertIsNotNone(goal)

    def test_put_to_sea_from_the_village_the_sale_starts_from_the_village(self):
        """Live 2026-12-18 the resumed sale waited at sea off Tucano for a port name to read."""
        m = self.mission
        m.subtasks = [SubTask(id="sail_to_sell", kind="sail_to_sell", location="",
                              params={"sell_port": "Edinburgh"})]
        m._last_world = "village"
        m._note_where(types.SimpleNamespace(state="sea", port=None))
        m._start_next_leg(types.SimpleNamespace(state="sea", port=None))
        self.assertIsInstance(m._runner, _VoyageStep)
        self.assertIn(m._runner.destination, self.the_villages_port())

    def test_a_fleet_found_stopped_at_sea_is_set_sailing(self):
        """User, 2026-12-18: at speed 0 no arrival is coming, so the sailing has to be started."""
        from brain.dispatcher import BLOCKED
        m, sea = self.mission, types.SimpleNamespace(state="sea", port=None)
        m.subtasks = [SubTask(id="sail_to_sell", kind="sail_to_sell", location="",
                              params={"sell_port": "Edinburgh"})]
        m.next_goal(None, sea)
        goal = m.next_goal(ActivityResult(BLOCKED, {"moving": False}), sea)
        self.assertEqual(goal, ChooseDestination(where="Edinburgh", kind="port"))

    def test_a_start_nobody_read_is_not_the_village(self):
        self.mission._from, self.mission._last_world = None, "sea"
        self.assertIsNone(self.mission._start_of_leg())

    def test_a_village_whose_way_back_the_supplies_do_not_cover_is_supplied_for_first(self):
        """User, 2026-12-18: no harbour at a village, so the supply must reach the village AND its
        nearest port. Portobelo -> Tucano is 9.8 days on the chart and Tucano -> Cayenne 4.2."""
        self.mission.village = "Tucano Village"
        first, barter = self.steps("Portobelo", "sail_to_village", village="Tucano Village")
        self.assertEqual(first.direct[0].destination, "Tucano Village", "if the harbour can load for it")
        port, hop = first.otherwise
        self.assertEqual((type(port), port.destination), (_VoyageStep, "Cayenne"))
        self.assertEqual((hop.destination, hop.kind), ("Tucano Village", "village"))

    def test_its_port_on_the_way_is_passed_by_when_the_supplies_cover_it(self):
        """User, 2026-12-31: "That is fine as long as the fleet has enough supplies"."""
        self.mission.village, self.mission.supply_days = "Tucano Village", 15
        _room, hop, barter = self.steps("Portobelo", "sail_to_village", village="Tucano Village")
        self.assertEqual(hop.destination, "Tucano Village")

    def test_its_port_out_of_the_way_is_not_called_at_when_the_supplies_cover_it(self):
        from brain.barter_mission_live import catalogue_coords
        from brain.sea_distance import village_position
        coords = catalogue_coords()
        v, cay = village_position("Tucano Village"), coords["Cayenne"]
        days = {(coords["Portobelo"], v): 6.0, (v, cay): 4.2, (coords["Portobelo"], cay): 8.0}
        self.mission.days_fn = lambda a, b: days.get((tuple(a), tuple(b)), 0.0)
        self.mission.village, self.mission.supply_days = "Tucano Village", 15
        with mock.patch.object(MissionRunner, "_port_by", lambda self, village: "Cayenne"):
            _room, hop, barter = self.steps("Portobelo", "sail_to_village", village="Tucano Village")
        self.assertEqual(hop.destination, "Tucano Village")

    def test_from_the_villages_own_port_it_goes_straight(self):
        self.mission.village = "Tucano Village"
        _room, hop, barter = self.steps("Cayenne", "sail_to_village", village="Tucano Village")
        self.assertEqual(hop.destination, "Tucano Village")

    def test_without_the_supply_days_a_leg_is_weighed_against_what_is_aboard(self):
        """User, 2026-12-31: "it does not need to be fixed, rather it is flexible"."""
        self.mission.supply_days = None
        first = self.steps("Cape Town", "gather", port="Hangzhou")[0]
        self.assertIsInstance(self.on_no_ratio(first), _RouteStep)
        self.assertIsInstance(first.direct[0], _VoyageStep)
        hop, home, _sell = self.steps(None, "sail_to_sell", sell_port="Edinburgh")
        self.assertIn(hop.destination, self.the_villages_port())
        self.assertIsInstance(home.otherwise[-1], _RouteStep)

    def test_the_way_home_goes_by_what_the_harbour_can_load(self):
        """A hold with room for 6 days beside the goods is not sent on a route of 12-day legs."""
        from brain.activities.harbor import LoadSupplies
        from brain.dispatcher import BLOCKED
        facts = {"supply_ratio": ({"name": "custom", "loads": 865, "goods": 5017}, 9.0),
                 "fleet_capacity": (5401, 9.0)}
        for answer, step in ((FINISHED, _VoyageStep), (BLOCKED, _RouteStep)):
            (home, _sell) = self.steps("Naples", "sail_to_sell", sell_port="London")
            home.stop = None                                # by a port on the way is tested elsewhere
            self.assertIsInstance(home.next_goal(None, None), LoadSupplies)
            with mock.patch("memory.observed_facts.recall", lambda k, **_: facts[k]), \
                    mock.patch.object(step, "next_goal", lambda self, *_: "sails"):
                self.assertEqual(home.next_goal(ActivityResult(answer, {}), None), "sails")
            self.assertIsInstance(home._steps[0], step)
        self.assertEqual(home._steps[0].leg_days, 6)

    def test_a_short_way_home_asks_nothing(self):
        self.assertIsInstance(self.steps("Bordeaux", "sail_to_sell", sell_port="London")[0], _VoyageStep)


class AKeptRouteIsSailedOnlyOnSuppliesThatLastForIt(_RoutesFile):
    def goal(self, leg_days):
        here = types.SimpleNamespace(state="port_overworld", port="Cape Town")
        return RouteRunner(to="Hangzhou", keep=True, leg_days=leg_days).next_goal(None, here)

    def test_by_its_longest_leg(self):
        planner.keep_route("Cape Town", "Hangzhou", "Sailing Route 2", needs=9)
        self.assertEqual(self.goal(9).where, "Sailing Route 2")
        self.assertEqual(self.goal(6), PlanRoute(to="Hangzhou", origin="Cape Town", leg_days=6))

    def test_one_saved_before_its_legs_were_written_down_was_planned_for_twelve(self):
        self.write(["Sailing Route 2"], {"Cape Town -> Hangzhou": "Sailing Route 2"})
        self.assertEqual(self.goal(12).where, "Sailing Route 2")
        self.assertIsInstance(self.goal(11), PlanRoute)

    def test_the_legs_the_game_drew_are_written_down(self):
        runner = RouteRunner(to="Hangzhou", keep=True)
        here = types.SimpleNamespace(state="port_overworld", port="Cape Town")
        runner.next_goal(None, here)
        runner.next_goal(ActivityResult(FINISHED, {"route": "Sailing Route 2", "days": [7, 9],
                                                   "stops": ["Ceylon", "Hangzhou"]}), here)
        self.assertEqual(planner._bot_routes_file()["needs"], {"Cape Town -> Hangzhou": 9})


if __name__ == "__main__":
    unittest.main()
