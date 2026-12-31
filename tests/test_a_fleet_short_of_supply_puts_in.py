"""A fleet short of supply puts in at a port along the way (user, 2026-12-17).

The rule: NOT on a route planned in the game, under 5 days of supply, more than 5 days still to
sail -> the nearest port, along the way where one is. A planned route is resupplied at sea by the
game as it passes each stop, so it never turns aside.
"""
import types
import unittest

from brain import resupply
from brain.activities.harbor import Depart
from brain.activities.sea import ArriveAshore, ListPorts, SeaActivity
from brain.activities.world_map import ChooseDestination
from brain.dispatcher import ActivityResult, BLOCKED, FINISHED, WORKING
from brain.sail_runner import ARRIVED, SailRunner
from brain.sea_distance import from_latlon, port_position

# Mid-Atlantic, east of the Lesser Antilles, on the way from Cape Verde to Port Royal.
_MID_ATLANTIC = (15.0, -45.0)


def _st(where, port=None):
    return types.SimpleNamespace(state=where, location=where, port=port)


def _sea(supply, eta, latlon=_MID_ATLANTIC):
    return ActivityResult(WORKING, {"supply_days": supply, "eta_days": eta, "latlon": latlon},
                          detail="at sea")


def _under_way(destination="Port Royal", **kw):
    """A leg already at sea, watching for land."""
    r = SailRunner(destination=destination, **kw)
    r.next_goal(None, _st("sea"))                                   # -> ChooseDestination
    goal = r.next_goal(ActivityResult(FINISHED, {}), _st("sea"))    # course set
    assert isinstance(goal, ArriveAshore), goal
    return r


def test_a_village_is_not_reached_on_the_last_supplies():
    assert not resupply.needs_resupply(4, 3, False)
    assert resupply.needs_resupply(4, 3, False, to_a_village=True)
    assert not resupply.needs_resupply(4, 1, False, to_a_village=True)      # nearly there
    r = _under_way("Hutu Village", kind="village")
    assert isinstance(r.next_goal(_sea(4.0, 3), _st("sea")), ListPorts)


def _the_list_is_unreadable(case, r, report):
    case.assertIsInstance(r.next_goal(report, _st("sea")), ListPorts)
    return r.next_goal(ActivityResult(BLOCKED, {}), _st("sea"))


class TheRule(unittest.TestCase):
    def test_low_supply_and_a_long_way_to_go(self):
        self.assertTrue(resupply.needs_resupply(4.2, 12, on_a_planned_route=False))

    def test_never_on_a_planned_route(self):
        self.assertFalse(resupply.needs_resupply(1.0, 30, on_a_planned_route=True))

    def test_enough_supply_or_nearly_there(self):
        self.assertFalse(resupply.needs_resupply(6, 12, on_a_planned_route=False))
        self.assertFalse(resupply.needs_resupply(4, 5, on_a_planned_route=False))

    def test_an_unread_reading_is_no_reason_to_turn_aside(self):
        self.assertFalse(resupply.needs_resupply(None, 12, on_a_planned_route=False))
        self.assertFalse(resupply.needs_resupply(3, None, on_a_planned_route=False))


class ThePort(unittest.TestCase):
    def test_the_hud_position_is_on_the_chart(self):
        """13 km out of Ohlone the HUD read 37.94,-123.16; the Mediterranean-fitted line put
        that 275 units south of the port."""
        x, y = from_latlon(37.94, -123.16)
        ox, oy = port_position("Ohlone")
        self.assertLess(abs(x - ox) + abs(y - oy), 40)

    def test_one_along_the_way(self):
        port = resupply.resupply_port(from_latlon(*_MID_ATLANTIC), "Port Royal", 4)
        self.assertIsNotNone(port)
        self.assertNotEqual(port, "Port Royal")
        # Along the way: from there to Port Royal is shorter than from where the fleet is.
        from brain.sea_distance import sailing_days
        here, goal = from_latlon(*_MID_ATLANTIC), port_position("Port Royal")
        self.assertLess(sailing_days(port_position(port), goal), sailing_days(here, goal))

    def test_none_in_reach_is_the_nearest(self):
        port = resupply.resupply_port(from_latlon(*_MID_ATLANTIC), "Port Royal", 0.1)
        self.assertIsNotNone(port)


