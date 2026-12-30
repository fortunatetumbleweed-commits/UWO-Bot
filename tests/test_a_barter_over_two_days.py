"""Today's rounds, the daily reset, then the new day's, in one mission (user, 2026-12-29).

Offline: a clock, and a village that answers the way the game does. Its rounds come back only to a
fleet that ENTERS after the reset.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from brain import barter_command, mission_progress
from brain import two_day_barter as td
from brain.activities.sea import ArriveAshore, ClearOfTheVillage, EnterFromTheList
from brain.activities.village import (NEGOTIATED_ROUND_S, PLAIN_ROUND_S, Barter, VillageActivity,
                                      WaitInVillage)
from brain.activities.world_map import ChooseDestination, ReadEventSchedule
from brain.barter_command import parse_barter_command
from brain.dispatcher import BLOCKED, FINISHED, WORKING, ActivityResult
from brain.mission_runner import DONE as MISSION_DONE
from brain.mission_runner import MissionRunner
from brain.village_context import BARTER_PANEL_READY

RESET = datetime(2026, 12, 30, 0, 0, tzinfo=td.KST)
RUBY = ("barter Balas Ruby at Qashqai Village over two days, and sail to Edinburgh and sell at the "
        "bazaar, carrying 12 days of supply")
MINUTE = 60.0


# ── the command ──────────────────────────────────────────────────────────────

def test_the_command_says_so_and_only_then():
    cmd = parse_barter_command(RUBY)
    assert (cmd.two_days, cmd.village, cmd.tail_value, cmd.bazaar, cmd.supply_days) == (
        True, "Qashqai Village", "Edinburgh", True, 12.0)
    assert parse_barter_command(cmd.describe()) == cmd
    plain = parse_barter_command(RUBY.replace(" over two days", ""))
    assert plain.two_days is False and plain.village == "Qashqai Village"


# ── the times, before anything is bought ─────────────────────────────────────

def test_the_arrival():
    trip = timedelta(hours=1)
    ok = td.check_arrival(RESET - timedelta(hours=2), trip)
    assert (ok.verdict, ok.reset) == (td.GO, RESET)
    assert td.check_arrival(RESET - timedelta(minutes=70), trip).verdict == td.NORMAL     # 10 min left
    assert td.check_arrival(RESET + timedelta(minutes=5), trip).verdict == td.STOP        # a day early
    early = td.check_arrival(RESET - timedelta(hours=5), trip)
    assert early.verdict == td.STOP
    assert td._at(RESET - timedelta(hours=4)) in early.why                                 # when to start
    assert td.check_arrival(RESET, None).verdict == td.NORMAL
    assert td.check_arrival(RESET - timedelta(minutes=5), timedelta(0)).verdict == td.GO  # there already


def bazaar(starts, ends, city="Edinburgh", kind="Bazaar"):
    return NS(kind=kind, goods="Jewelry", city=city, start=starts, end=ends)


def test_the_bazaar_of_the_trick_is_reached():
    """09:00-10:00 US Central, the hour that begins at the reset, 36 minutes' sail away."""
    times, sail = td.Times(td.GO, "", RESET), timedelta(minutes=36)
    got = td.check_bazaar(times, [bazaar(RESET, RESET + timedelta(hours=1))], "Edinburgh", sail)
    assert (got.verdict, got.bazaar_ends) == (td.GO, RESET + timedelta(hours=1))
    assert td.leave_by(got.bazaar_ends, sail) == RESET + timedelta(minutes=13)


@pytest.mark.parametrize("events, sail", [
    ([], 36),
    ([bazaar(RESET, RESET + timedelta(hours=1), city="London")], 36),
    ([bazaar(RESET, RESET + timedelta(hours=1))], 43),             # not even three rounds
    ([bazaar(RESET + timedelta(hours=9), RESET + timedelta(hours=10))], 36),   # hours of waiting
    ([bazaar(RESET, RESET + timedelta(hours=1))], None)])
def test_a_bazaar_that_would_be_missed_means_an_ordinary_run(events, sail):
    sail = None if sail is None else timedelta(minutes=sail)
    assert td.check_bazaar(td.Times(td.GO, "", RESET), events, "Edinburgh", sail).verdict == td.NORMAL


