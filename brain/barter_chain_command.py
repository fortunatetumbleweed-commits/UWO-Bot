"""One command for a barter in stages: read the villages, plan backwards, keep the way home, go.

    barter Pipe at Dene Village over two days, and sail to Suez and sell at the bazaar

The command is the ordinary one. `is_chain` says when it needs this: the good takes a material that no
port sells and some village makes. Everything that can stop the mission is asked before anything is
bought: a locked good, a village never entered, the hold, the time of arrival, the route home and the
bazaar. Then each stage is an ordinary mission (`MissionRunner`), one after the other, and
`WayHome` sails the saved route from the last village.

The plan is kept in `mission_progress` with the stage under way, so a restart goes on from there.
"""
from __future__ import annotations

import json
import time
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Optional

from loguru import logger

from brain import mission_progress
from brain import two_day_barter as td
from brain.barter_chain import CannotPlan, ChainPlan, Offer, Stage, Stop, made_at, plan_chain
from brain.boom_watch import GAME_DAYS, sailing_time

_PLANNED = Path(__file__).resolve().parents[1] / "memory/knowledge/world_map/planned_routes.json"
_A_DAY_SPARE = 1.0            # supplies beyond the longest leg, for a slow voyage
_ON_THE_WAY = 1.5             # days: how far out of the way a port to sell at may be (Korf: 1.3)
_PRICES_LAST = 7 * 86_400     # seconds: a price seen since is not looked up again
_LEG_DAYS = 12                # what the fleet carries when the command does not say
_THIN = 4.0                   # a stop at a port whose shelf is scarce takes this many times as long


# ── what the KB knows ────────────────────────────────────────────────────────

def _bartered(recipe) -> list:
    """The materials of a recipe that no port sells and a village makes."""
    from memory.barter_kb import all_recipes
    made = {r.good for r in all_recipes()}
    return [i.material for i in (recipe.inputs if recipe else ())
            if not i.source_ports and i.material in made]


def is_chain(cmd) -> bool:
    from memory.barter_kb import load_recipe
    return bool(_bartered(load_recipe(cmd.good)))


def _which(cmd) -> str:
    """The command as it is kept: the same mission goes on when only the limit for gifts was changed."""
    return replace(cmd, gift_gems=0).describe()


def grade_for(good: str) -> Optional[str]:
    """The amity grade a village has to be at to barter `good`, None when none is known."""
    from memory.barter_kb import load_recipe
    recipe = load_recipe(good)
    return recipe.preconditions.amity_min if recipe else None


def takes_over(cmd, here: Optional[dict]) -> bool:
    """Is the command this module's? Not when the fleet stands in a village with the materials aboard and
    no chain under way: that is an ordinary barter."""
    if not is_chain(cmd):
        return False
    if here is None:
        return True
    prog = mission_progress.current() or {}
    if prog.get("chain"):
        return prog["chain"].get("command") == _which(cmd)
    return here.get("state") != "village" and not here.get("sub_menu") in ("barter", "gifting") \
        and (prog.get("village") or "").lower() != cmd.village.lower()


def planned_route(cmd) -> Optional[dict]:
    """The route the user planned for the way home from the last village: one that ends where the goods
    are sold, or at the near end of a canal to there."""
    from brain.canals import CANALS
    if cmd.tail_kind not in ("sail", "sail_only"):
        return None
    far = {cmd.tail_value, *(a for pair in CANALS for a in pair
                             if cmd.tail_value in pair and a != cmd.tail_value)}
    return next((r for r in json.loads(_PLANNED.read_text())["routes"]
                 if r["from"] == cmd.village and r["to"] in far), None)


def _where(place: str):
    from brain.route_stops import position
    return position(place)


def _stages_of(cmd) -> list:
    """[(good, village)] of every barter the command takes, the last one first."""
    from brain.canals import voyage_days
    from memory.barter_kb import all_recipes, load_recipe, load_village
    recipes, home = all_recipes(), _where(cmd.village)
    out, todo = [(cmd.good, cmd.village)], [cmd.good]
    while todo:
        for m in _bartered(load_recipe(todo.pop())):
            if any(m == g for g, _v in out):
                continue
            made = next(r for r in recipes if r.good == m)
            villages = {v: load_village(v) for v in made.villages}

            def far(v):
                d = voyage_days(home, _where(v)) if home and _where(v) else None
                return 1e9 if d is None else d
            out.append((m, made_at(m, recipes, villages, far, not_at=(cmd.village,))))
            todo.append(m)
    return out


