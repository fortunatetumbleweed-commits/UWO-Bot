"""While the hold has room, a long leg is sailed direct on a bigger supply ratio (user, 2026-12-30), and
before buying the ratio goes back and the extra is sold. The harbour here answers as the game did."""
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from brain.activities.harbor import Depart, HarborActivity, LoadSupplies
from brain.barter_mission_live import catalogue_coords
from brain.dispatcher import BLOCKED, FINISHED, WORKING, ActivityResult
from brain.mission import SubTask
from brain.mission_runner import (DONE, MissionRunner, _DirectIfSupplied, _RoomForGoods, _RouteStep,
                                  _VoyageStep)
from brain.sea_distance import sailing_days
from brain.supply_planner import days_loaded
from vision.region_detectors.supply_page import SupplyPage

SHARES = {"custom": (433, 432), "trade": (811, 810), "adventure": (3834, 1566), "combat": (1998, 2052)}


class Harbour:
    """The Supply page: a tab stays picked, and Sell Overload leaves what the tab allows."""

    def __init__(self, goods=1, lit="custom", water=433, food=432):
        self.goods, self.lit, self.water, self.food, self.taps = goods, lit, water, food, []
        self.where = "building:harbor"

    def page(self, *_):
        w, f = SHARES[self.lit]
        return SupplyPage(self.lit, 5401, self.goods, (self.water, w), (self.food, f),
                          {t: t for t in SHARES}, "sell overload")

    def tap(self, element, why=""):
        name = element if isinstance(element, str) else element.label
        self.taps.append(name)
        if name in SHARES:
            self.lit = name
        elif name == "sell overload":
            self.water, self.food = min(self.water, SHARES[self.lit][0]), min(self.food, SHARES[self.lit][1])
        elif name == "Supply":
            self.where = "building:harbor" if self.where == "sub_menu:supply" else "sub_menu:supply"

    def run(self, goal, steps=10):
        act, kept = HarborActivity(), []
        menu = [NS(label="Supply", cx=250, cy=50), NS(label="Supply", cx=230, cy=160)]
        with mock.patch("actions.ui.tap_element", self.tap), \
                mock.patch("vision.region_detectors.supply_page.read_supply_page", self.page), \
                mock.patch("vision.omniparser.parse_fast_cached", lambda f: menu), \
                mock.patch("memory.observed_facts.remember", lambda k, v: kept.append((k, v))):
            for _ in range(steps):
                before = len(self.taps)
                res = act.work(goal, NS(state=self.where, frame=NS(width=2400)))
                assert len(self.taps) - before <= 1, "one tap a step"
                if res.status != WORKING:
                    return res, kept
        raise AssertionError("never finished")


def test_the_days_are_the_games():
    assert int(days_loaded(5401, 1, 433, 432)) == 13          # the harbour said 14
    assert int(days_loaded(5401, 1, 811, 810)) == 25          # and 26
    assert days_loaded(5401, 5017, 811, 810) == pytest.approx(6, abs=0.1)    # Cairo, 2026-12-30, with the hold full


@pytest.mark.parametrize("days, ratio", [(9, "custom"), (20, "trade"), (40, "adventure")])
def test_the_least_ratio_that_covers_the_leg(days, ratio):
    harbour = Harbour()
    res, kept = harbour.run(LoadSupplies(days))
    assert (res.status, harbour.lit, kept) == (FINISHED, ratio, [
        ("supply_ratio", {"name": ratio, "loads": sum(SHARES[ratio]), "goods": 1})])
    assert "sell overload" not in harbour.taps


@pytest.mark.parametrize("lit", ["trade", "adventure"])
def test_the_ratio_already_picked_stays_when_it_covers_the_leg(lit):
    harbour = Harbour(lit=lit)
    assert harbour.run(LoadSupplies(9))[0].status == FINISHED
    assert harbour.lit == lit and not set(harbour.taps) & set(SHARES), "Trujillo, 2026-12-30"


def test_with_the_hold_full_none_covers_it():
    harbour = Harbour(goods=4600)
    res, kept = harbour.run(LoadSupplies(20))
    assert (res.status, harbour.lit) == (BLOCKED, "custom")
    assert kept[0][1]["name"] == "custom"


def test_room_for_goods_sells_what_is_over():
    harbour = Harbour(lit="trade", water=500, food=499)
    res, _ = harbour.run(LoadSupplies())
    assert (res.status, harbour.lit, harbour.water, harbour.food) == (FINISHED, "custom", 433, 432)
    assert Harbour().run(LoadSupplies())[0].status == FINISHED