def test_materials_are_bought_for_a_low_yield():
    from brain.barter_quantity import plan_barter_rounds, plan_two_days
    needs = {"Jewelry": 171}
    both = plan_two_days(501, needs, 6, 7, 5017, cushion=0)
    assert both.rounds == 13
    assert both.total_needs == {"Jewelry": 13 * 171}
    assert plan_barter_rounds(501, needs, 6, 5017, cushion=0).rounds == 6


# ── the runner, against a village that behaves ───────────────────────────────

class World:
    """`before` the reset, in the village. Materials for `funded` rounds."""

    list_works = True

    def __init__(self, before=60 * MINUTE, today=6, funded=13, leave_in=None, round_s=60.0, **kw):
        self.now = RESET.timestamp() - before
        self.where, self.entered, self.rounds = "village", self.now, today
        self.funded, self.round_s, self.log = funded, round_s, []
        self.notes = []
        leave = None if leave_in is None else RESET.timestamp() + leave_in
        self.runner = td.TwoDayBarter(good="Balas Ruby", village="Qashqai Village",
                                      reset=RESET.timestamp(), leave_by=leave,
                                      **{"entered": self.now, **kw}, clock=lambda: self.now,
                                      note=lambda **k: self.notes.append(k))

    def play(self, steps=60):
        result = None
        for _ in range(steps):
            goal = self.runner.next_goal(result, NS(state=self.where, port=None))
            if goal is None:
                return self
            result = self.answer(goal)
        raise AssertionError(f"never ended: {self.log}")

    def answer(self, goal):
        if isinstance(goal, Barter):
            assert self.where == "village"
            n = 0
            while self.rounds and self.funded and (
                    goal.leave_by is None or self.now + self.round_s <= goal.leave_by):
                self.now += self.round_s
                self.rounds, self.funded, n = self.rounds - 1, self.funded - 1, n + 1
            self.log.append(("day one" if goal.rounds_later else "day two", n))
            return ActivityResult(FINISHED, {"rounds_committed": n, "rounds_funded": self.funded})
        if isinstance(goal, WaitInVillage):
            assert self.where == "village"
            if self.now >= goal.until:
                self.log.append("waited")
                return ActivityResult(FINISHED, {})
            self.now = min(goal.until, self.now + 600)
            return ActivityResult(WORKING, {})
        if isinstance(goal, ClearOfTheVillage):
            self.where = "sea"
            self.log.append("left")
            return ActivityResult(FINISHED, {})
        if isinstance(goal, EnterFromTheList):
            assert (goal.village, self.where) == ("Qashqai Village", "sea")
            if not self.list_works:
                return ActivityResult(BLOCKED, {}, detail="not listed")
            self.log.append("by the list")
            return self.go_in(ActivityResult(WORKING, {}))
        if isinstance(goal, ChooseDestination):
            assert (goal.where, goal.kind) == ("Qashqai Village", "village")
            self.now += 90
            return ActivityResult(FINISHED, {})
        assert isinstance(goal, ArriveAshore), goal
        self.log.append("by the map")
        return self.go_in(ActivityResult(FINISHED, {}))

    def go_in(self, result):
        self.where = "village"
        if self.now >= RESET.timestamp() > self.entered:
            self.rounds = 7
        self.entered = self.now
        return result


def test_two_days():
    w = World().play()
    assert w.log == [("day one", 6), "waited", "left", "by the list", ("day two", 7)]
    assert w.runner.status == td.DONE
    assert w.notes == [{"entered_at": w.entered}]


def test_the_map_is_the_way_in_when_the_list_is_not():
    w = World()
    w.list_works = False
    assert w.play().log == [("day one", 6), "waited", "left", "by the map", ("day two", 7)]
    assert w.runner.status == td.DONE
    step = td._BackIn("Qashqai Village", left_at=1.0)       # a tap that opened the map instead
    assert isinstance(step.next_goal(None, NS(state="sea")), EnterFromTheList)
    assert isinstance(step.next_goal(None, NS(state="world_map")), ChooseDestination)