# ── reading the villages ─────────────────────────────────────────────────────

def _read(village: str, good: str):
    """(offer, rounds of a whole day, amity grade, locked?) from the village's own list, read over the
    world map. The rounds are those of the grade the good takes, when gifts have to bring it there."""
    from brain.barter_command import _complete_materials_from_kb
    from brain.barter_quantity import rounds_today
    from brain.barter_runner import FAILED, BarterTaskRunner
    from brain.run_goal import run_task
    from memory.barter_kb import load_recipe
    from utils.fuzzy import same_good_name

    check = run_task(BarterTaskRunner(village=village, good=good))
    if check.status == FAILED or not check.trades:
        raise CannotPlan(check.reason or f"could not read {village}")
    trade = check.trade_for(good) or next((t for t in check.trades if same_good_name(t.good, good)), None)
    if trade is None:
        raise CannotPlan(f"{village} does not barter {good}: it offers {[t.good for t in check.trades]}")
    if check.rounds_remaining is None:
        raise CannotPlan(f"the day's rounds at {village} could not be read")
    # The KB's spelling: "Reeves'$ muntjac" as read has to be the good the other village makes.
    known = [i.material for i in load_recipe(good).inputs]
    named = SimpleNamespace(good=good, obtain=trade.obtain, materials={
        next((k for k in known if same_good_name(k, m)), m): int(q) for m, q in trade.materials.items()})
    _complete_materials_from_kb(named, good, village)
    grade = check.amity_grade
    reaching = grade_for(good) if below_its_grade(good, grade) else None
    today = rounds_today(check.barters_used, check.barters_total, grade, reaching)
    return (Offer(good, village, int(named.obtain), named.materials,
                  check.rounds_remaining if today is None else today),
            rounds_today(0, check.barters_total, grade, reaching) or check.rounds_remaining,
            grade, bool(getattr(trade, "locked", False)))


def below_its_grade(good: str, grade: Optional[str]) -> bool:
    """Is the good's lock the amity, as far as can be read? A grade that was not read says nothing."""
    from memory.barter_kb import AMITY_GRADES, amity_at_least
    return grade in AMITY_GRADES and not amity_at_least(grade, grade_for(good))


# ── the plan ─────────────────────────────────────────────────────────────────

@dataclass
class _Ready:
    """Everything decided before the fleet moves."""
    plan: ChainPlan
    kept_days: float
    trip: Optional[timedelta] = None            # to the last village
    home: Optional[timedelta] = None            # from there to the sale
    route: Optional[str] = None
    rounds_a_day: int = 0
    times: Any = None
    gifts: list = field(default_factory=list)   # (good, village, grade it takes, grade there, rounds a day)
    problems: list = field(default_factory=list)


def _sources(goods) -> dict:
    from memory.barter_kb import load_recipe
    return {i.material: i.source_ports for g in goods for i in load_recipe(g).inputs if i.source_ports}


def _slow(port: str, material: str) -> float:
    from memory.market_kb import season_of
    return _THIN if season_of(port, material) == "low" else 1.0


def _legs_home(entry: dict, measured) -> list:
    """[(chart days, clock days)] of each leg of the route home. The chart is what supplies are counted
    on; the clock has the map's stretch taken out, or the game's own days once the planner showed them."""
    from brain.sea_distance import days_by_latitude, sailing_days
    places = [entry["from"], *entry["stops"]]
    legs = []
    for n, (a, b) in enumerate(zip(places, places[1:])):
        chart, clock = sailing_days(_where(a), _where(b)), days_by_latitude(_where(a), _where(b))
        if chart is None or clock is None:
            raise CannotPlan(f"the chart finds no way from {a} to {b}")
        if measured and n:
            chart, clock = measured[n - 1], measured[n - 1] / GAME_DAYS
        legs.append((chart, clock))
    return legs