@pytest.mark.parametrize("days, ratio, left", [(20, "trade", 1621), (9, "custom", 865)])
def test_room_for_goods_keeps_what_the_leg_takes(days, ratio, left):
    """Hangzhou, 2027-01-01: with Trade picked, and 2,058 goods aboard for Qashqai, 20 days with the way
    to a harbour. Custom was picked for the room, and the fleet sailed 14 days on supplies for 14."""
    harbour = Harbour(goods=2058, lit="trade", water=900, food=900)
    assert harbour.run(LoadSupplies(days, room=True))[0].status == FINISHED
    assert (harbour.lit, harbour.water + harbour.food) == (ratio, left)


def test_departing_leaves_the_supply_page_by_its_title():
    harbour = Harbour()
    harbour.where = "sub_menu:supply"
    act = HarborActivity(readiness_fn=lambda: pytest.fail("looked for the button on the wrong page"))
    menu = [NS(label="Supply", cx=250, cy=50), NS(label="Supply", cx=230, cy=160)]
    tapped = []
    with mock.patch("actions.ui.tap_element", lambda e, why="": tapped.append(e.cy)), \
            mock.patch("vision.omniparser.parse_fast_cached", lambda f: menu):
        res = act.work(Depart("Cairo"), NS(state=harbour.where, frame=NS(width=2400)))
    assert (res.status, tapped) == (WORKING, [50])


# ── the mission ──────────────────────────────────────────────────────────────

def _steps(start, kind, supply_days=12.0, village="Qashqai Village", **params):
    m = MissionRunner(subtasks=[], coords=catalogue_coords(), good="Balas Ruby", village=village,
                      days_fn=sailing_days, supply_days=supply_days)
    m._from, m._last_world = start, "port" if start else "village"
    return m._runner_for(SubTask(id=kind, kind=kind, location="", params=params))


def test_a_long_gather_asks_the_harbour_first():
    first, room, _buy = _steps("Cape Town", "gather", port="Hangzhou")
    assert isinstance(first, _DirectIfSupplied) and isinstance(room, _RoomForGoods)
    assert isinstance(first.direct[0], _VoyageStep) and isinstance(first.otherwise[0], _RouteStep)
    assert isinstance(_steps("Dover", "gather", port="Las Palmas")[0], _VoyageStep)


def test_the_way_to_a_village_counts_the_way_back_to_a_harbour():
    m = MissionRunner(subtasks=[], coords=catalogue_coords(), good="Balas Ruby",
                      village="Qashqai Village", days_fn=sailing_days, supply_days=12.0)
    m._from, m._last_world = "Hangzhou", "port"
    first = m._runner_for(SubTask(id="v", kind="sail_to_village", location="",
                                  params={"village": "Qashqai Village"}))[0]
    assert isinstance(first, _DirectIfSupplied)
    from brain.route_stops import days_to_a_harbour, position
    way = sailing_days(position("Hangzhou"), position("Qashqai Village"))
    assert first.days == pytest.approx(way + days_to_a_harbour("Qashqai Village"))


def test_room_before_a_village_is_made_for_the_days_it_takes():
    from brain.route_stops import days_to_a_harbour, position
    facts = {"supply_ratio": ({"name": "trade", "loads": 1621, "goods": 2058}, 0), "fleet_capacity": (5401, 0)}
    with mock.patch("memory.observed_facts.recall", lambda k, **_: facts.get(k)):
        m = MissionRunner(subtasks=[], coords=catalogue_coords(), good="Balas Ruby",
                          village="Qashqai Village", days_fn=sailing_days)
        m._from, m._last_world = "Hangzhou", "port"
        room, voyage = m._runner_for(SubTask(id="v", kind="sail_to_village", location="",
                                             params={"village": "Qashqai Village"}))[:2]
        ask = room.next_goal(None, NS())
    way = sailing_days(position("Hangzhou"), position("Qashqai Village"))
    assert isinstance(voyage, _VoyageStep) and ask.room
    assert ask.days == pytest.approx(way + days_to_a_harbour("Qashqai Village"))


def test_dene_is_not_as_far_as_a_map_stretched_towards_the_poles_says():
    """Tainan, 2026-12-31: 28 days with the way to a harbour, so the fleet loaded for 35. It took 12."""
    from brain.canals import voyage_days
    from brain.sea_distance import ice_open, port_position, village_position
    runner = MissionRunner(subtasks=[], coords=catalogue_coords(), good="Pipe", village="Dene Village",
                           days_fn=voyage_days)
    with ice_open():
        tainan, dene, bay = port_position("Tainan"), village_position("Dene Village"), port_position("Cambridge Bay")
        assert voyage_days(tainan, dene) > 20
        assert 14 < runner._days_to_carry(tainan, dene) < 18
        assert runner._days_to_carry(tainan, dene) + runner._days_to_carry(dene, bay) < 25      # what Trade loads
    assert runner._days_to_carry(port_position("Jakarta"), port_position("Banjarmasin")) \
        == voyage_days(port_position("Jakarta"), port_position("Banjarmasin"))                  # never above the chart