def test_day_two_stops_in_time_for_the_bazaar():
    w = World(leave_in=13 * MINUTE, round_s=120.0).play()
    assert w.log[-1][0] == "day two" and 3 <= w.log[-1][1] < 7
    assert w.now <= RESET.timestamp() + 13 * MINUTE
    assert w.runner.status == td.DONE


def test_no_wait_when_the_materials_are_gone():
    assert World(funded=6).play().log == [("day one", 6)]


def test_no_wait_when_the_new_day_is_too_late_for_the_bazaar():
    assert World(leave_in=3 * MINUTE).play().log == [("day one", 6)]


def test_midnight_passes_during_day_one():
    assert World(before=2 * MINUTE).play().log == [("day one", 6), "left", "by the list", ("day two", 7)]


@pytest.mark.parametrize("before, entered_before, today, want", [
    (30 * MINUTE, 60 * MINUTE, 0, [("day one", 0), "waited", "left", "by the list", ("day two", 7)]),
    (-5 * MINUTE, 60 * MINUTE, 0, ["left", "by the list", ("day two", 7)]),       # not entered again yet
    (-9 * MINUTE, -5 * MINUTE, 4, [("day two", 4)])])                         # in the middle of day two
def test_a_restart_picks_up_where_it_was(before, entered_before, today, want):
    w = World(before=before, today=today, funded=9, entered=RESET.timestamp() - entered_before)
    w.entered = RESET.timestamp() - entered_before
    assert w.play().log == want


def test_a_restart_at_sea_enters_the_village():
    w = World(before=-5 * MINUTE, today=0, entered=0.0)
    w.where, w.entered = "sea", 0.0
    assert w.play().log == ["by the map", ("day two", 7)]


def test_a_new_day_without_one_round_is_entered_once_more_and_only_once():
    """The fleet took itself for gone and had not left: its entry is newer than the reset, the
    village's is not."""
    w = World(before=-5 * MINUTE, today=0, entered=RESET.timestamp() + 2 * MINUTE)
    w.entered = 0.0
    assert w.play().log == [("day two", 0), "left", "by the list", ("day two", 7)]
    w = World(before=-5 * MINUTE, today=0, entered=RESET.timestamp() + 2 * MINUTE)
    assert w.play().log == [("day two", 0), "left", "by the list", ("day two", 0)]


def test_a_refusal_loses_the_goods_only_on_day_one():
    def refused_on(day):
        w = World()
        answer = w.answer
        w.answer = lambda g: (ActivityResult(BLOCKED, {}, detail="no") if isinstance(g, Barter)
                              and bool(g.rounds_later) == (day == 1) else answer(g))
        return w.play().runner.status
    assert refused_on(1) == td.FAILED
    assert refused_on(2) == td.DONE


# ── the village activity ─────────────────────────────────────────────────────

def activity(open_rounds, *, rounds_funded=9, committed=0, grade="Neutral"):
    spent = []
    a = VillageActivity(
        context_fn=lambda s: BARTER_PANEL_READY, open_rounds_fn=lambda: open_rounds,
        read_panel_fn=lambda: NS(amity_grade=grade, amity_points=(100_000, 100_000), good="Ruby",
                                 selected_good="Ruby", total_amity_change=0, output_quantity=400,
                                 rounds_remaining=rounds_funded, materials=[]),
        commit_fn=lambda before_state=None: spent.append(1) or {"ok": True},
        recipe_fn=lambda g: {}, overflow_fn=lambda: 0, saw_fn=dict)
    a._frame, a._committed = (lambda: None), committed
    a.spent = spent
    return a


VILLAGE = NS(state="village", frame=None, port=None)


def test_day_ones_last_round_keeps_the_new_days_materials():
    for later, last in ((0, True), (7, False)):
        a = activity(1, grade="Friendly")
        a.work(Barter("Ruby", "V", rounds_later=later), VILLAGE)
        assert a._is_last_round(None) is last, later


def test_an_unread_strip_is_not_the_last_round_on_day_one():
    for later, last in ((0, True), (7, False)):
        a = activity(None)
        a.work(Barter("Ruby", "V", rounds_later=later), VILLAGE)
        a._committed, a._rounds_after = 6, None
        assert a._is_last_round(None) is last, later