def _plan(cmd, offers: dict, rounds_a_day: int, capacity: int, start: Optional[str], measured=None) -> _Ready:
    from brain.barter_quantity import MAX_DAILY_BARTER_ROUNDS
    from brain.canals import voyage_days
    from brain.route_stops import days_kept_at
    from brain.sea_distance import village_position

    entry = planned_route(cmd)
    legs = _legs_home(entry, measured) if entry else []
    kept = cmd.supply_days or (max(c for c, _ in legs) + _A_DAY_SPARE if legs
                               else days_kept_at(cmd.village, cmd.tail_value))
    today = offers[cmd.good].rounds
    plan = plan_chain(offers, cmd.good, today + (rounds_a_day if cmd.two_days else 0), capacity=capacity,
                      kept_days=kept, sources=_sources(offers), start=_where(start) if start else None,
                      where=_where, days=voyage_days, slow=_slow,
                      low_yield=td.LOW_YIELD if cmd.two_days else 1.0)
    if not cmd.two_days and cmd.tail_value:             # over two days the clock decides, not the load
        plan = _fuller(cmd, plan, kept)
    ready = _Ready(plan, kept, rounds_a_day=rounds_a_day or MAX_DAILY_BARTER_ROUNDS)
    days = [s.days for s in plan.stops]
    if start and None not in days:
        # Each early village is one more stop: the harbour beside it, for supplies.
        ready.trip = (sailing_time(sum(days), len(days) + len(plan.stages) - 1)
                      + sum(s.rounds for s in plan.stages[:-1]) * td.A_ROUND)
    if legs:
        ready.home = sailing_time(sum(clock for _, clock in legs), 1 + (entry["to"] != cmd.tail_value))
    elif cmd.tail_value:
        d = voyage_days(village_position(cmd.village), _where(cmd.tail_value) or (0, 0))
        ready.home = None if d is None else sailing_time(d, 2)
    if cmd.two_days:
        ready.times = td.check_arrival(datetime.now(timezone.utc), ready.trip)
        if ready.times.verdict != td.GO:
            when = "" if ready.times.verdict == td.STOP else _when_to_start(ready.trip)   # it says so itself
            ready.problems.append(f"not now: {ready.times.why}" + (f". {when}" if when else ""))
    return ready


def _fuller(cmd, plan: ChainPlan, kept: float) -> ChainPlan:
    """More rounds at the villages on the way, what is over sold at a port on it (`brain.voyage_planner`)."""
    from brain import prices, voyage_planner
    from brain.canals import voyage_days
    from brain.route_stops import one_stop, ports_on_the_way
    from brain.supply_planner import PER_DAY_EACH
    last, before = plan.stops[-1], plan.stops[-2]
    hops = []
    if before.stage is not None:                        # no port between the last two villages
        on_it = [p for _d, p in ports_on_the_way(_where(before.place), _where(last.place), _ON_THE_WAY)]
        known = [p for p in on_it if any(prices.seen_at(s.good, p) for s in plan.stages[:-1])]
        hops = list(dict.fromkeys(on_it[:1] + known[:2]))
    asked: dict = {}

    def lasts(a: str, b: str, days: float) -> bool:
        """Do these days of supply reach the next stop, or a port on the way that loads as many again?"""
        from brain.sea_distance import days_to_carry
        key = a, b, int(days)
        if key not in asked:
            carry = days_to_carry(_where(a), _where(b))
            asked[key] = carry is None or carry <= days or one_stop(
                _where(a), _where(b), days, 0.0, _ON_THE_WAY, first=days) is not None
        return asked[key]

    def can_sail(p: ChainPlan) -> bool:
        return all(lasts(a.place, b.place, (p.capacity - a.goods) / (2 * PER_DAY_EACH))
                   for a, b in zip(p.stops, p.stops[1:]))

    days = [s.days or 0.0 for s in plan.stops]
    minutes = (sailing_time(sum(days), len(days) + len(plan.stages) - 1)
               + sum(s.rounds for s in plan.stages) * td.A_ROUND).total_seconds() / 60
    found = voyage_planner.ways(plan, kept, prices.expected, cmd.tail_value, known=prices.seen_at, hops=hops,
                                a_round=td.A_ROUND.total_seconds() / 60,
                                a_stop=sailing_time(0.0).total_seconds() / 60)
    way = voyage_planner.choose(found, minutes, can_sail)
    if way is None or not (way.more or way.sold):
        return plan
    here = None
    for stop, old in zip(way.plan.stops, [*plan.stops, None]):
        stop.days = old.days if old is not None and old.place == stop.place else voyage_days(here, _where(stop.place))
        here = _where(stop.place)
    return way.plan