def test_with_no_harbour_to_ask_nothing_changes():
    assert not isinstance(_steps(None, "gather", port="Hangzhou")[0], _DirectIfSupplied)


def test_after_the_village_it_is_the_nearest_port_and_a_route():
    steps = _steps(None, "sail_to_sell", sell_port="Edinburgh")
    assert [type(s) for s in steps[:2]] == [_VoyageStep, _DirectIfSupplied]
    assert [type(s) for s in steps[1].otherwise] == [_RoomForGoods, _RouteStep]


class Step:
    status, reason = "running", ""

    def __init__(self, name):
        self.name = name

    def next_goal(self, result, state):
        if result is None:
            return self.name
        self.status = DONE


@pytest.mark.parametrize("answer, way", [(FINISHED, "direct"), (BLOCKED, "route")])
def test_the_harbours_answer_picks_the_way(answer, way):
    leg = _DirectIfSupplied(20, [Step("direct")], [Step("route")])
    assert leg.next_goal(None, NS()) == LoadSupplies(20)
    assert leg.next_goal(ActivityResult(answer, {}), NS()) == way
    assert leg.next_goal(ActivityResult(FINISHED, {}), NS()) is None and leg.status == DONE


# ── by one port on the way ───────────────────────────────────────────────────

def test_the_port_that_makes_two_legs_of_it():
    """User, 2026-12-31: Buenos Aires to Jakarta is two straight legs by Cape Town, on Trade's 25 days."""
    from brain.route_stops import one_stop, position as at
    assert one_stop(at("Buenos Aires"), at("Jakarta"), 25.3, detour=1) == "Cape Town"
    assert one_stop(at("Buenos Aires"), at("Jakarta"), 17) == "Cape Town"    # none need be LEFT (user, 2027-01-01)
    assert one_stop(at("Buenos Aires"), at("Jakarta"), 13) is None
    assert one_stop(at("London"), at("Kuching"), 17) is None             # one stop is not enough


def _by(*stops):
    """A leg of 30 days on supplies for 25. `stops`: what each look for a port finds."""
    found = list(stops)
    return _DirectIfSupplied(30, [_VoyageStep("Jakarta")], [_RouteStep("Jakarta", 25)], lasts=25,
                             stop=lambda lasts, detour: found.pop(0))


def test_a_port_on_the_way_asks_no_harbour_and_plans_no_route():
    leg = _by("Cape Town")
    with mock.patch.object(_VoyageStep, "next_goal", lambda s, r, st: s.destination if r is None else
                           setattr(s, "status", DONE)):
        assert leg.next_goal(None, NS()) == "Cape Town"
        assert leg.next_goal(ActivityResult(FINISHED, {}), NS()) == "Jakarta"
        assert leg.next_goal(ActivityResult(FINISHED, {}), NS()) is None and leg.status == DONE


@pytest.mark.parametrize("second, way", [("Cape Town", _VoyageStep), (None, _RouteStep)])
def test_a_longer_way_round_waits_for_the_harbours_no(second, way):
    leg = _by(None, second)
    assert leg.next_goal(None, NS()) == LoadSupplies(30)
    with mock.patch("brain.supply_planner.days_aboard", return_value=25.0), \
            mock.patch.object(way, "next_goal", lambda s, r, st: s.destination):
        assert leg.next_goal(ActivityResult(BLOCKED, {}), NS()) == (second or "Jakarta")


@pytest.mark.parametrize("lasts, room, leg_days", [
    (25.3, [], 23), (14.0, [], 12), (8.0, [], 8), (25.3, [_RoomForGoods()], 12)])
def test_the_legs_of_a_route_are_as_long_as_the_supplies_allow(lasts, room, leg_days):
    route = _RouteStep("Jakarta", 12)
    _DirectIfSupplied(40, [], [*room, route])._by_a_route(lasts)
    assert route.leg_days == leg_days