def test_a_round_cut_for_time_is_the_last():
    import time
    for rounds, played, last in ((0.9, 0, None), (1.5, 1, True), (2.5, 1, False)):
        a = activity(5)
        got = a.work(Barter("Ruby", "V", leave_by=time.time() + rounds * PLAIN_ROUND_S), VILLAGE)
        assert len(a.spent) == played
        if played:
            assert a._is_last_round(None) is last
        else:
            assert got.status == FINISHED and "time" in got.observed["stopped_because"]
    assert NEGOTIATED_ROUND_S > PLAIN_ROUND_S


def test_the_two_days_are_two_barters():
    a = activity(3)
    a.work(Barter("Ruby", "V", rounds_later=7), VILLAGE)
    a._day_spent_for, a._taps = a._goal_key, 7
    assert a._day_spent
    a.work(Barter("Ruby", "V"), VILLAGE)
    assert not a._day_spent and a._taps == 1


def test_the_village_waits_and_the_dispatcher_does_the_sleeping():
    import time
    a = activity(3)
    got = a.work(WaitInVillage(until=time.time() + 3600), VILLAGE)
    assert got.status == WORKING and got.observed["checkback_s"] == 600
    assert a.work(WaitInVillage(until=time.time() - 1), VILLAGE).status == FINISHED


# ── the mission around it ────────────────────────────────────────────────────

@pytest.fixture
def progress(monkeypatch):
    from memory import observed_facts
    monkeypatch.setattr(observed_facts, "_save", lambda *a, **k: None)
    mission_progress.finish()
    yield mission_progress
    mission_progress.finish()


def two_days():
    return {"reset": RESET.timestamp(), "leave_by": None, "rounds_a_day": 7}


def test_the_missions_barter_leg(progress):
    from brain.mission import SubTask
    progress.start("Qashqai Village", "Balas Ruby", 13)
    progress.advance("bartering")
    progress.note(two_days=two_days(), entered_at=5.0)
    assert progress.current()["phase"] == "bartering"
    voyage = SubTask("sail_to_village", "sail_to_village", "V", params={"village": "Qashqai Village"})
    leg = SubTask("barter", "barter", "V", params={"good": "Balas Ruby"})
    for given, steps, kind in ((None, 2, "_OneGoalLeg"), (two_days(), 1, "TwoDayBarter")):
        m = MissionRunner(subtasks=[], coords={}, good="Balas Ruby", village="Qashqai Village",
                          two_days=given)
        assert len(m._runner_for(voyage)) == steps
        assert type(m._runner_for(leg)[0]).__name__ == kind
    assert m._runner_for(leg)[0].entered == 5.0


def run(command, *, now, prog=None, events=(), here="Doha", state="port_overworld", **kw):
    """`run_barter_command`, with the village check, the schedule and the mission stood in for."""
    from tests.test_barter_command import _check, _runner
    from brain.barter_runner import HAVE_SCHEDULE, NEED_SCHEDULE
    check = _runner(_check())
    asked = []

    def task(runner, **_):
        asked.append(runner)
        if getattr(runner, "status", None) == NEED_SCHEDULE:
            runner.status, runner.events = HAVE_SCHEDULE, list(events)
            return runner
        if isinstance(runner, MissionRunner):
            runner.status = MISSION_DONE
            return runner
        return check

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    with mock.patch("brain.run_goal.run_task", side_effect=task), \
         mock.patch("datetime.datetime", Clock), \
         mock.patch("brain.barter_command.establish_position",
                    return_value={"ok": True, "port": here, "state": state}), \
         mock.patch("brain.barter_command._last_known_hold", return_value={}), \
         mock.patch("brain.barter_command._recipe_is_partial", return_value=False), \
         mock.patch("brain.barter_command._run_mission_for", return_value={"ok": True}) as mission, \
         mock.patch("brain.boom_catch._way", return_value=(20.0, 3)):       # 39 min 40 s
        res = barter_command.run_barter_command(command, cargo_capacity=12_000, cargo_used=0, **kw)
    return NS(res=res, asked=asked, mission=mission)


CAMAS = "barter Camas at Apache Village over two days, and sail to Edinburgh and sell at the bazaar"
A_BAZAAR = [bazaar(RESET, RESET + timedelta(hours=1.5))]