def _prices_to_look_up(plan: ChainPlan, i: int) -> tuple:
    """((port, goods), ...) for the voyage to the last village: the ports nearest it on the way, and the goods
    made so far whose price there is not known or old. What the next plan is made from."""
    from brain import prices
    from brain.route_stops import ports_on_the_way
    if i == 0 or i != len(plan.stages) - 1:
        return ()
    goods = tuple(s.good for s in plan.stages[:i])
    since = time.time() - _PRICES_LAST
    way = ports_on_the_way(_where(plan.stages[i - 1].village), _where(plan.stages[i].village), _ON_THE_WAY)
    return tuple((p, goods) for _d, p in way[:2] if not all(prices.seen_at(g, p, since) for g in goods))


def _when_to_start(trip: Optional[timedelta]) -> str:
    if trip is None:
        return ""
    reset = td.next_reset(datetime.now(timezone.utc))
    while reset - td.ARRIVE_BEFORE - trip < datetime.now(timezone.utc):
        reset += timedelta(days=1)
    return (f"Start between {td._at(reset - td.MAX_WAIT - trip)} and "
            f"{td._at(reset - td.ARRIVE_BEFORE - trip)}")


def _minutes(t: Optional[timedelta]) -> str:
    return "not measured" if t is None else f"{int(t.total_seconds() // 3600)} h {int(t.total_seconds() % 3600 // 60):02d} min"


def describe(cmd, ready: _Ready) -> str:
    """The whole voyage, a line for each stop."""
    plan, out = ready.plan, []
    spent = timedelta(0)
    for n, s in enumerate(plan.stops, 1):
        spent += sailing_time(s.days or 0.0)
        if s.stage is None:
            what = "; ".join(f"{does} " + ", ".join(f"{q:,} {m}" for m, q in of.items())
                             for does, of in (("buy", s.buys), ("sell", s.sells)) if of)
        else:
            st = plan.stages[s.stage]
            what = (f"barter {st.rounds} round(s): " + ", ".join(f"{q:,} {m}" for m, q in st.takes.items())
                    + f" -> {st.gives:,} {st.good}")
            if s.stage < len(plan.stages) - 1:
                spent += st.rounds * td.A_ROUND + sailing_time(0.0)
        days = "" if s.days is None else f"{s.days:.0f} days, "
        out.append(f"  {n:2}. {s.place}: {what}  [{days}{s.goods:,}/{plan.capacity:,} goods aboard"
                   + (f", there after {_minutes(spent)}]" if ready.trip is not None else "]"))
    out.append(f"      carries about {plan.output:,} {cmd.good}, with room for {ready.kept_days:.0f} days "
               "of supply")
    if cmd.two_days:
        out.append(f"      two days: {ready.times.why}")
    for good, village, takes, has, rounds in ready.gifts:
        out.append(f"  gifts at {village}: {good} takes {takes} amity and the village is at {has}. "
                   f"The plan counts on the {rounds} rounds a day of {takes}")
    if ready.gifts:
        out.append("      paid with Friendship Tokens"
                   + (f", or with up to {cmd.gift_gems:,} blue gems in all" if cmd.gift_gems else
                      " only: the command allows no blue gems (\", spending up to <N> blue gems on gifts\")")
                   + ". Whether there are tokens, and what a gift costs, shows only in the village: "
                     "without a gift it may pay for, the mission stops there")
    entry = planned_route(cmd)
    if entry:
        out.append(f"  then the route {ready.route or 'to be planned and saved first'}: "
                   + " -> ".join(entry["stops"])
                   + (f", the canal to {cmd.tail_value}" if entry["to"] != cmd.tail_value else ""))
    if cmd.tail_value:
        out.append(f"      {_minutes(ready.home)} from {cmd.village} to {cmd.tail_value}; "
                   + ("sold at the bazaar" if cmd.bazaar else "nothing is sold"
                      if cmd.tail_kind == "sail_only" else "sold there"))
    if cmd.two_days and cmd.bazaar and ready.home is not None:
        if ready.times.bazaar_ends:
            ends, how = ready.times.bazaar_ends, ""
        else:
            ends = td.next_reset(datetime.now(timezone.utc)) + timedelta(hours=1)
            how = " if the bazaar is the hour after the reset (the schedule is read before setting out)"
        out.append(f"      leaves {cmd.village} by {td._at(td.leave_by(ends, ready.home))}{how}")
    return "\n".join([*out, *(f"  PROBLEM: {p}" for p in ready.problems)])