def test_where_the_user_gave_the_stops_only_those_are_taken():
    """The chart alone would stop at Barrow on the way from Tainan to Dene."""
    from brain.activities.route_planner import given_stops
    from brain.route_stops import days_to_a_harbour, one_stop, position as at
    from brain.sea_distance import ice_open
    given = given_stops("Tainan", "Dene Village")
    assert given == ["Edo", "Korf"] and given_stops("London", "Jakarta") == []
    with ice_open():
        back = days_to_a_harbour("Dene Village")
        ends = at("Tainan"), at("Dene Village")
        assert one_stop(*ends, 25.3, back, 3, given) in given
        assert one_stop(*ends, 25.3, back, 3, ["Korf"]) == "Korf"


# ── the direct course is refused ─────────────────────────────────────────────

class Refused(_VoyageStep):
    """A voyage that fails, `sailed` or not."""

    def __init__(self, sailed=""):
        super().__init__("Dene Village", kind="village")
        from brain.sail_runner import SailRunner
        self._sail = SailRunner("Dene Village", kind="village")
        if sailed:
            setattr(self._sail, sailed, True)

    def next_goal(self, result, state):
        if result is None:
            return "direct"
        self.status, self.reason = "failed", "the ship lacks the parts"


def _refused(leg):
    leg.next_goal(None, NS())
    assert leg.next_goal(ActivityResult(FINISHED, {}), NS()) == "direct"
    return leg.next_goal(ActivityResult(BLOCKED, {}), NS())


def test_a_refused_course_is_sailed_by_the_route_once():
    route = _RouteStep("Dene Village", 12)
    leg = _DirectIfSupplied(27.4, [Refused()], [route])
    with mock.patch.object(_RouteStep, "next_goal", lambda s, r, st: "route" if r is None else setattr(
            s, "status", "failed")):
        assert _refused(leg) == "route" and route.leg_days == 27
        assert leg.next_goal(ActivityResult(BLOCKED, {}), NS()) is None
    assert leg.status == "failed" and "lacks the parts" in leg.reason


@pytest.mark.parametrize("sailed", ["_seen_sea", "_departure_ok", "_resupplied"])
def test_a_voyage_that_began_is_not_begun_again(sailed):
    leg = _DirectIfSupplied(27.4, [Refused(sailed)], [Step("route")])
    assert _refused(leg) is None and leg.status == "failed"


def _leaving(village, place, kind="gather"):
    from brain.mission_runner import InAChain
    m = MissionRunner(subtasks=[], coords=catalogue_coords(), good="Pipe", village="Amis Village",
                      days_fn=sailing_days, chain=InAChain(came_from=village))
    m._last_world = "village"
    return m._from_the_last_village(place)[0]


def test_the_supplies_are_read_once_the_village_is_left():
    from brain.activities.sea import ClearOfTheVillage, ReadHold
    look, seen = _leaving("Bororó Village", "Jakarta"), []
    look.ways = lambda days: seen.append(days) or [Step("there")]
    assert isinstance(look.next_goal(None, NS(state="village")), ClearOfTheVillage)
    assert isinstance(look.next_goal(None, NS(state="sea")), ReadHold)
    assert isinstance(look.next_goal(ActivityResult(WORKING, {}), NS(state="sea")), ReadHold)
    look.next_goal(ActivityResult(FINISHED, {"supply_days": 17.2}), NS(state="sea"))
    assert seen == [17.2]


@pytest.mark.parametrize("place, aboard, first", [
    ("Jakarta", 17.0, "Cape Town"),          # user, 2027-01-01: 17 days are enough for it
    ("Jakarta", 13.0, "Buenos Aires"),
    ("Cape Town", 17.0, "Cape Town"),
    ("Cape Town", 13.0, "Buenos Aires"),
    ("Jakarta", None, "Buenos Aires")])      # unread: what was planned to be aboard
def test_the_next_stop_is_picked_by_what_is_aboard(place, aboard, first):
    from brain.activities.world_map import ReadCargoPrice
    look = _leaving("Bororó Village", place)
    with mock.patch("brain.supply_planner.days_aboard", return_value=25.0):
        prices, voyage = look.ways(aboard)[:2]
    assert isinstance(prices.goal, ReadCargoPrice) and prices.support      # the map is opened to sail anyway
    assert voyage.destination == first