def test_in_time_the_mission_is_planned_for_both_days(progress):
    r = run(CAMAS, now=RESET - timedelta(hours=2), events=A_BAZAAR)
    assert r.res["ok"] and r.res["two_days"]["go"], r.res
    kept = progress.current()["two_days"]
    assert kept["reset"] == RESET.timestamp()
    assert kept["leave_by"] == pytest.approx((RESET + timedelta(minutes=90 - 39 - 11)).timestamp(), abs=60)
    ordinary = run(CAMAS.replace(" over two days", ""), now=RESET - timedelta(hours=2))
    assert "two_days" not in ordinary.res
    assert r.mission.call_args.args[2].rounds > ordinary.mission.call_args.args[2].rounds


@pytest.mark.parametrize("left, events", [(timedelta(minutes=50), A_BAZAAR), (timedelta(hours=2), [])])
def test_too_late_or_no_bazaar_is_an_ordinary_run(progress, left, events):
    r = run(CAMAS, now=RESET - left, events=events)
    assert r.res["ok"] and not r.res["two_days"]["go"]
    assert progress.current()["two_days"] is None
    ordinary = run(CAMAS.replace(" over two days", ""), now=RESET - left)
    assert r.mission.call_args.args[2] == ordinary.mission.call_args.args[2]


def test_too_early_stops_before_anything_is_bought(progress):
    r = run(CAMAS, now=RESET - timedelta(hours=8))
    assert (r.res["ok"], r.res["step"]) == (False, "two-days") and "Start between" in r.res["reason"]
    r.mission.assert_not_called()
    assert progress.current() is None and len(r.asked) == 1          # the check, not the schedule


def test_a_dry_run_checks_the_times_and_does_not_read_the_schedule(progress):
    r = run(CAMAS, now=RESET - timedelta(hours=2), dry_run=True, from_port="Doha")
    assert r.res["ok"] and r.res["two_days"]["go"] and "not read" in r.res["two_days"]["why"]
    assert len(r.asked) == 1


def test_a_restart_past_the_gathering_walks_the_barter_and_the_sale(progress):
    progress.start("Qashqai Village", "Balas Ruby", 13,
                   recipe={"good": "Balas Ruby", "obtain": 501, "materials": {"Jewelry": 171}})
    progress.advance("bartering")
    progress.note(two_days=two_days(), entered_at=7.0)
    r = run(RUBY, now=RESET, here=None, state="village")
    mission = r.asked[-1]
    assert [t.id for t in mission.subtasks if not t.done] == ["barter", "sail_to_sell"]
    assert mission.two_days == two_days() and "Jewelry" in mission.keep
    assert r.res["resumed_from"] == "bartering"


def test_the_schedule_is_asked_for_and_kept():
    from brain.barter_runner import HAVE_SCHEDULE, NEED_SCHEDULE, BarterTaskRunner
    r = BarterTaskRunner(village="", good="", status=NEED_SCHEDULE)
    assert isinstance(r.next_goal(None, None), ReadEventSchedule)
    assert isinstance(r.next_goal(ActivityResult(WORKING, {}), None), ReadEventSchedule)
    assert r.next_goal(ActivityResult(FINISHED, {"events": A_BAZAAR}), None) is None
    assert (r.status, r.events) == (HAVE_SCHEDULE, A_BAZAAR)


def test_the_wait_goes_through_the_dispatcher():
    """Served where the fleet stands, whether the barter page is still open or not, and slept on by
    the dispatcher."""
    import time
    from brain.dispatcher import Dispatcher
    from brain.intents import to_intent
    goal = WaitInVillage(until=time.time() + 3600)
    for where in VillageActivity.SERVES:
        state, a = NS(state=where, location=where, frame=None, port=None), activity(0)
        assert to_intent(goal, state) is None
        d = Dispatcher(perceive=lambda: state, activities={w: a for w in a.SERVES},
                       next_goal=lambda r, s: goal, to_intent=to_intent,
                       dispatch=lambda i: pytest.fail(f"dispatched {i}"), dialog=lambda s: None)
        steps = [d.step() for _ in range(2)]
        assert 500 < d._wake_at - time.monotonic() <= 600, (where, steps)
        assert not a.spent