# ── the way home ─────────────────────────────────────────────────────────────

@dataclass
class WayHome:
    """From the last village: the saved route, a canal when there is one, the sale. PASSIVE.

    Its four moments are logged and kept, because nobody has timed this voyage yet (user, 2026-12-31)."""

    village: str
    good: str
    port: str
    route: str
    route_ends: str
    sale: Optional[Any] = None               # None: the goods stay aboard
    leg_days: float = _LEG_DAYS
    clock: Callable[[], float] = time.time
    marks: dict = field(default_factory=dict)

    status: str = "running"
    reason: str = ""
    _voyage: Any = None
    _on: Any = None
    _selling: bool = False

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        from brain import route_runner as rr
        from brain.sail_runner import ARRIVED, SailRunner
        where = getattr(state, "state", None)
        if self._voyage is None and self._on is None:
            if f"left {self.village}" in self.marks:
                # A restart. The route is not set again: that would sail it from its first stop.
                self._onward()
            else:
                self._voyage = SailRunner(self.route, kind="route", ends_at=self.route_ends)
            result = None
        if self._voyage is not None:
            goal = self._voyage.next_goal(result, state)
            if where == "sea" and self._voyage._course_set:
                self._mark(f"left {self.village}")
            if goal is not None:
                return goal
            if self._voyage.status != ARRIVED:
                return self._over("failed", f"the route {self.route!r}: {self._voyage.reason}")
            self._mark(f"reached {self.route_ends}")
            self._voyage, result = None, None
            self._onward()
        if not self._selling:
            goal = self._on.next_goal(result, state)
            if getattr(self._on, "_crossed", False):
                self._mark("through the canal")
            if goal is not None:
                return goal
            if self._on.status != rr.DONE:
                return self._over("failed", self._on.reason)
            self._mark("ready to sell")
            self._selling, result = True, None
        if self.sale is None:
            return self._over("done", f"at {self.port}, the {self.good} aboard")
        goal = self.sale.next_goal(result, state)
        if goal is None:
            self._over(self.sale.status, self.sale.reason or f"sold at {self.port}")
        return goal

    def _onward(self) -> None:
        from brain.route_runner import RouteRunner
        self._on = RouteRunner(to=self.port, leg_days=self.leg_days, keep=True)

    def _mark(self, what: str) -> None:
        if what in self.marks:
            return
        self.marks[what] = self.clock()
        since = self.marks.get(f"left {self.village}")
        logger.info(f"[way home] {what} at {datetime.fromtimestamp(self.marks[what]):%H:%M:%S}"
                    + (f", {(self.marks[what] - since) / 60:.1f} min after leaving" if since else ""))
        mission_progress.note(marks=dict(self.marks))

    def _over(self, status: str, why: str) -> None:
        self.status, self.reason = status, why
        (logger.info if status == "done" else logger.warning)(f"[way home] {why}")
        return None


# ── running it ───────────────────────────────────────────────────────────────

def run_chain(cmd, *, here: Optional[dict] = None, dry_run: bool = False,
              capacity: Optional[int] = None, from_port: Optional[str] = None) -> dict:
    """The whole command. `here` is where the fleet was seen, None in a dry run."""
    from brain.sea_distance import ice_open
    entry = planned_route(cmd)
    with ice_open() if entry and entry.get("ice") else nullcontext():
        try:
            return {"command": cmd, **_run(cmd, entry, here, dry_run, capacity, from_port)}
        except CannotPlan as why:
            return {"ok": False, "step": "plan", "command": cmd, "reason": str(why)}