def test_from_amis_to_dene_round_the_waters_the_fleet_cannot_sail():
    from brain.activities.route_planner import _next_known, known_stops
    from brain.mission_runner import InAChain
    from brain.route_stops import days_to_a_harbour, position
    from brain.sea_distance import ice_open
    with ice_open():
        m = MissionRunner(subtasks=[], coords=catalogue_coords(), good="Pipe", village="Dene Village",
                          days_fn=sailing_days, chain=InAChain(came_from="Amis Village"))
        m._last_world = "village"
        leg = SubTask(id="v", kind="sail_to_village", location="", params={"village": "Dene Village"})
        look, = m._runner_for(leg)
        _prices, harbour, on = look.ways(5.0)
        assert harbour.destination == "Tainan" and isinstance(on, _DirectIfSupplied)
        assert on.direct[0].destination == on.otherwise[0].destination == "Dene Village"
        most = int(on.days) - days_to_a_harbour("Dene Village")
        known = known_stops(harbour.destination, "Dene Village")
        assert known == ["Edo", "Korf", "Dene Village"]
        assert all(sailing_days(position(a), position(b)) < most
                   for a, b in zip([harbour.destination, *known], known))

        # A restart in that harbour with the supplies aboard asks no harbour, and has the same way out.
        m._from, m._last_world = "Tainan", "port"
        with mock.patch.object(m, "_carried", return_value=30.0):
            again = [s for s in m._runner_for(leg) if isinstance(s, _DirectIfSupplied)]
        assert isinstance(again[0]._steps[0], _VoyageStep) and isinstance(again[0].otherwise[0], _RouteStep)

    to = "Dene Village"
    assert _next_known(known, [], [], to) == "Edo"
    assert _next_known(known, [], ["Edo"], to) == "Korf"
    assert _next_known(known, ["Korf"], [], to) == to
    assert _next_known(known, ["Edo"], ["Korf"], to) is None        # then the chart's own offers
    assert _next_known(known, ["Edo", "Unalaska"], [], to) is None


TRADE = {"name": "trade", "loads": 1621, "goods": 476}


@pytest.mark.parametrize("picked, need, aboard, goes", [
    (None, None, 0, False), ({**TRADE, "name": "custom"}, None, 0, False),
    (TRADE, None, 0, True),                                   # the way home: all the room there is
    (TRADE, 532, 476, False),                                 # Cape Town, 2026-12-30
    (TRADE, 3304, 476, False), (TRADE, 3305, 476, True),      # the last unit that fits
    (TRADE, 2000, 2000, True),                                # bought since the harbour was seen
    ({"name": "adventure", "loads": 5400, "goods": 1}, 168, 0, True)])
def test_the_harbour_is_visited_before_buying_only_when_room_is_needed(picked, need, aboard, goes):
    facts = {"supply_ratio": picked, "fleet_capacity": 5401}
    with mock.patch("memory.observed_facts.recall", lambda k: facts[k] and (facts[k], 9.0)):
        step = _RoomForGoods(need, aboard)
        assert step.next_goal(None, NS()) == (LoadSupplies() if goes else None)


def test_the_village_is_left_for_with_room_for_what_it_gives():
    """Svear, 2026-12-30: 4,284 planned, 4,936 given, and Trade's 1,621 aboard."""
    m = MissionRunner(subtasks=[], coords=catalogue_coords(), good="Holiday Cookie",
                      village="Svear Village", days_fn=sailing_days, supply_days=12.0, output=4284)
    m._from, m._last_world = "Bremen", "port"
    m._materials_aboard = {"flour": 1526, "honey": 1022, "butter": 511, "ginger": 511}
    leg = SubTask(id="v", kind="sail_to_village", location="", params={"village": "Svear Village"})
    room, sail = m._runner_for(leg)[:2]
    assert isinstance(room, _RoomForGoods) and isinstance(sail, _VoyageStep)
    assert (room.need, room.aboard) == (5141 - 3570, 3570)
    with mock.patch("memory.observed_facts.recall",
                    lambda k: ({"supply_ratio": TRADE, "fleet_capacity": 5401}[k], 9.0)):
        ask = room.next_goal(None, NS())
    assert ask.room and ask.days < 7
    harbour = Harbour(goods=3570, lit="trade", water=811, food=810)
    assert harbour.run(ask)[0].status == FINISHED and harbour.lit == "custom"
    m._from, m._last_world = None, "village"
    assert not isinstance(m._runner_for(leg)[0], _RoomForGoods), "no harbour to ask"


@pytest.mark.parametrize("kind, read, believed", [
    ("port", [14, 13, 7, 45, 6], [14, 13, 7, 5, 6]),          # 2026-12-22
    ("port", [415, 14], [15, 14]), ("port", [613, 12], [13, 12]),
    ("port", [48, 47], [48, 47]),                             # the Adventure ratio
    ("port", [5, 14], [5, 14]),                               # the 5 may be what was misread
    ("port", [3, 45, 40], [3, None, None]),
    ("route", [7, 45], [7, 45])])
def test_supplies_do_not_grow_at_sea(kind, read, believed):
    from brain.sail_runner import SailRunner
    sail = SailRunner("Riga", kind=kind)
    assert [sail._believed(d) for d in read] == believed