class TheLegTurnsAside(unittest.TestCase):
    def test_puts_in_then_goes_on_through_the_harbour(self):
        r = _under_way(resupply=False)
        goal = _the_list_is_unreadable(self, r, _sea(4.0, 12))
        self.assertIsInstance(goal, ChooseDestination)
        stop = goal.where
        self.assertNotEqual(stop, "Port Royal")
        self.assertEqual(goal.kind, "port")
        self.assertIsInstance(r.next_goal(ActivityResult(FINISHED, {}), _st("sea")), ArriveAshore)
        # Ashore at the stop: not arrived; the course for Port Royal, then the harbour.
        goal = r.next_goal(ActivityResult(FINISHED, {"port": stop}), _st("port_overworld", stop))
        self.assertNotEqual(r.status, ARRIVED)
        self.assertIsInstance(goal, ChooseDestination)
        self.assertEqual(goal.where, "Port Royal")
        goal = r.next_goal(ActivityResult(FINISHED, {}), _st("port_overworld", stop))
        self.assertIsInstance(goal, Depart, "a leg that left off the map loads supplies at the "
                                            "harbour after a supply stop")
        self.assertIsInstance(r.next_goal(ActivityResult(FINISHED, {}), _st("sea")), ArriveAshore)
        self.assertIsNone(r.next_goal(ActivityResult(FINISHED, {"port": "Port Royal"}),
                                      _st("port_overworld", "Port Royal")))
        self.assertEqual(r.status, ARRIVED)
        self.assertEqual(r.port, "Port Royal")

    def test_a_planned_route_sails_on(self):
        r = _under_way("Sailing Route 1", kind="route")
        self.assertIsInstance(r.next_goal(_sea(2.0, 30), _st("sea")), ArriveAshore)

    def test_enough_supply_sails_on(self):
        r = _under_way()
        self.assertIsInstance(r.next_goal(_sea(9.0, 12), _st("sea")), ArriveAshore)

    def test_no_position_no_turn_yet(self):
        r = _under_way()
        self.assertIsInstance(_the_list_is_unreadable(self, r, _sea(4.0, 12, latlon=None)),
                              ArriveAshore)
        self.assertIsInstance(_the_list_is_unreadable(self, r, _sea(4.0, 12)), ChooseDestination)


class TheNearestInTheList(unittest.TestCase):
    """User, 2026-12-31: "It can simply select the nearest, then check how long it will take. If the
    time is really long, try the next"."""
    LISTED = [("Port Royal", 40.0), ("Arguin", 53.5), ("Bathurst", 589.1), ("Las Palmas", 632.2),
              ("Bissau", 750.5)]

    def _turned_aside(self):
        r = _under_way()
        self.assertIsInstance(r.next_goal(_sea(4.0, 12), _st("sea")), ListPorts)
        goal = r.next_goal(ActivityResult(FINISHED, {"ports": self.LISTED}), _st("sea"))
        self.assertEqual((goal.where, goal.kind), ("Arguin", "port"), "not the destination itself")
        r.next_goal(ActivityResult(FINISHED, {}), _st("sea"))
        return r

    def _looks(self, r, eta, speed=28.3, n=2):
        """`n` reports on the way; a new course that comes of it is set at once."""
        for _ in range(n):
            goal = r.next_goal(ActivityResult(WORKING, {
                "supply_days": 4.0, "eta_days": eta, "speed": speed,
                "destination": r._putting_in}), _st("sea"))
        if isinstance(goal, ChooseDestination):
            r.next_goal(ActivityResult(FINISHED, {}), _st("sea"))
            return goal.where
        return None

    def test_a_short_way_is_kept(self):
        r = self._turned_aside()
        self.assertIsNone(self._looks(r, 1))
        self.assertEqual(r._putting_in, "Arguin")

    def test_land_in_between_means_the_next(self):
        r = self._turned_aside()
        self.assertEqual(self._looks(r, 4), "Bathurst")
        self.assertIsNone(self._looks(r, 2))

    def test_one_high_reading_and_a_ship_gathering_way_change_nothing(self):
        r = self._turned_aside()
        self.assertIsNone(self._looks(r, 9, speed=2.0, n=3))
        self.assertIsNone(self._looks(r, 9, n=1))
        self.assertIsNone(self._looks(r, 1, n=1))

    def test_when_all_three_are_long_the_shortest_is_taken(self):
        r = self._turned_aside()
        self.assertEqual(self._looks(r, 4), "Bathurst")
        self.assertEqual(self._looks(r, 9), "Las Palmas")
        self.assertEqual(self._looks(r, 8), "Arguin")
        self.assertIsNone(self._looks(r, 4, n=5), "settled")


class TheSeaReportsWhereItIs(unittest.TestCase):
    def test_the_position_is_reported(self):
        act = SeaActivity(hud_fn=lambda: {"supply_days": 4.0, "eta_days": 12.0},
                          speed_fn=lambda: 6.5, latlon_fn=lambda: _MID_ATLANTIC)
        res = act.work(ArriveAshore("the leg"), types.SimpleNamespace(state="sea", frame=None))
        self.assertEqual(res.observed["latlon"], _MID_ATLANTIC)