def _run(cmd, entry, here, dry_run, capacity, from_port) -> dict:
    prog = None if dry_run else mission_progress.current()
    kept = (prog or {}).get("chain") or {}
    if kept.get("command") == _which(cmd):
        done = mission_progress.at_least("sailing_route")
        logger.info(f"[chain] going on with stage {kept['stage'] + 1} of {len(kept['plan']['stages'])}"
                    f"{', which is played' if done else ''}")
        return _go(cmd, entry, _from_record(kept["plan"]), kept, kept["stage"] + done, resumed=not done)

    if not dry_run and (here or {}).get("state") != "port_overworld" and not (here or {}).get("port"):
        raise CannotPlan("a barter in stages starts in a port: the villages are read over the world map, "
                         "and the route home is planned from a harbour")
    from brain.barter_command import _where_from
    start = _where_from(from_port, here)
    offers, grades, a_day, problems, gifts = {}, {}, 0, [], []
    for good, village in _stages_of(cmd):
        offers[good], whole_day, grades[good], locked = _read(village, good)
        a_day = a_day or whole_day                              # the last good is read first
        if below_its_grade(good, grades[good]):
            gifts.append((good, village, grade_for(good), grades[good], whole_day))
        elif locked:
            why = (f"{good} is locked at {village} (a red lock with a \"+\" lies over it). Unlock it in "
                   "the game first; nothing was bought")
            if grade_for(good) and grades[good] is None:
                why = f"{why}. It takes {grade_for(good)} amity, and the grade there was not read"
            if not dry_run:
                raise CannotPlan(why)
            problems.append(why)
    capacity = capacity or _capacity(cmd)
    reserved = _reserved(entry)
    ready = _plan(cmd, offers, a_day, capacity, start, reserved[1] if reserved else None)
    ready.route = reserved[0] if reserved else None
    ready.problems[:0], ready.gifts = problems, gifts
    if dry_run:
        return {"ok": not ready.problems, "step": "plan", "dry_run": True, "chain": ready,
                "chain_text": describe(cmd, ready), "reason": "; ".join(ready.problems)}

    def stop(step: str, why: str) -> dict:
        mission_progress.finish()
        return {"ok": False, "step": step, "reason": f"{why}. Nothing was bought", "chain": ready,
                "chain_text": describe(cmd, ready)}

    if ready.problems:                                          # before a route is planned for nothing
        return stop("two-days", "; ".join(ready.problems))
    if entry and not reserved:
        reserved = _save_the_route(cmd, entry)
        if isinstance(reserved, str):
            return stop("route", f"the route home from {cmd.village} cannot be sailed: {reserved}")
        ready = _plan(cmd, offers, a_day, capacity, start, reserved[1])
        ready.route, ready.gifts = reserved[0], gifts
        if ready.problems:
            return stop("two-days", "; ".join(ready.problems))
    if cmd.two_days and cmd.bazaar:
        ready.times = _check_the_bazaar(cmd, ready)
        if ready.times.verdict != td.GO:
            return stop("bazaar", ready.times.why)
    logger.info(f"[chain] the plan:\n{describe(cmd, ready)}")

    if entry:                       # one saved on an earlier voyage may have been given up since
        from brain.activities.route_planner import reserve_route
        reserve_route(entry["from"], entry["to"], *reserved)
    two_days = None
    if cmd.two_days:
        ends = ready.times.bazaar_ends
        two_days = {"reset": ready.times.reset.timestamp(), "rounds_a_day": ready.rounds_a_day,
                    "leave_by": td.leave_by(ends, ready.home).timestamp() if ends else None,
                    "bazaar_ends": ends.timestamp() if ends else None}
    record = {"command": _which(cmd), "plan": asdict(ready.plan), "route": ready.route, "stage": 0,
              "two_days": two_days, "grades": grades, "kept_days": ready.kept_days}
    return {**_go(cmd, entry, ready.plan, record, 0), "chain": ready, "chain_text": describe(cmd, ready)}


