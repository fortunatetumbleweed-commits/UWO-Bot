"""The Pipe voyage from London to Suez, against a pretend game: every work order of every stage is
answered the way the activities answer it, and the hold is counted.

What is watched: nothing a later stage needs is sold or thrown away, each barter happens at its own
village, a restart goes on where the last run stopped, and the way home is the route that was saved.
"""
from __future__ import annotations

import functools
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from brain import bazaar_runner, mission_progress, run_goal
from brain import barter_chain_command as cc
from brain import sea_distance as sd
from brain import two_day_barter as td
from brain.activities import route_planner
from brain.barter_command import parse_barter_command, run_barter_command
from brain.dispatcher import BLOCKED, FINISHED, WORKING, ActivityResult
from memory.barter_kb import all_recipes, amity_at_least
from tests.test_a_barter_in_stages import OFFERS

RESET = datetime(2027, 1, 5, 0, 0, tzinfo=td.KST)
BAZAAR = "barter Pipe at Dene Village over two days, and sail to Suez and sell at the bazaar"
TEST_VOYAGE = "barter Pipe at Dene Village over two days, and sail to Suez without selling"
STOPS = ["Cambridge Bay", "Nutak", "Lisboa", "Port Said"]
SELLS = {}
for _r in all_recipes():
    for _i in _r.inputs:
        for _p in _i.source_ports:
            SELLS.setdefault(_p, set()).add(_i.material)


class Killed(Exception):
    pass