def _capacity(cmd) -> int:
    from memory.observed_facts import recall
    seen = recall("fleet_capacity", max_age_s=None)
    if seen is not None:
        return seen[0]
    from brain.barter_runner import NEED_HOLD, BarterTaskRunner
    from brain.run_goal import run_task
    hold = run_task(BarterTaskRunner(village=cmd.village, good=cmd.good, status=NEED_HOLD))
    if hold.capacity is None:
        raise CannotPlan(f"the hold's capacity could not be read ({hold.reason}); pass --capacity=")
    return hold.capacity


def _reserved(entry: Optional[dict]):
    """(name, days) of the route already saved for the way home, by the same stops."""
    from brain.activities.route_planner import known_stops, route_from
    if entry is None or known_stops(entry["from"], entry["to"]) != entry["stops"]:
        return None
    return route_from(entry["from"], entry["to"])


def _save_the_route(cmd, entry: dict):
    """(name, days), or why it cannot be had."""
    from brain.route_runner import RouteRunner
    from brain.run_goal import run_task
    runner = run_task(RouteRunner(to=entry["to"], leg_days=cmd.supply_days or _LEG_DAYS, plan_only=True,
                                  leaves_from=entry["from"], via=tuple(entry["stops"])),
                      max_ticks=200)
    return _reserved(entry) or runner.reason or "it was not saved"


def _check_the_bazaar(cmd, ready: _Ready):
    from brain.barter_runner import NEED_SCHEDULE, BarterTaskRunner
    from brain.run_goal import run_task
    read = run_task(BarterTaskRunner(village=cmd.village, good=cmd.good, status=NEED_SCHEDULE))
    if read.reason:
        raise CannotPlan(f"the event schedule could not be read: {read.reason}")
    return td.check_bazaar(ready.times, read.events, cmd.tail_value, ready.home, ready.rounds_a_day)


def _from_record(p: dict) -> ChainPlan:
    stages = [Stage(Offer(**s["offer"]), s["rounds"]) for s in p["stages"]]
    return ChainPlan(**{**p, "stages": stages, "stops": [Stop(**s) for s in p["stops"]]})


def _go(cmd, entry, plan: ChainPlan, record: dict, first: int, resumed: bool = False) -> dict:
    """The stages from `first` on, then the way home."""
    from brain.mission_runner import DONE
    from brain.run_goal import run_task
    for i in range(first, len(plan.stages)):
        stage = plan.stages[i]
        logger.info(f"[chain] stage {i + 1} of {len(plan.stages)}: {stage.rounds} round(s) of {stage.good} "
                    f"at {stage.village}")
        seen = (mission_progress.current() or {}) if resumed and i == first else {}
        if not seen:
            now = mission_progress.current() or {}
            spent = now.get("gift_gems") if (now.get("chain") or {}).get("command") == record["command"] else 0
            mission_progress.start(stage.village, stage.good, stage.rounds, recipe={
                "good": stage.good, "obtain": stage.offer.obtain, "materials": dict(stage.offer.materials),
                "amity": record["grades"].get(stage.good)}, rounds_remaining=stage.offer.rounds)
            mission_progress.note(chain={**record, "stage": i}, gift_gems=spent or 0)
            mission_progress.advance("gathering")
        runner = run_task(stage_mission(cmd, entry, plan, i, record, seen), max_ticks=900)
        if runner.status != DONE:
            return {"ok": False, "step": "mission", "completed": runner.completed,
                    "reason": f"stage {i + 1}, {stage.good} at {stage.village}: {runner.where_it_stopped()}"}
    if not entry:                                 # the last stage's mission took the goods to the sale
        return {"ok": True, "step": "mission", "reason": "every stage is done"}
    home = run_task(way_home(cmd, entry, record["route"],
                             (mission_progress.current() or {}).get("marks")), max_ticks=600)
    result = {"ok": home.status == "done", "step": "way-home", "marks": home.marks,
              "reason": home.reason or "the way home stopped before it was over"}
    if home.status == "done" or home._selling:    # at the port: nothing is left to resume
        from brain.activities.route_planner import release_routes
        mission_progress.finish()
        release_routes()
    return result