class Game:
    """The fleet, its hold and the clock."""

    def __init__(self):
        self.place, self.village, self.course = "London", False, None
        self.hold = {"Water": 400, "Food": 400, "Old Rope": 900}
        self.now = (RESET - timedelta(hours=3, minutes=40)).timestamp()
        self.day_of = {}                       # village -> the day its rounds were last shown for
        self.played = {}
        self.sold, self.log, self.asked, self.barters = {}, [], [], {}
        self.kill = None                       # raise when this says so
        self.red = False
        self.bazaar = (RESET, RESET + timedelta(hours=1))
        self.grade = dict.fromkeys(("Bororó Village", "Amis Village", "Dene Village"), "Friendly")
        self.falls = {}                        # village -> rounds after which its amity has fallen
        self.gifts = {}                        # village -> what each gift there costs in blue gems, 0: a token
        self.paid = 0

    def clock(self):
        return self.now

    def state(self):
        where = "sea" if self.place is None else "village" if self.village else "port_overworld"
        return NS(state=where, port=None if self.village else self.place, frame=None)

    def run(self, runner, **_):
        result = None
        for _n in range(900):
            goal = runner.next_goal(result, self.state())
            if goal is None:
                return runner
            self.asked.append(goal)
            self.now += 20
            if self.kill and self.kill(self, goal):
                raise Killed
            result = getattr(self, "on_" + type(goal).__name__)(goal)
        raise AssertionError(f"no end to it: {[str(g) for g in self.asked[-6:]]}")

    def done(self, **seen):
        return ActivityResult(FINISHED, seen)

    # ── sailing
    def on_Depart(self, g):
        assert self.place and not self.village, "only a port has a harbour"
        self.place = None
        return self.done()

    def on_ChooseDestination(self, g):
        self.place, self.village = None, False
        to = g.ends_at if g.kind == "route" else g.where
        self.course = (to, to.endswith("Village"))
        self.log.append(f"course: {g.where}")
        return self.done()

    def on_ArriveAshore(self, g):
        if self.place is None:
            assert self.course, "at sea with no course"
            self.now += 300
            (self.place, self.village), self.course = self.course, None
            return ActivityResult(WORKING, {"supply_days": 12, "eta_days": 1})
        return self.done(port=None if self.village else self.place)

    def on_LoadSupplies(self, g):
        assert self.place and not self.village
        return self.done() if (g.days or 0) <= 14 else ActivityResult(BLOCKED, {}, detail="too long")

    def on_ReadHold(self, g):
        assert not self.village, "a village has no menu to read the hold from"
        return self.done(cargo_used=1, cargo_capacity=5401)

    def on_PlanRoute(self, g):
        self.log.append(f"planned: {g.leaves_from or g.origin} -> {g.to}")
        if self.red:
            return ActivityResult(BLOCKED, {}, detail="the leg from Cambridge Bay to Nutak is no good: "
                                                      "its leg is drawn red")
        stops = list(g.stops) or [g.to]
        name = f"Sailing Route {len(self.log)}"
        route_planner._write_bot_routes(route_planner.bot_routes() + [name],
                                        stops={route_planner._leg(g.leaves_from or g.origin, g.to): stops})
        return self.done(route=name, stops=stops, days=[9, 4, 6, 5][:len(stops)])

    def on_UseCanal(self, g):
        assert self.place == "Port Said"
        self.place = g.to
        return self.done()

    # ── the market
    def on_FreeHold(self, g):
        return self._sell({m: q for m, q in self.hold.items() if m not in g.keep})

    def on_TrimHold(self, g):
        return self._sell({m: self.hold.get(m, 0) - q for m, q in g.keep_qty.items()
                           if self.hold.get(m, 0) > q})

    def _sell(self, goods):
        assert self.place and not self.village, "no market here"
        for m, q in goods.items():
            self.sold[m] = self.sold.get(m, 0) + q
            self.hold[m] -= q
        return self.done(sold=list(goods))

    def on_Hold(self, g):
        for m, want in g.orders.items():
            if m in SELLS[self.place] and self.hold.get(m, 0) < want:
                self.hold[m] = want + 37                       # whole shelves: a little over
        states = {m: {"have": self.hold.get(m, 0), "want": q,
                      "state": "met" if self.hold.get(m, 0) >= q else "short"}
                  for m, q in g.orders.items()}
        self.log.append(f"bought at {self.place}")
        return self.done(met=all(s["state"] == "met" for s in states.values()), materials=states)

    # ── the village
    def on_Barter(self, g):
        assert self.village and self.place == g.village, f"{g} at {self.place}"
        o, n = OFFERS[g.good], 0
        assert g.needs_grade == {"Pipe": "Friendly", "Guinea Pig": "Trusting"}.get(g.good)
        self.day_of.setdefault(g.village, self.now >= RESET.timestamp())
        day = (g.village, self.day_of[g.village])
        already = self.barters.get(g, 0)
        while (amity_at_least(self.grade[g.village], g.needs_grade) and all(self.hold.get(m, 0) >= q for m, q in o.materials.items())
               and self.played.get(day, 0) < 7
               and (g.most_rounds is None or already + n < g.most_rounds)
               and not (g.leave_by and self.now + 65 > g.leave_by)):
            for m, q in o.materials.items():
                self.hold[m] -= q
            self.hold[g.good] = self.hold.get(g.good, 0) + o.obtain
            self.played[day], n, self.now = self.played.get(day, 0) + 1, n + 1, self.now + 65
            if self.falls.get(g.village) == self.played[day]:
                self.grade[g.village] = "Favorable"
        self.barters[g] = already + n
        self.log.append(f"{n} rounds at {g.village}")
        funded = min(self.hold.get(m, 0) // q for m, q in o.materials.items())
        low = not amity_at_least(self.grade[g.village], g.needs_grade)
        return self.done(rounds_committed=already + n, rounds_funded=funded,
                         **({"grade_lost": self.grade[g.village]} if low else {}))

    def on_AmityAtLeast(self, g):
        assert self.village and self.place == g.village
        costs = self.gifts.get(g.village) or []
        if not costs or costs[0] > g.blue_gems:
            return ActivityResult(BLOCKED, {"blue_gems_spent": 0}, detail="no gift can be given")
        cost = costs.pop(0)
        self.paid += cost
        self.grade[g.village] = "Friendly"
        self.log.append(f"gift at {g.village}")
        return self.done(blue_gems_spent=cost)

    def on_WaitInVillage(self, g):
        self.now = max(self.now, g.until + 1)
        return self.done()

    on_WaitAshore = on_WaitInVillage

    def on_ClearOfTheVillage(self, g):
        self.beside, self.place, self.village = self.place, None, False
        return self.done()

    def on_EnterFromTheList(self, g):
        self.place, self.village = self.beside, True
        self.day_of[self.place] = self.now >= RESET.timestamp()
        return self.done()

    # ── the bazaar
    def on_ReadEventSchedule(self, g):
        return self.done(events=[NS(kind="Bazaar", goods="Sundries", city="Suez", start=self.bazaar[0],
                                    end=self.bazaar[1])])

    def on_LookAtGood(self, g):
        return self.done(category="Sundries")

    def on_SellHold(self, g):
        assert g.only == ("Pipe",) and g.min_index == 150 and self.place == "Suez"
        assert self.bazaar[0].timestamp() <= self.now < self.bazaar[1].timestamp()
        return self._sell({"Pipe": self.hold["Pipe"]})


@pytest.fixture(scope="module")
def once():
    """The plan is the same every time and takes the chart ten seconds, so it and the chart's maps are
    kept from test to test."""
    with sd.ice_open(), pytest.MonkeyPatch.context() as mp:
        mp.setattr(sd, "_cells_from", functools.lru_cache(maxsize=48)(sd._cells_from.__wrapped__))
        yield {}


@pytest.fixture
def game(monkeypatch, tmp_path, once):
    g = Game()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(g.now, tz or timezone.utc)

    def plan(offers, final, most, **kw):
        key = (most, kw["kept_days"], kw["low_yield"])
        if key not in once:
            once[key] = real(offers, final, most, **kw)
        return once[key]
    real = cc.plan_chain
    monkeypatch.setattr(cc, "plan_chain", plan)
    monkeypatch.setattr(cc, "datetime", Clock)
    monkeypatch.setattr(cc, "_read", lambda village, good: (OFFERS[good], 7, g.grade[village], good == g.locked))
    monkeypatch.setattr(run_goal, "run_task", g.run)
    monkeypatch.setattr(td, "TwoDayBarter", functools.partial(td.TwoDayBarter, clock=g.clock))
    monkeypatch.setattr(cc, "WayHome", functools.partial(cc.WayHome, clock=g.clock))
    monkeypatch.setattr(bazaar_runner, "BazaarSale", functools.partial(
        bazaar_runner.BazaarSale, clock=lambda: datetime.fromtimestamp(g.now, timezone.utc)))
    monkeypatch.setattr(route_planner, "_BOT_ROUTES", tmp_path / "bot_routes.json")
    monkeypatch.setattr("brain.barter_command.establish_position",
                        lambda: {"ok": True, "state": g.state().state, "port": g.state().port},
                        raising=False)
    g.locked = None
    return g


def go(game, command=BAZAAR):
    here = {"state": game.state().state, "port": game.state().port}
    return cc.run_chain(parse_barter_command(command), here=here, capacity=5401)


def all_was_kept(game):
    assert set(game.sold) <= {"Old Rope", "Pipe", *(m for s in SELLS.values() for m in s)}
    for made in ("Guinea Pig", "Reeves's muntjac"):
        assert made not in game.sold


# ── the whole voyage ─────────────────────────────────────────────────────────

def test_from_london_to_the_bazaar(game):
    res = go(game)
    assert res["ok"], res["reason"]
    assert [x for x in game.log if "rounds at" in x] == [
        "2 rounds at Bororó Village", "1 rounds at Amis Village", "7 rounds at Dene Village",
        "7 rounds at Dene Village"]
    all_was_kept(game)
    assert game.sold["Old Rope"] == 900 and game.sold["Pipe"] == 14 * 339
    assert mission_progress.current() is None
    # Planned and saved before the first purchase, and sailed from Dene without planning again.
    assert game.log[0] == "planned: Dene Village -> Port Said"
    after = game.log[max(i for i, x in enumerate(game.log) if "Dene" in x and "rounds" in x):]
    assert not any("planned" in x for x in after)
    name = route_planner.route_from("Dene Village", "Port Said")[0]
    assert f"course: {name}" in after


def test_the_test_voyage_waits_for_nothing_and_is_timed(game):
    res = go(game, TEST_VOYAGE)
    assert res["ok"], res["reason"]
    assert game.hold["Pipe"] == 14 * 339 and "Pipe" not in game.sold
    assert not any(type(g).__name__ in ("ReadEventSchedule", "WaitAshore", "SellHold") for g in game.asked)
    marks = res["marks"]
    assert list(marks) == ["left Dene Village", "reached Port Said", "through the canal", "ready to sell"]
    assert sorted(marks.values()) == list(marks.values())


# ── what stops it before anything is bought ──────────────────────────────────

def nothing_was_bought(game, res):
    assert not res["ok"] and not any("bought" in x for x in game.log) and not game.sold
    assert mission_progress.current() is None


@pytest.mark.parametrize("good, village, grade", [
    ("Reeves's muntjac", "Amis Village", "Neutral"),     # what its lock takes is not known
    ("Guinea Pig", "Bororó Village", "Trusting"),        # not the amity, then
    ("Pipe", "Dene Village", None)])                     # nor read
def test_a_lock_that_gifts_may_not_open(game, good, village, grade):
    game.locked, game.grade[village] = good, grade
    res = go(game)
    nothing_was_bought(game, res)
    assert f"{good} is locked at {village}" in res["reason"] and not game.log


# ── goods that take an amity grade ───────────────────────────────────────────

GEMS = BAZAAR + ", spending up to 100 blue gems on gifts"


def played(game):
    return [x for x in game.log if ("rounds at" in x and x[0] != "0") or "gift" in x]


def test_gifts_open_the_locks_and_win_a_lost_grade_back(game):
    game.locked = "Guinea Pig"
    game.grade.update({"Bororó Village": "Neutral", "Dene Village": "Neutral"})
    game.gifts = {"Bororó Village": [0, 0], "Dene Village": [30, 0, 50]}
    game.falls = {"Bororó Village": 1, "Dene Village": 4}
    res = go(game, GEMS)
    assert res["ok"], res["reason"]
    assert played(game) == [
        "gift at Bororó Village", "1 rounds at Bororó Village", "gift at Bororó Village",
        "1 rounds at Bororó Village", "1 rounds at Amis Village",
        "gift at Dene Village", "4 rounds at Dene Village", "gift at Dene Village",
        "3 rounds at Dene Village", "4 rounds at Dene Village", "gift at Dene Village",
        "3 rounds at Dene Village"]
    assert game.sold["Pipe"] == 14 * 339 and game.paid == 80


def test_no_more_gifts_at_the_last_village_and_the_pipe_is_sold(game):
    game.falls, game.gifts = {"Dene Village": 4}, {"Dene Village": [101]}
    res = go(game, GEMS)
    assert res["ok"], res["reason"]
    assert game.sold["Pipe"] == 4 * 339 and game.paid == 0


def test_no_gift_at_an_earlier_village_stops_there(game):
    game.grade["Bororó Village"] = "Neutral"
    res = go(game, GEMS)
    assert not res["ok"] and "Guinea Pig takes Trusting amity at Bororó Village" in res["reason"]
    assert "Bororó" in game.place and not game.sold.get("Pipe")


def test_a_restart_remembers_the_gems(game):
    """Killed after 60 of the 100 were spent at the first village, and again at the last."""
    game.grade.update({"Bororó Village": "Neutral", "Dene Village": "Neutral"})
    game.gifts = {"Bororó Village": [60], "Dene Village": [30, 30]}
    game.falls = {"Dene Village": 4}
    for stop in (at("Barter", "Amis Village"), at("Barter", "Dene Village", 2)):
        game.kill = stop
        with pytest.raises(Killed):
            go(game, GEMS)
    game.kill = None
    res = go(game, GEMS)
    assert res["ok"], res["reason"]
    assert game.paid == 90 and game.sold["Pipe"] == 4 * 339


def test_the_limit_may_be_changed_for_a_restart(game):
    game.grade["Bororó Village"], game.gifts = "Neutral", {"Bororó Village": [60]}
    assert not go(game)["ok"]
    bought = [x for x in game.log if "bought" in x]
    assert go(game, GEMS)["ok"] and game.paid == 60
    assert [x for x in game.log if "bought at Den Helder" in x] == [x for x in bought if "Den Helder" in x]


def test_a_red_leg_on_the_way_home(game):
    game.red = True
    res = go(game)
    nothing_was_bought(game, res)
    assert "Cambridge Bay to Nutak" in res["reason"] and "red" in res["reason"]


def test_a_bazaar_nobody_can_reach(game):
    game.bazaar = (RESET + timedelta(hours=-3), RESET + timedelta(minutes=30))
    res = go(game)
    nothing_was_bought(game, res)
    assert "no bazaar" in res["reason"]


def test_the_wrong_time_of_day(game):
    game.now = (RESET - timedelta(hours=12)).timestamp()
    res = go(game)
    nothing_was_bought(game, res)
    assert "Start between" in res["reason"] and not game.log


# ── leaving in time ──────────────────────────────────────────────────────────

def test_it_leaves_with_rounds_unplayed_to_reach_the_bazaar(game):
    game.bazaar = (RESET, RESET + timedelta(minutes=55))
    res = go(game)
    assert res["ok"], res["reason"]
    left = datetime.fromtimestamp(res["marks"]["left Dene Village"], timezone.utc)
    assert left <= td.leave_by(game.bazaar[1], res["chain"].home) + timedelta(minutes=3)
    assert game.sold["Pipe"] <= 14 * 339


# ── a restart ────────────────────────────────────────────────────────────────

def at(kind, place=None, nth=1):
    """Stop the bot at the nth order of this kind, given at `place` (None: at sea or anywhere)."""
    count = [0]

    def when(game, goal):
        if type(goal).__name__ == kind and (place is None or game.place == place):
            count[0] += 1
            return count[0] == nth
        return False
    return when


@pytest.mark.parametrize("stop", [
    at("Hold", "Gijón"), at("Barter", "Bororó Village"), at("ChooseDestination", "Jakarta"),
    at("Barter", "Amis Village"), at("Barter", "Dene Village"), at("WaitInVillage"),
    at("UseCanal"), at("LookAtGood")],
    ids=["gathering", "first village", "between the villages", "second village", "last village",
         "waiting for the reset", "at the canal", "at the bazaar"])
def test_a_restart_goes_on(game, stop):
    game.kill = stop
    with pytest.raises(Killed):
        go(game)
    game.kill, before = None, len(game.log)
    res = go(game)
    assert res["ok"], res["reason"]
    all_was_kept(game)
    assert game.sold["Pipe"] == 14 * 339
    played = [x for x in game.log if "rounds at" in x and not x.startswith("0")]
    assert played == ["2 rounds at Bororó Village", "1 rounds at Amis Village", "7 rounds at Dene Village",
                      "7 rounds at Dene Village"]
    bought = [x for x in game.log if "bought" in x]
    assert len(bought) == len(set(bought)), "a port was bought at twice"
    assert not any("Dene Village -> Port Said" in x for x in game.log[before:])


@pytest.mark.parametrize("village, nth", [("Bororó Village", 1), ("Amis Village", 1)])
def test_a_restart_in_the_village_just_played_is_not_an_arrival(game, village, nth):
    """The next stage has begun and the fleet still stands in the village of the one before."""
    game.kill = lambda g, goal: g.place == village and type(goal).__name__ == "ChooseDestination"
    with pytest.raises(Killed):
        go(game)
    game.kill = None
    assert go(game)["ok"]
    assert game.sold["Pipe"] == 14 * 339


def test_the_ordinary_command_hands_over(monkeypatch):
    seen = []
    monkeypatch.setattr(cc, "run_chain", lambda cmd, **kw: seen.append((cmd.good, kw)) or {"ok": True})
    assert run_barter_command(BAZAAR, dry_run=True, cargo_capacity=5401, from_port="London")["ok"]
    assert seen == [("Pipe", {"here": None, "dry_run": True, "capacity": 5401, "from_port": "London"})]
    plain = parse_barter_command("barter Pig Iron at Svear Village")
    assert not cc.takes_over(plain, None)
    pipe = parse_barter_command(BAZAAR)
    assert cc.takes_over(pipe, {"state": "port_overworld"})
    assert not cc.takes_over(pipe, {"state": "village"})          # the materials may be aboard


def test_the_dry_run_prints_the_whole_voyage(game):
    game.locked, game.grade["Dene Village"] = "Reeves's muntjac", "Neutral"
    res = cc.run_chain(parse_barter_command(BAZAAR), dry_run=True, capacity=5401, from_port="London")
    text = res["chain_text"]
    assert not res["ok"] and "PROBLEM: Reeves's muntjac is locked at Amis Village" in text and not game.log
    places = [ln.split(".", 1)[1].split(":")[0].strip() for ln in text.splitlines() if ln[4:5] == "."]
    assert places == ["Den Helder", "Gijón", "Santa Island", "San Juan", "Porlamar", "Bororó Village",
                      "Jakarta", "Banjarmasin", "Amis Village", "Dene Village"]
    for words in ("barter 14 round(s): 728 Ebony, 588 Guinea Pig, 588 Reeves's muntjac", "leaves Dene Village by",
                  "gifts at Dene Village: Pipe takes Friendly amity and the village is at Neutral. The plan "
                  "counts on the 7 rounds a day of Friendly", "the command allows no blue gems",
                  "Cambridge Bay -> Nutak -> Lisboa -> Port Said, the canal to Suez"):
        assert words in text