def way_home(cmd, entry: dict, route: str, marks: Optional[dict] = None) -> WayHome:
    sale = None
    if cmd.bazaar:
        from brain.bazaar_runner import BazaarSale
        two_days = ((mission_progress.current() or {}).get("chain") or {}).get("two_days") or {}
        sale = BazaarSale(port=cmd.tail_value, good=cmd.good, listed_until=two_days.get("bazaar_ends"))
    elif cmd.tail_kind == "sail":
        from brain.activities.market import SellHold
        from brain.mission_runner import _OneGoalLeg
        sale = _OneGoalLeg(SellHold(everything=True))
    return WayHome(cmd.village, cmd.good, cmd.tail_value, route, entry["to"], sale,
                   cmd.supply_days or _LEG_DAYS, marks=dict(marks or {}))


def stage_mission(cmd, entry, plan: ChainPlan, i: int, record: dict, seen: Optional[dict] = None):
    """Stage `i` as an ordinary mission: its ports, its village, its rounds. `seen` is what
    `mission_progress` has of it after a restart."""
    from brain.barter_command import _tail_of
    from brain.barter_mission_live import catalogue_coords
    from brain.canals import voyage_days
    from brain.mission import MissionTail, Opportunity, build_barter_graph
    from brain.mission_runner import InAChain, MissionRunner
    from brain.route_stops import days_to_a_harbour
    from brain.supply_planner import MIN_SUPPLY_DAYS

    seen, stage, last = seen or {}, plan.stages[i], i == len(plan.stages) - 1
    tail = _tail_of(cmd) if last and not entry else MissionTail(kind="none")
    keep_qty = plan.keep_from(i)
    graph = build_barter_graph(
        Opportunity(kind="seasonal_barter", good=stage.good, sell_port=tail.sell_port or "",
                    village=stage.village, rounds=stage.rounds, recipe=None),
        SimpleNamespace(purchases={s.place: dict(s.buys) for s in plan.segment(i)}, keep=keep_qty), tail)
    # The hold is cleared once, at the start. A stage without a port has no market to trim in and no
    # menu to read the hold from: it goes from the one village to the next.
    drop = set() if i == 0 else {"trim_before_gather"}
    if not plan.segment(i):
        drop |= {"trim_before_gather", "sell_surplus", "supply_verify"}
    graph = [t for t in graph if t.id not in drop]
    for t in graph:
        t.deps = tuple(d for d in t.deps if d not in drop)
        t.done = t.id in (seen.get("gathered") or ())
        if t.kind == "gather" and not t.params["orders"]:
            t.params["only_sells"] = True

    def kept_at(village: str) -> float:
        return max(MIN_SUPPLY_DAYS, days_to_a_harbour(village) + _A_DAY_SPARE)

    before = plan.stages[i - 1].village if i else ""
    aboard = next((s.aboard for s in plan.stops if s.stage == i - 1), {}) if i else {}
    later = plan.stages[i + 1:]                       # a round or a material they need is not left over
    chain = InAChain(rounds=None if last else stage.rounds,
                     leftovers=not any(s.village == stage.village or set(s.takes) & set(stage.takes)
                                       for s in later),
                     keep=() if last else plan.goods_from(i + 1),
                     a_round={m: plan._a_round(m) for m in plan.buys
                              if any(m in s.takes for s in plan.stages[i:])},
                     prices_at=_prices_to_look_up(plan, i),
                     aboard=dict(aboard), came_from=before, kept_there=kept_at(before) if before else 5,
                     left_it=bool(seen.get("left_it")), ends=last and not entry,
                     grade=grade_for(stage.good), blue_gems=cmd.gift_gems)
    return MissionRunner(subtasks=graph, coords=catalogue_coords(), good=stage.good, village=stage.village,
                         keep=("Water", "Food", *plan.goods_from(i)),
                         min_supply_days=days_to_a_harbour(stage.village) + _A_DAY_SPARE,
                         days_fn=voyage_days, supply_days=cmd.supply_days,
                         village_days=record["kept_days"] if last else kept_at(stage.village),
                         two_days=record["two_days"] if last else None,
                         output=stage.gives, chain=chain)
