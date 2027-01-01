"""The task runner for a whole barter mission. PASSIVE — it is consulted, it does not drive.

Guiding Principle #7, at the level above the sail leg. The dispatcher settles to a world,
consults this for a work order, and dispatches it. This picks WHICH leg of the mission is next
and WHAT that leg wants; it never sails, buys or barters, and it never looks at a screen.

WHAT THIS REPLACES. `run_mission` walks the same graph, but it EXECUTES each leg: it calls
`executors[kind](task)`, and each executor runs a whole leg to completion with its own loops
inside — sail there, walk to the market, buy, come back. So the dispatcher never saw the
mission at all. It was handed "sail to Amsterdam" by an executor that had already decided to
gather there, and the reason WHY — Iron 822, at Amsterdam, because the plan says so — lived a
layer above anything the dispatcher could consult (user, 2026-08-29: "it should be still at
gathering part, and it should include what is on the next list at where").

Two levels of task-running became one. The leg runners below are the same passive shape as
`SailRunner`, so a leg that is a voyage IS a `SailRunner`, and the mission simply asks it what
it wants next.

WHAT IT STILL DOES NOT OWN. Which port stocks what, whether a tile is greyed, how a panel
reads — none of that is here. This answers only "which leg, and what does it want", from the
graph and from where the fleet is.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional

from loguru import logger

from brain.activities.sea import ArriveAshore, ClearOfTheVillage

from brain.activities.harbor import LoadSupplies
from brain.activities.market import FreeHold, Hold, SellHold, TrimHold
from brain.activities.village import Barter
from brain.dispatcher import BLOCKED, FINISHED, UNRECOGNISED, WORKING
from brain.activities.sea import ReadHold
from brain.sail_runner import _same_place, ARRIVED, SailRunner

RUNNING = "running"
DONE = "done"
FAILED = "failed"


# ── the small runners, one per kind of leg ───────────────────────────────────
#
# Each has the same interface as any other task runner: `next_goal(result, state)` returns a
# work order or None, and `status` says how it ended. A leg that is a voyage delegates to
# `SailRunner` rather than reimplementing it.


# Legs whose work happens INSIDE A BUILDING, which means the fleet has to be ashore for them
# to be possible at all. The graph gives them no location because they run wherever the fleet
# already is — "the port name is decoration" — and that is true right up until the fleet is
# not at a port.
_ASHORE_ONLY = ("sell_surplus", "sell")

# ...and "ashore" is not enough: a VILLAGE is ashore and has no market. Its left menu is
# Explore / Gifting / Loot / Recruit Crew / Barter — there is no building list to open, so
# ENTER_BUILDING has nothing to tap and the tap that reaches for one changes nothing.
#
# Live 2026-08-30: a run started at Svear with the mission's optional trim first. The market
# intent went out at the village on every tick — "already dispatched ... nothing changed" —
# and the run stopped on the no-progress guard before the barter it had sailed there for.
#
# THAT LIST USED TO LIVE HERE as ("sea", "sea_cinematic", "village"), beside the dispatcher's
# separate `CAN_START` declarations — two hand-written answers to "can this world do that",
# free to drift apart. `run_goal.port_is_underfoot` derives it now from the SERVES every
# activity already declares. See its docstring for why the mission's question and the
# dispatcher's cannot yet be the same one.


@dataclass
class _VoyageStep:
    """Getting somewhere. The voyage itself is `SailRunner`, which is also what the resume
    paths use — this only adapts it to the step interface.

    IT DOES NOT SAIL. The sea activity does; `SailRunner` asks for a course, a departure and
    then `ArriveAshore`, and it is the sea that watches the ETA (user, 2026-08-29: "sailing is
    just a sub state in the sea activity").
    """

    destination: str
    kind: str = "port"
    min_supply_days: Optional[float] = None

    status: str = RUNNING
    reason: str = ""
    _sail: Any = None

    def next_goal(self, result, state):
        if self._sail is None:
            self._sail = SailRunner(destination=self.destination, kind=self.kind,
                                    min_supply_days=self.min_supply_days)
        goal = self._sail.next_goal(result, state)
        if goal is None:
            self.status = DONE if self._sail.status == ARRIVED else FAILED
            self.reason = self._sail.reason
            if self.status == DONE:
                self._check_we_are_where_we_meant_to_be()
        return goal

    def never_sailed(self) -> bool:
        """Is the fleet still where this voyage was to begin: no course taken, no sea seen, no port put
        in at on the way?"""
        sail = self._sail
        return sail is None or not (sail._seen_sea or sail._departure_ok or sail._resupplied)

    def _check_we_are_where_we_meant_to_be(self) -> None:
        """The step's own postcondition: getting somewhere means being THERE.

        `SailRunner` hands this over in as many words — "ARRIVED. Which port it is belongs to
        the CALLER: this runner was told where to sail, not how to recognise success" — and
        records the arrival port for us to read. Nobody read it. The step said DONE on the
        runner's status alone, so "we are ashore" and "we are ashore at Barcelona" were the
        same answer, and a voyage that never happened checked itself off (live 2026-09-01).

        This is what makes a leg's done-ness a QUESTION ABOUT THE WORLD rather than a flag an
        action sets: the port name is on the screen, so a fresh look can prove it false.

        UNKNOWN IS NOT WRONG. A village interior reports no name and the port reader has come
        back None before; refusing on that would strand voyages that were fine. Only a name
        that is READ and DIFFERENT is a failure.
        """
        arrived_at = getattr(self._sail, "port", None)
        if not arrived_at or self.kind != "port":
            return
        if _same_place(arrived_at, self.destination):
            return
        # A NAME NO PORT HAS SAYS NOTHING ABOUT WHERE THE FLEET IS. Live 2027-01-01 at Jakarta a passer-by's
        # speech bubble was read as 'Jo people', and a Pipe run ended in the port it had sailed to.
        from brain.sea_distance import port_position
        if port_position(arrived_at) is None:
            logger.info(f"[mission_runner] {arrived_at!r} is no port: taken for {self.destination}")
            return
        # AN UNREAD NAME NEVER STOPS A VOYAGE — only a CONFIDENT reading of somewhere else.
        #
        # The rule (user, 2026-09-07): "Unable to read port name should not stop things except
        # on the world map. No other activities really depend on port name... If the bot does
        # not know if it has arrived at a port it needs to buy stuff, should still go to the
        # market to check." That is already how this behaves — an `arrived_at` of None returns
        # above — and the misreading that stranded the Faro leg no longer reaches here at all:
        # `read_port_name` rejects prose, and the title picker returns `Faro` rather than the
        # 'north?' it had taken from an NPC bubble.
        #
        # WHAT SURVIVES IS NARROWER AND STILL WORTH KEEPING. A name that IS read and IS a
        # different port is not a bad read: live 2026-09-01 it was Tripoli, the port the fleet
        # had never left, reported as the arrival for a Barcelona leg — a voyage that never
        # happened, checking itself off. Absence of evidence lets the mission go and look;
        # evidence of the wrong place does not.
        #
        # Where the name genuinely DECIDES something is the world map, and that is guarded
        # there — `world_map._on_location_info` refuses to commit a panel it cannot confirm.
        self.status = FAILED
        self.reason = (f"the voyage ended at {arrived_at!r}, not {self.destination!r} — "
                       "the leg is not done")
        logger.warning(f"[mission_runner] {self.reason}")


@dataclass
class _RouteStep:
    """Getting somewhere too far for one load of supplies: by a route the game resupplies on.

    `RouteRunner` sails the route kept for the destination, or plans one in the game and keeps
    it, so a task that repeats plans each long leg once (user, 2026-12-18)."""

    destination: str
    leg_days: float = 12

    status: str = RUNNING
    reason: str = ""
    _runner: Any = None

    def next_goal(self, result, state):
        from brain import route_runner as rr
        if self._runner is None:
            self._runner = rr.RouteRunner(to=self.destination, leg_days=self.leg_days, keep=True)
        goal = self._runner.next_goal(result, state)
        if goal is None:
            self.status = DONE if self._runner.status == rr.DONE else FAILED
            self.reason = self._runner.reason
        return goal


@dataclass
class _OneGoalLeg:
    """A leg that is a single work order — the market ones, and the barter.

    It ends when the goal does. BLOCKED is a refusal the mission must weigh, not a crash: a
    market with nothing to sell and a village with no rounds left both come back that way.
    """

    goal: Any
    status: str = RUNNING
    reason: str = ""
    _asked: bool = False
    # Help for the step after it, not work of its own: a refusal is reported and stepped over.
    support: bool = False

    def next_goal(self, result, state):
        if result is not None and self._asked:
            s = getattr(result, "status", None)
            if s == FINISHED:
                self.status = DONE
                return None
            if s == BLOCKED:
                self.status = FAILED
                self.reason = getattr(result, "detail", "") or "the leg was blocked"
                if self.support:
                    logger.warning(f"[mission_runner] {self.goal} refused ({self.reason}) — "
                                   "it only helps the step after it, so carrying on")
                    self.status = DONE
                return None
            # WORKING / UNRECOGNISED: still going, or the dispatcher is routing to it.
            # This runner had it right from the start, and `brain.dispatcher.still_working`
            # is that judgement made shared — after `barter_runner` reached the opposite one
            # and abandoned a barter mid-flight (2026-09-04). Falling through re-asks for the
            # same goal, which is what "still going" means.
        self._asked = True
        return self.goal


@dataclass
class _RoomForGoods:
    """The ratio with the most room for goods, and the supplies over it sold: before the way home, and
    before buying `need` units that would not fit beside what the picked ratio loads (user, 2026-12-30:
    at Cape Town 840 goods were switched for, with room for 3,780). Buying is done with Apply Load Ratio
    off, so goods may take room the ratio keeps for supplies and only the whole hold counts.

    `days`: what the supplies still have to last for the voyage after it. Hangzhou, 2027-01-01: Trade's 25
    days were enough for Qashqai, so Custom was picked for the room, and its 14 lasted 14 days of sailing."""

    need: Optional[int] = None         # None: as much room as there can be
    aboard: int = 0
    days: Optional[float] = None
    status: str = RUNNING
    reason: str = ""
    _ask: Any = None

    def next_goal(self, result, state):
        if self._ask is None:
            from memory.observed_facts import recall
            picked = (recall("supply_ratio") or ({"name": "custom"}, 0))[0]
            capacity = (recall("fleet_capacity") or (0, 0))[0]
            if not isinstance(picked, dict) or picked.get("name") == "custom" or (
                    self.need is not None and capacity >= picked["loads"] + self.need
                    + max(self.aboard, picked["goods"])):
                self.status = DONE
                return None
            self._ask = _OneGoalLeg(LoadSupplies(self.days, room=self.days is not None), support=True)
            result = None
        goal = self._ask.next_goal(result, state)
        self.status, self.reason = self._ask.status, self._ask.reason
        return goal


_ON_THE_WAY = 1.0      # days: a port no further out of the way costs less than another supply setting


@dataclass
class _DirectIfSupplied:
    """A long leg (user, 2026-12-30): sail it direct when one of the harbour's ratios covers it with the
    goods that are aboard, and `otherwise` when none does. The harbour answers, because it shows them. A
    route then has no leg longer than what they leave room for lasts.

    `otherwise` is also the way when the game refuses the direct course and the fleet has not left: some
    waters take a higher ice breaking or momentum than it has (user, 2026-12-31). Once, and never for a
    voyage that failed on its way.

    BY ONE PORT ON THE WAY before that (user, 2026-12-31: "it should try to minimize the route planning").
    Planning a route takes some 6 minutes, a stop 2.5, and another supply setting over a minute each way.
    So a port that is hardly a detour is taken on the supplies as they are, without asking; a longer one
    once the harbour has said no."""

    days: float
    direct: list
    otherwise: list
    stop: Optional[Callable] = None      # (how long the supplies last, the most days out of the way) -> port
    lasts: Optional[float] = None        # what a harbour loads as the supplies are set now

    status: str = RUNNING
    reason: str = ""
    _ask: Any = None
    _steps: Optional[list] = None        # given at the start: the supplies are aboard, no harbour is asked
    _refused: str = ""                   # why the direct course was not to be had
    _stopping: float = 0.0               # the days the supplies last, when it goes by a port on the way

    def _by_a_stop(self, lasts: Optional[float], detour: float) -> Optional[list]:
        port = self.stop(lasts, detour) if self.stop and lasts else None
        if port is None:
            return None
        logger.info(f"[mission_runner] {self.days:.0f} days on supplies for {lasts:.0f}: by {port}, "
                    "straight both times")
        self._stopping = lasts
        return [_VoyageStep(port), *self.direct]

    def _by_a_route(self, lasts: Optional[float]) -> list:
        """Its legs as long as the supplies last, less the margin for a slow voyage: the longer they are, the
        fewer the stops to plan. Not where room is made for goods first, which takes supplies out again."""
        from brain.sea_distance import SUPPLY_MARGIN
        longer = not any(isinstance(step, _RoomForGoods) for step in self.otherwise)
        for step in self.otherwise:
            if isinstance(step, _RouteStep) and lasts is not None:
                most = max(step.leg_days, lasts - SUPPLY_MARGIN) if longer else step.leg_days
                step.leg_days = round(min(most, lasts))
        return list(self.otherwise)

    def next_goal(self, result, state):
        if self._steps is None and self._ask is None:
            self._steps = self._by_a_stop(self.lasts, _ON_THE_WAY)
        if self._steps is None:
            if self._ask is None:
                self._ask, result = _OneGoalLeg(LoadSupplies(self.days)), None
            goal = self._ask.next_goal(result, state)
            if goal is not None:
                return goal
            if self._ask.status == DONE:
                self._steps = list(self.direct)
            else:
                from brain.route_stops import A_STOP_IN_DAYS
                from brain.supply_planner import days_aboard
                lasts = days_aboard()
                self._steps = self._by_a_stop(lasts, A_STOP_IN_DAYS) or self._by_a_route(lasts)
            result = None
        while self._steps:
            goal = self._steps[0].next_goal(result, state)
            if goal is not None:
                return goal
            step, result = self._steps.pop(0), None
            if step.status == DONE:
                continue
            if isinstance(step, _VoyageStep) and step.kind != "route" and step.never_sailed() \
                    and not self._refused:
                logger.warning(f"[mission_runner] {step.destination}: {step.reason} — by a route instead")
                self._refused = step.reason
                if self._stopping:
                    self._steps = self._by_a_route(self._stopping)
                    continue
                self._steps = list(self.otherwise)
                for s in self._steps:
                    if isinstance(s, _RouteStep):       # what is aboard lasts the whole way
                        s.leg_days = max(s.leg_days, int(self.days))
                continue
            self.status, self.reason = FAILED, step.reason
            if self._refused:
                self.reason = f"{self._refused}; and by a route: {step.reason}"
            return None
        self.status = DONE
        return None


@dataclass
class _ByWhatIsAboard:
    """Out of a village and on, by the supplies the ship has (user, 2027-01-01: "the fleet should look at
    the real number to decide the next stop"). A village shows none, so the number is read once it is left:
    Bororó was left on 17 days and the stop was picked for the 5 that were planned to be there."""

    ways: Callable                       # the days aboard, None when they did not read -> the steps
    status: str = RUNNING
    reason: str = ""
    _ask: Any = None
    _steps: Optional[list] = None

    def next_goal(self, result, state):
        if self._steps is None:
            if self._ask is None:
                if getattr(state, "state", None) not in ("sea", "world_map"):
                    return ClearOfTheVillage()
                self._ask, result = _OneGoalLeg(ReadHold(), support=True), None
            goal = self._ask.next_goal(result, state)
            if goal is not None:
                return goal
            self._steps = list(self.ways((getattr(result, "observed", None) or {}).get("supply_days")))
            result = None
        while self._steps:
            goal = self._steps[0].next_goal(result, state)
            if goal is not None:
                return goal
            step, result = self._steps.pop(0), None
            if step.status != DONE:
                self.status, self.reason = FAILED, step.reason
                return None
        self.status = DONE
        return None


# ── the mission ──────────────────────────────────────────────────────────────


def _same_port(a, b) -> bool:
    """Two port names for the same place — accent-blind and case-blind.

    The catalogue, the mission graph and the screen do not agree on accents ('Lubeck' /
    'Lübeck'), so comparing them raw would answer "not here" while standing in the port.
    """
    if not a or not b:
        return False
    from memory.places import fold_name
    return fold_name(a) == fold_name(b)


@dataclass
class InAChain:
    """What a mission has to know when it is one stage of a longer barter (`brain.barter_chain`)."""
    rounds: Optional[int] = None         # all the later stages take; None: as many as there are
    leftovers: bool = False              # a smaller round after those, on what is left of the materials
    keep: tuple = ()                     # the later stages' goods, which no overflow may throw away
    a_round: dict = field(default_factory=dict)   # {material bought: what one round takes of it}
    aboard: dict = field(default_factory=dict)    # what the plan has aboard when the stage begins
    came_from: str = ""                  # the village of the stage before
    kept_there: float = 5                # the days of supply left when leaving it
    left_it: bool = False                # seen outside a village since: the next one is this stage's
    ends: bool = True                    # nothing of the mission comes after this runner
    grade: Optional[str] = None          # the amity the good takes, kept up with gifts
    blue_gems: int = 0                   # the most the whole mission may spend on them


_NEGOTIATED = 1.2      # negotiated rounds give more than planned: 4,936 for 4,284 on 2026-12-30


@dataclass
class MissionRunner:
    """The graph, walked one work order at a time."""

    subtasks: list
    coords: Mapping[str, tuple]
    good: str
    village: str
    keep: tuple = ()
    min_supply_days: Optional[float] = None
    # Days by sea between two positions. Without it the next gather is simply the nearest.
    days_fn: Optional[Callable] = None
    # The days of supply the command names (user, 2026-12-30). None, the usual case: each leg is
    # weighed against what is aboard, `_carried` (docs/profit_per_hour.md).
    supply_days: Optional[float] = None
    # The days a full hold leaves room for at the village, `route_stops.days_kept_at`.
    village_days: Optional[float] = None
    # Units of the good the plan expects from the village; None when no plan was made.
    output: Optional[int] = None
    # A barter over two days: {"reset", "leave_by", "rounds_a_day"}, see `brain.two_day_barter`.
    two_days: Optional[dict] = None
    chain: Optional[InAChain] = None

    status: str = RUNNING
    reason: str = ""
    completed: list = field(default_factory=list)

    _leg: Any = None               # the SubTask being worked
    _runner: Any = None            # the step being worked
    _steps: list = field(default_factory=list)   # the steps left in this leg
    _from: Optional[str] = None    # the port the leg started from, if one was underfoot
    _last_port: Optional[str] = None   # the last port read, kept until the fleet is elsewhere
    _last_world: Optional[str] = None  # "port", "village" or "sea": what that was
    _look_first: bool = False          # the leg waits on a look at the overworld's port name
    # What the last gather actually READ off the sell grid, per material. An OBSERVATION,
    # kept because it is what tells us how many rounds the materials can fund — and a
    # material missing from it is UNREAD, never zero.
    _materials_aboard: dict = field(default_factory=dict)
    # The per-material breakdown the last gather reported — what is short, and how much was
    # wanted. Read by the reroute, which needs to know WHICH material a port failed to supply.
    _last_materials: dict = field(default_factory=dict)
    # Material -> the port that reported it scarce this season. The market says so outright;
    # the reroute acts on it without having to infer a gap from a breakdown it may not have.
    _cannot_supply: dict = field(default_factory=dict)
    # Leg id -> the excess aboard when room was last made for it. The same excess a second
    # time means selling it did not work, so it is not tried again.
    _room_made: dict = field(default_factory=dict)

    # A LEG IS ONE OR MORE STEPS, and the mission advances through them exactly as it
    # advances through legs. `_SailThenLeg` used to nest a sequencer inside a sequencer to
    # say "sail there, then buy"; two levels of the same walking, one of them hidden
    # (user, 2026-08-29). A gather is now simply [voyage, purchase].

    # ── the interface the dispatcher uses ────────────────────────────────────

    def where_it_stopped(self) -> str:
        """What the mission was doing when it stopped, for a caller whose loop ran out.

        `run_task` gives up after enough ticks with no progress, and the runner is still
        RUNNING at that point — so its `reason` is empty and the caller reported only "the
        mission stopped". Which leg it was on is the whole of the useful answer.
        """
        if self.reason:
            return self.reason
        if self._leg is not None:
            return f"stalled on {self._leg.id} ({self._leg.kind})"
        return "stopped before any leg started"

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        """The next work order, or None when the mission is over.

        A LOOP, NOT A LADDER. A step can finish the moment it is asked — a voyage to the port
        the fleet is already standing in is done immediately — so advancing has to keep going
        until something actually wants doing. Written as a ladder, that case returned None on
        the first call and the mission read as finished before it started.
        """
        self._note_where(state)
        # A BUY THAT MET THE WHOLE LIST FINISHES EVERY GATHER LEG. The leg carries the
        # outstanding union, so `met` means nothing is left to fetch anywhere — and the legs
        # still pending name PORTS, not materials nobody has.
        #
        # This was written and never called (live 2026-08-29): Amsterdam bought all three
        # materials and reported met, Barcelona then bought two of them AGAIN, and the fleet
        # was on its way to Tripoli for a third helping of Candle. The union shrank each time
        # only because the previous leg was marked done, which hid the repetition behind a
        # smaller order every port.
        if self._leg is not None and getattr(self._leg, "kind", None) == "gather":
            _obs = getattr(result, "observed", None) or {}
            self._settle_gathers(bool(_obs.get("met")), _obs.get("materials"))
            # A PORT SAYING WHAT IT CANNOT SUPPLY, in its own words. The market reports
            # `season: low, good: Raisin` when it finds a scarce shelf, and that is a direct
            # statement — stronger than inferring a gap from the have/want breakdown, which
            # is exactly what was missing at Madeira when the ledger had just been cleared.
            if _obs.get("season") == "low" and _obs.get("good"):
                port = str(_obs.get("port") or getattr(self._leg, "location", "") or "")
                self._cannot_supply[str(_obs["good"]).lower()] = port
            recipe = {m.lower() for m in self._per_round_needs()}   # a resumed run has read none
            for material, have in (_obs.get("owned") or {}).items():
                if str(material).lower() in recipe | set(self._materials_aboard):
                    self._materials_aboard[str(material).lower()] = int(have)
            if (_obs.get("cargo_full") and not self._leg.params.get("fill")
                    and self._make_room()):
                result = None                    # the trim is a fresh step

        for _ in range(len(self.subtasks) * 4 + 8):     # a leg cannot need more turns
            if self._runner is None:
                if not self._start_next_leg(state):
                    return None
                result = None                            # a fresh step gets a fresh start

            goal = self._runner.next_goal(result, state)
            if goal is not None:
                return goal

            if self._runner.status != DONE:              # the step gave up
                # ...WHICH IS NOT ALWAYS THE END OF THE MISSION. `_finish_leg` STEPS OVER a
                # refused trim — trimming is support, not a leg — and leaves the mission
                # RUNNING. Returning None here anyway threw that decision away: the runner
                # said "carry on without it" and then reported it had nothing to ask for.
                #
                # Live 2026-09-06 at Tripoli, with every material aboard and the barter one
                # sail away:
                #
                #     sell_surplus refused (trim to Candle 709, Iron 822, Matchlock Gun 411)
                #       — trimming is support, so the mission carries on without it
                #     MissionRunner has nothing more to ask for after 37 step(s)
                #       — status running
                #
                # `status running` with no work order is the shape of this bug: a FAILED
                # mission is meant to stop, a RUNNING one is meant to be asked again. So ask
                # the same question the DONE path below already asks.
                if self._look_first:                     # the look is help, not the leg
                    self._steps_after_the_look()
                    result = None
                    continue
                self._finish_leg()
                if self.status != RUNNING:
                    return None
                result = None
                continue
            if self._look_first:
                self._steps_after_the_look()
            elif self._steps:                            # more of THIS leg to do
                self._runner = self._steps.pop(0)
            else:
                self._finish_leg()
                if self.status != RUNNING:
                    return None
            result = None

        self.status = FAILED
        self.reason = "the mission advanced without ever asking for anything"
        logger.warning(f"[mission_runner] {self.reason}")
        return None


    # ── walking the graph ────────────────────────────────────────────────────

    def _everything_still_wanted(self) -> dict:
        """Every material any unfinished gather leg is waiting for.

        The union, not this leg's share — a market that has a material we still need is the
        cheapest place we will ever buy it, and it is on the screen either way.
        """
        wanted: dict = {}
        for t in self.subtasks:
            if t.done or t.kind != "gather":
                continue
            for material, qty in (getattr(t, "params", None) or {}).get("orders", {}).items():
                wanted[material] = max(wanted.get(material, 0), int(qty))
        return self._capped_to_fundable_rounds(wanted)

    def _planned_amounts(self) -> dict:
        """What the plan keeps of each material — every gather leg, finished ones included."""
        keep: dict = {}
        for t in self.subtasks:
            if t.kind != "gather":
                continue
            p = getattr(t, "params", None) or {}
            for amounts in (p.get("orders") or {}, p.get("keep_qty") or {}):
                for material, qty in amounts.items():
                    keep[material] = max(keep.get(material, 0), int(qty))
        return keep

    def _make_room(self) -> bool:
        """THE HOLD HAS NO ROOM: sell the excess here, then ask for the same goods again.

        Buying, trimming and bartering are parts of one goal and not a fixed order (user,
        2026-12-14: *"just sell excessives ... wire that at any step if no room"*). Buying
        takes whole shelves, so by the last material the hold can be full of the others' excess,
        and the trim that clears it waited for the gathers to finish. Live that day: 708 Honey
        and 1,394 Butter over the plan, no room for the Flour, and the mission ended at Porto.

        Excess is what the PLAN does not need — other goods first, then each material down to
        its planned amount. False once there is none left, or the same excess was already tried.
        """
        keep = self._planned_amounts()
        excess = {m: self._materials_aboard.get(str(m).lower(), 0) - q for m, q in keep.items()}
        excess = {m: n for m, n in excess.items() if n > 0}
        leg = self._leg
        if leg.id in self._room_made and (not excess or self._room_made[leg.id] == excess):
            keep = self._plan_for_the_whole_hold()
            if not keep:
                return False
            excess = {m: self._materials_aboard[m.lower()] - q for m, q in keep.items()
                      if self._materials_aboard[m.lower()] > q}
        self._room_made[leg.id] = excess
        logger.info(f"[mission_runner] no room at {leg.location} — selling the excess "
                    f"({excess or 'goods the plan does not name'}), then buying on")
        self._runner = _OneGoalLeg(FreeHold(keep=tuple(self.keep)), support=True)
        self._steps = [_OneGoalLeg(TrimHold(keep_qty=keep), support=True),
                       _OneGoalLeg(Hold(orders=self._everything_still_wanted()))]
        return True

    def _plan_for_the_whole_hold(self) -> dict:
        """THE PLAN DOES NOT FIT: lower it to the rounds this hold carries of EVERY material.

        Live 2026-12-30 at Naples: 2,203 Wine and 2,203 Coffee, 13 rounds each, left room for 301
        Silverware, 6 rounds. The same space holds 12 rounds of all three. {} when that would not
        gain a whole round, which is also what stops it from being done over and over.
        """
        recipe = {} if self.chain else self._per_round_needs()    # whole rounds of each stage, or none
        have = {m: self._materials_aboard.get(m.lower()) for m in recipe}
        if not recipe or None in have.values():
            return {}
        rounds = sum(have.values()) / sum(recipe.values())
        if rounds - min(have[m] / q for m, q in recipe.items()) < 1:
            return {}
        fits = {m.lower(): int(rounds * q) for m, q in recipe.items()}
        for t in self.subtasks:
            for amounts in ((t.params or {}).get("orders"), (t.params or {}).get("keep_qty")):
                for material in amounts or {}:
                    cap = fits.get(str(material).lower())
                    if cap is not None:
                        amounts[material] = min(int(amounts[material]), cap)
        logger.info(f"[mission_runner] the plan does not fit the hold — {rounds:.1f} rounds of "
                    f"every material do: {fits}")
        return {m: fits[m.lower()] for m in recipe}

    def _capped_to_fundable_rounds(self, wanted: dict) -> dict:
        """Never want more of a material than the scarcest FINISHED one can be bartered with.

        A ROUND CONSUMES ALL ITS MATERIALS, so every unit bought past the scarcest is dead
        weight. Live 2026-09-06, the Hutu run: Pig 1,828 bought and 1,099 used, because Raisin
        had stopped at 1,100.

        ONLY A MATERIAL WE HAVE STOPPED BUYING IS A CONSTRAINT. One still on the shopping list
        can still grow. A second rule here also held back whatever was ahead of a material
        still being bought, and it never ran, because the recipe was read in the wrong shape.
        Run on the real shape (2026-12-14) it cut Pig to the 472 already aboard while Raisin
        was simply not bought YET, and closed the Gijón leg without a voyage. It is gone; a
        full hold is `_make_room`'s job.

        MATCHED TO THE AMOUNT, NOT TO WHOLE ROUNDS, so the 15% extra survives: the extra is
        wanted below Friendly (user, 2026-12-14 — the goods are worth far more than the
        material), and it is only useful if every material carries it.

        No cap from a material unread or at 0: a misread there would cancel the whole gather.
        None in a chain either: a material there may be for two stages, or for a later one.
        """
        if self.chain:
            return wanted
        recipe = self._per_round_needs()
        shopping = {str(m).lower() for m in wanted}
        scarcest = None                                  # (aboard, per round) of the scarcest
        for material, per_round in recipe.items():
            key = str(material).lower()
            if key in shopping:
                continue
            have = self._materials_aboard.get(key)
            if not have:
                return wanted
            if scarcest is None or have / per_round < scarcest[0] / scarcest[1]:
                scarcest = (have, per_round)
        if scarcest is None:
            return wanted
        per_round_of = {str(m).lower(): q for m, q in recipe.items()}
        capped = dict(wanted)
        for material, qty in wanted.items():
            per_round = per_round_of.get(str(material).lower())
            if not per_round:
                continue
            cap = -(-scarcest[0] * per_round // scarcest[1])          # rounded up
            if cap < qty:
                capped[material] = cap
                logger.info(f"[mission_runner] {material}: wanting {cap} rather than {qty} — "
                            f"the scarcest material aboard is {scarcest[0]} at {scarcest[1]} "
                            "a round, and a round consumes them all")
        return capped

    def _per_round_needs(self) -> dict:
        """The pinned recipe's per-round materials, or {} when it is not known."""
        from brain import mission_progress
        recipe = (mission_progress.current() or {}).get("recipe") or {}
        return {str(m): int(q) for m, q in (recipe.get("materials") or {}).items() if int(q) > 0}

    def _settle_gathers(self, met: bool, materials: Optional[dict] = None) -> None:
        """Finish every gather leg whose OWN materials are aboard.

        TWO FLAGS, NOT ONE (user, 2026-09-02): a material is met or it is not, and the
        GATHERING is done only when every material is met. Sending each port the whole
        outstanding list is the optimisation that makes one visit buy several materials —
        Barcelona stocks Iron and Matchlock Gun both — so the list is what to BUY, and the
        per-material states are what to JUDGE BY. Judging a leg by the whole-order verdict
        conflates them, and that was the gap recorded here since 2026-08-30:

            Iron was pinned to Amsterdam; Barcelona sources it too and bought the whole
            outstanding list there, finishing Iron at 972 against 822. Candle was still
            short, so `met` was False, so `gather:Amsterdam` stayed pending — and the fleet
            sailed to Amsterdam for a material it already had 150 spare of.

        `met` still settles everything at once: nothing is left to fetch anywhere. Below
        that, a leg closes when each material IT wants reads "met". A material whose amount
        is UNKNOWN never closes one — the ledger says unknown precisely so someone goes and
        reads the sell grid, and treating it as covered would strand the material.

        What made the breakdown available: `material_states` used to be built inside
        `_goal_met` and flattened to a sentence, so the only thing that reached here was a
        boolean over the union — which is why the comment above used to say there was "no
        breakdown to give".
        """
        # AN ABSENT BREAKDOWN IS NOT AN EMPTY ONE. This assigned unconditionally, so any
        # result without a `materials` key wiped what the last good reading said — and the
        # reroute below is driven entirely by this field.
        #
        # Live 2026-09-07 at Madeira, the exact sequence that cost the mission a barter round:
        #
        #     15:38:41  the shelf could not be read across that purchase — re-reading the hold
        #     15:38:41  market -> finished {'sold': [], 'port': 'Madeira',
        #                                   'stopped_because': "'Raisin' is scarce here..."}
        #
        # That re-read clears the ledger on purpose, and `_observed` gates `materials` on the
        # ledger — so the result that ENDS a scarce gather is the one most likely to carry no
        # breakdown, because an unreadable shelf is the same condition that makes a port
        # scarce. The reroute then saw nothing short and returned silently, and the fleet
        # sailed with Raisin 1,211 of 1,712.
        #
        # Same rule as `_sell_page` returning None rather than []: "I could not look" and
        # "I looked and there is nothing" are different answers, and only one of them is news.
        if materials:
            self._last_materials = dict(materials)
        for material, st in (materials or {}).items():
            have = (st or {}).get("have")
            if have is not None:
                self._materials_aboard[str(material).lower()] = int(have)
        if met:
            for t in self.subtasks:
                if not t.done and t.kind == "gather":
                    logger.info(f"[mission_runner] {t.id} settled — its materials came aboard")
                    t.done = True
            return
        if not materials:
            return
        for t in self.subtasks:
            if t.done or t.kind != "gather":
                continue
            orders = (getattr(t, "params", None) or {}).get("orders") or {}
            if not orders:
                continue
            states = {m: (materials.get(m) or {}).get("state") for m in orders}
            if all(s == "met" for s in states.values()):
                logger.info(f"[mission_runner] {t.id} settled — {', '.join(orders)} "
                            "already aboard, bought elsewhere")
                t.done = True

    def gathering_is_complete(self) -> bool:
        """Every material this mission still wants is aboard.

        The SECOND flag. Distinct from "no gather legs remain": a leg stops when its runner
        stops, which can happen with a material short — live 2026-09-02 Tripoli finished
        `met: False` at Candle 206/704 and the leg was marked done anyway. Anything that
        means "gathering is behind us" must ask this, not the leg list.
        """
        return not self._everything_still_wanted()

    def _finish_leg(self) -> None:
        leg, runner = self._leg, self._runner
        self._leg, self._runner = None, None
        if (runner.status == DONE and leg.params.get("fill")
                and not any(self._materials_aboard.get(str(m).lower()) for m in leg.params["orders"])):
            runner.status, runner.reason = FAILED, "nothing came aboard to sail with"
        if runner.status == DONE:
            leg.done = True
            self.completed.append(leg.id)
            # THE BARTER IS THE PHASE BOUNDARY. Past it the goods are aboard and nothing
            # upstream may be revisited — which is exactly what the next run needs to know.
            if leg.kind == "sail_to_village" and self.two_days:
                from brain import mission_progress
                mission_progress.note(entered_at=time.time())
            if leg.kind == "barter":
                self._record_progress("advance", "sailing_route")
            if leg.kind == "gather":
                self._reroute_what_this_port_cannot_supply(leg, runner)
                if self.chain:
                    from brain import mission_progress
                    mission_progress.note(gathered=[t.id for t in self.subtasks
                                                    if t.kind == "gather" and t.done])
            logger.info(f"[mission_runner] {leg.id} done")
            return
        # TRIMMING IS SUPPORT, NOT A LEG OF THE MISSION (CLAUDE.md: "the task is gather,
        # barter, sell; trim, supply and capacity are SUPPORT — opportunistic when the place
        # affords them, never mandatory legs"). It frees space, and a hold that stays full is
        # something the barter already handles: the overflow dialog trades space for product.
        #
        # Live 2026-09-05 at Madeira the Sell tab did not open — the game drops roughly one
        # tap in twenty — so the trim REFUSED rather than reporting a hold it never saw,
        # which is correct. That refusal then failed the whole mission: the fleet sat one
        # port from Hutu with both materials aboard, and the run ended having bartered
        # nothing. The trim was over-stock by 108 Pig.
        #
        # So a refused trim is reported and stepped over. Every other leg still fails the
        # mission, because gather, barter and sell ARE the mission.
        if leg.kind == "sell_surplus":
            self.completed.append(leg.id)
            leg.done = True
            logger.warning(f"[mission_runner] {leg.id} refused ({runner.reason or 'failed'}) "
                           "— trimming is support, so the mission carries on without it")
            return

        # A LEG THAT REFUSED IS THE MISSION'S PROBLEM, not the leg's. Reported rather than
        # retried here: what to do about a port that will not sell needs the plan.
        self.status = FAILED
        self.reason = f"{leg.id}: {runner.reason or 'failed'}"
        logger.warning(f"[mission_runner] {self.reason}")

    def _reroute_what_this_port_cannot_supply(self, leg, runner) -> None:
        """A material this port cannot supply gets another port — now, not next run.

        STOPPING THE WASTE IS ONLY HALF OF IT. The buy round already refuses to grind a
        scarce shelf: "'Raisin' is scarce here this season — 2 refresh(es) is all this port is
        worth". But the mission then carried on regardless, and live 2026-09-07 it set off for
        San Village with ONE Raisin against 248 a round — zero barter rounds, a voyage spent
        to arrive unable to trade. The user asked for the other half: "it records the data and
        replans immediately".

        Raisin has three sources — Bordeaux, Madeira, Trabzon — and only Madeira was flagged.
        There was somewhere to go.

        A PORT IS ONLY TRIED ONCE, and a port already known scarce for that material is not
        tried at all; when neither leaves a candidate the mission carries on short, exactly as
        before, because a leg that cannot help is worse than no leg.

        `brain/mission.py::recover` does this for the OLD `run_mission` path, which the live
        mission stopped using — it is imported and unreachable. This is the same idea where
        the mission actually runs.
        """
        # Nothing reported yet is a real state — a gather that never reached a market has no
        # breakdown to reroute from.
        reported = getattr(self, "_last_materials", None) or {}
        short = [m for m, st in reported.items() if (st or {}).get("state") == "short"]
        # A PORT THAT SAID SO OUTRANKS AN INFERENCE. `_cannot_supply` holds what the market
        # itself reported scarce — `season: low, good: Raisin` — and that needs no breakdown
        # to be true. At Madeira the breakdown was the one thing missing, because the shelf
        # that could not be read is what made the port scarce in the first place.
        # MATCHED BY NAME, NOT BY SPELLING. `_cannot_supply` is keyed lower-case and
        # `_last_materials` however the market reported it, so `"raisin" not in ["Raisin"]`
        # was true and the same material was rerouted twice. Live 2026-09-07 at Bordeaux:
        #
        #     [mission_runner] Raisin: no other source to try — carrying on short
        #     [mission_runner] raisin: no other source to try — carrying on short
        #
        # It cost nothing there because both attempts reached the same answer, but with a
        # candidate available it would have added two identical gather legs.
        seen = {str(m).lower() for m in short}
        for material, where in (getattr(self, "_cannot_supply", None) or {}).items():
            if (str(where).lower() == str(leg.location or "").lower()
                    and str(material).lower() not in seen):
                short.append(material)
                seen.add(str(material).lower())
        if not short:
            return
        tried = {str((getattr(t, "params", None) or {}).get("port") or t.location).lower()
                 for t in self.subtasks if t.kind == "gather"}
        # A MATERIAL A PENDING LEG ALREADY COVERS NEEDS NO NEW SOURCE. Short HERE is not
        # short everywhere: the plan may simply not have reached the port that sells it.
        #
        # Live 2026-09-07 at Madeira, this fired twice — rightly for Raisin, and wrongly for
        # Pig, which `gather:Faro` was on its way to buy. It added `gather:Gijon:Pig` for a
        # material that was one leg from being met. (The pre-sail settle would have closed it
        # again, so it cost nothing this time; that is luck, not design.)
        still_planned = {str(m).lower()
                         for t in self.subtasks if t.kind == "gather" and not t.done
                         for m in ((getattr(t, "params", None) or {}).get("orders") or {})}
        for material in short:
            if str(material).lower() in still_planned:
                logger.info(f"[mission_runner] {material} is short here, but a pending leg "
                            "already goes where it is sold — not rerouting it")
                continue
            want = (reported.get(material) or {}).get("want")
            alt = self._another_source(material, tried)
            if alt is None:
                logger.info(f"[mission_runner] {material}: no other source to try — "
                            "carrying on short")
                continue
            ident = f"gather:{alt}:{material}"
            logger.warning(f"[mission_runner] {material} is short and {leg.location} cannot "
                           f"supply it — adding {ident}")
            self.subtasks.append(type(leg)(id=ident, kind="gather", location=alt,
                                           params={"port": alt,
                                                   "orders": {material: int(want or 0)}}))
            # AND NOTHING DOWNSTREAM MAY START WITHOUT IT. Adding the leg is not the same as
            # ORDERING it: the tail is a dependency chain built at plan time —
            # `sell_surplus` deps on the ORIGINAL gather ids, `sail_to_village` on
            # `supply_verify` — so a leg added later hangs outside it and the runner is free
            # to pick anything else that is runnable.
            #
            # Live 2026-09-07 it did exactly that: `adding gather:Bordeaux:Raisin`, then
            # sell_surplus, supply_verify, and `next leg: sail_to_village` — sailing for San
            # with 331 Raisin against 248 a round. Past that departure there is no more
            # gathering at all (`_departed_for_the_village`), so the leg would never have run.
            self._make_everything_downstream_wait_for(ident)
            tried.add(alt.lower())

    def _make_everything_downstream_wait_for(self, ident: str) -> None:
        """Every pending leg that is not itself a gather now depends on `ident`.

        Blunt on purpose. The tail is ordered among itself already, so adding one more
        predecessor to each pending member cannot reorder it — it only stops the whole tail
        from starting before the material is aboard. Gathers are left alone because they are
        mutually unordered by design and ranked by cost.
        """
        for other in self.subtasks:
            if other.done or other.kind == "gather" or other.id == ident:
                continue
            if ident not in (other.deps or ()):
                other.deps = tuple(other.deps or ()) + (ident,)

    def _another_source(self, material: str, tried: set) -> Optional[str]:
        """A PORT that sells `material`, untried; one known scarce there only when its recorded
        shelf holds a fifth of what is still needed.

        PORTS ONLY. A village is a real source — some materials are sold at both, some at
        only one — but reaching one is a barter on a different world-map tab, not a market
        visit, and this reroute builds a `gather` leg that buys. `source_villages` is
        recorded beside the ports for the day that leg exists; sending a buyer to a village
        would fail at the shelf instead of failing here.

        Live 2026-09-08: `gather:Chinook:Matchlock Gun`. 'Chinook' was half of 'Chinook
        Village', which was never a source at all — it was a row of the world map's village
        list showing behind the Source dialog, read because the reader used a fixed window
        instead of the dialog's own box. The fleet searched the PORT list for it twenty
        times, typed it, scrolled it, and rightly refused. Seville, two entries further
        down and a real port that sells the gun, was never reached.
        """
        try:
            from memory.barter_kb import all_recipes, load_recipe
            from memory.market_kb import season_of, shelf_of
            from memory.places import resolve_source_port
            from brain.gathering_solver import shelf_is_worth_working
            recipe = load_recipe(self.good)
            row = (getattr(self, "_last_materials", None) or {}).get(material) or {}
            outstanding = int(row.get("want") or 0) - int(row.get("have") or 0)
            inputs = list(getattr(recipe, "inputs", None) or [])
            if self.chain:                       # it may be for a later stage
                inputs += [i for r in all_recipes() for i in r.inputs]
            for inp in inputs:
                if str(inp.material).lower() != str(material).lower():
                    continue
                for port in (inp.source_ports or []):
                    if str(port).lower() in tried:
                        continue
                    # A NAME THAT IS NOT A PORT IS NOT A DESTINATION. The catalogue is the
                    # same one the reader checks against; a stale entry cannot become a
                    # course again just because it is sitting in the KB.
                    if resolve_source_port(port) is None:
                        logger.info(f"[mission_runner] {port!r} is not a port — not routing "
                                    f"{material} there")
                        continue
                    # SCARCE IS NOT USELESS, by the market's own test. Live 2026-12-18 Kozhikode
                    # (205 a shelf) had filled the Tucano run; recorded scarce, it was skipped for
                    # Mura, which would have sailed with one round.
                    shelf = shelf_of(port, material) or 0
                    if (season_of(port, material) == "low"
                            and not shelf_is_worth_working(shelf, outstanding)):
                        logger.info(f"[mission_runner] skipping {port} for {material} — scarce "
                                    f"there this season, {shelf} a shelf against {outstanding}")
                        continue
                    return port
        except Exception as exc:              # noqa: BLE001 — no alternative is not a crash
            logger.debug(f"[mission_runner] could not look for another source: {exc}")
        return None

    def _record_progress(self, what: str, phase: str = "") -> None:
        """Tell `mission_progress` how far this mission has got. Never fails the mission.

        THE DISPATCHER PATH RECORDED ONLY ITS START, and that was enough to send a fleet back
        across the map. `mission_runner` advanced the phase to "bartering" when the sail to
        the village began and then never touched it again — no `sailing_route`, no `finish`
        — so a mission that ran to completion still LOOKED in-flight to the next launch:

            [barter_command] already bartering for Svear Village (3705s ago) — skipping the
                             check and the plan, arriving and bartering with what is aboard
            [barter_command] not at a village (state is 'sub_menu:sell') — sailing to Svear

        Live 2026-09-06: the fleet was standing in Lisboa's market with 3,668 Birch Tree
        aboard, its barter six rounds finished an hour earlier, and it set sail for Svear
        Village to barter again. The record is only stale for six hours, so this cannot be
        left to expire — it is the window in which a relaunch is most likely.
        """
        try:
            from brain import mission_progress
            if what == "finish":
                if self.chain is None or self.chain.ends:
                    mission_progress.finish()
            else:
                mission_progress.advance(phase)
        except Exception as exc:              # noqa: BLE001 — bookkeeping, not the mission
            logger.debug(f"[mission_runner] could not record progress: {exc}")

    def _settle_gathers_already_aboard(self) -> None:
        """Close a gather leg whose materials are ALREADY ABOARD — before the sail, not after.

        `_settle_gathers` runs on ARRIVAL, from the market's own per-material read, so a leg
        that needs nothing is only discovered once the voyage has been spent. Live
        2026-09-06: the fleet finished at Tripoli, sailed to Barcelona, read the hold, found
        Iron and Matchlock Gun both already aboard —

            gather:Barcelona settled — Iron, Matchlock Gun already aboard, bought elsewhere

        — and sailed BACK to Tripoli for the Candle. Everything needed to skip it was in the
        ledger before the fleet left.

        This is the predicate half of `docs/the_plan_is_a_checklist.md`: "an item is done when
        the WORLD says so". The world had already said so.

        AN UNREAD MATERIAL NEVER CLOSES A LEG. `_materials_aboard` holds what was actually
        read off a sell grid; a material missing from it is unknown, not absent, and skipping
        a voyage on an unknown would strand the material — the same rule `_settle_gathers`
        follows for exactly the same reason.
        """
        held = self._materials_aboard
        if not held:
            return
        wanted = self._everything_still_wanted()
        for leg in self.subtasks:
            if leg.done or leg.kind != "gather":
                continue
            orders = (getattr(leg, "params", None) or {}).get("orders") or {}
            if not orders:
                continue
            covered = []
            for material in orders:
                have = held.get(str(material).lower())
                want = wanted.get(material)
                if have is None or want is None or have < want:
                    covered = None
                    break
                covered.append(material)
            if covered:
                leg.done = True
                self.completed.append(leg.id)
                logger.info(f"[mission_runner] {leg.id} needs nothing — "
                            f"{', '.join(covered)} already aboard, so no voyage is spent")

    def _can_run_here(self, leg, state) -> Optional[str]:
        """Why this leg cannot run from where the fleet is, or None if it can.

        A market leg at sea is not a failure of the market — there is no market. The graph
        gives these legs no location because they run wherever the fleet already is, which
        assumed the fleet was at a port. Live 2026-08-29 it was adrift, the trim was picked
        anyway, and `tap_building_entry` refused: "Not the building list (no tab icons)".
        It was right to refuse; nothing had told it we were nowhere near a market.
        """
        where = getattr(state, "state", None) or getattr(state, "location", None)
        if leg.kind not in _ASHORE_ONLY:
            return None
        from brain.run_goal import port_is_underfoot
        ashore = port_is_underfoot(where)
        if ashore is False:
            return (f"{leg.id} happens inside a market and there is none on {where!r}")
        # None means the screen COVERS a world rather than replacing it — the map, a notice,
        # the lock. We cannot see what is underneath, so we do not judge; the dispatcher
        # clears it and the next look answers.
        return None

    # Everything the mission does BEFORE it reaches the village. Standing there settles all
    # of it at once — see `_arrived_at_the_village`.
    _THE_APPROACH = ("sell_surplus", "gather", "supply_verify", "sail_to_village")

    def _departed_for_the_village(self, state) -> None:
        """ONCE THE TASK DEPARTS FOR THE VILLAGE THERE IS NO MORE GATHERING (user,
        2026-08-30). The trim and the checks all happen BEFORE that departure; after it the
        mission is just the barter and the sail to sell.

        The departure, not the arrival, is the line — and it is `mission_progress` that
        remembers it, whose own phases already say so: "Leaving this phase ends cargo checking
        for the rest of the task", "Leaving this phase means the goods are aboard; the barter
        is not re-run". Being COMPANY-owned, it survives a restart, so a run interrupted
        mid-voyage does not re-plan itself back into gathering.

        Standing in the village settles it too, as a backstop: being here is what "got here"
        means, and it costs nothing to notice.

        Live 2026-08-30 without this: a run started at Svear with the Birch Tree already
        aboard, skipped the trim (no market in a village), and picked `gather:Amsterdam` —
        setting out to fetch materials it was carrying. It could not leave either, and the
        guard stopped it having done nothing.

        The mechanism it replaces: a village reads `port=None`, so "a leg underfoot wins"
        cannot fire, every distance collapses to 0.0, and `min()` returns whatever leg came
        first in the graph.

        NOTE the assumption, since it is worth seeing: this trusts that A village with a
        pending barter is THE village. The name is not read here (`name=None` on these
        frames), and the mission carries exactly one barter. If missions ever carry two, this
        needs the name.
        """
        if not any(t.kind == "barter" and not t.done for t in self.subtasks):
            return
        where = getattr(state, "state", None) or getattr(state, "location", None)
        there = past_it = where == "village" and not self._at_the_last_village()
        if not past_it:
            try:
                from brain import mission_progress
                past_it = mission_progress.at_least("bartering")
            except Exception as exc:
                logger.debug(f"[mission_runner] no mission phase to read: {exc}")
        if not past_it:
            return
        for t in self.subtasks:
            if t.kind == "sail_to_village" and self.chain and not there:
                continue                         # a restart on the way there still has to sail
            if not t.done and t.kind in self._THE_APPROACH:
                logger.info(f"[mission_runner] {t.id} settled — the mission has left for "
                            "the village; gathering is over")
                t.done = True

    def _at_its_grade(self, barter):
        """The barter, with gifts whenever the amity is below what its good takes."""
        if not (self.chain and self.chain.grade):
            return barter
        from brain import mission_progress
        from brain.barter_at_a_grade import BarterAtAGrade
        kept = mission_progress.current() or {}
        return BarterAtAGrade(barter, self.good, self.village, self.chain.grade,
                              last=self.chain.rounds is None, blue_gems=self.chain.blue_gems,
                              spent=kept.get("gift_gems") or 0, made_some=bool(kept.get("made_some")),
                              note=mission_progress.note)

    def _start_next_leg(self, state) -> bool:
        self._departed_for_the_village(state)
        pending = [t for t in self.subtasks if not t.done]
        if not pending:
            self.status = DONE
            # THE MISSION IS OVER, SO SAY SO WHERE THE NEXT RUN WILL LOOK. `mission_progress`
            # survives the process; a mission left recorded as in-flight is what the next
            # launch RESUMES, and resuming skips planning entirely.
            self._record_progress("finish")
            logger.info("[mission_runner] every leg is done")
            return False

        self._settle_gathers_already_aboard()
        pending = [t for t in self.subtasks if not t.done]
        if not pending:
            self.status = DONE
            self._record_progress("finish")
            logger.info("[mission_runner] every leg is done")
            return False

        done_ids = {t.id for t in self.subtasks if t.done}
        runnable = [t for t in pending if all(d in done_ids for d in t.deps)]
        if not runnable:
            self.status = FAILED
            self.reason = f"deadlock: nothing runnable (pending={[t.id for t in pending]})"
            logger.warning(f"[mission_runner] {self.reason}")
            return False

        # STANDING ON IT BEATS EVERY DISTANCE. A gather leg names the port that SOURCES its
        # material — Amsterdam has the Iron, Tripoli has the Candle — so a leg whose port is
        # the one under our feet is not merely the nearest, it is the one that costs no
        # voyage at all. Sailing away from a material we are standing on is wrong at any
        # distance, and saying so as a rule means a bad position read can no longer trade it
        # away for a arithmetic comparison.
        #
        # Live 2026-08-29: the fleet was in Amsterdam and the port name read as 'Peking' (a
        # 'Herring' label snapped to the nearest port at 0.62). Ranked by distance from
        # Peking, Tripoli won, and the mission left the Iron it had come for behind.
        here_port = getattr(state, "port", None)
        underfoot = [t for t in runnable if _same_port(t.location, here_port)]
        if underfoot:
            leg = underfoot[0]
        else:
            # THE CHEAPEST FROM WHERE WE ARE NOW, re-decided every time — the same rule
            # `run_mission` used, and the reason it re-evaluated after every leg. Where we
            # are is read from `state`, not remembered from the last leg's destination.
            here = self._here(state)
            leg = (self._first_of_the_trip(here, runnable)
                   or min(runnable, key=lambda t: self._distance(here, t.location)))

        # CHECK BEFORE ACTING, NOT AFTER (Guiding Principle #6). A leg whose precondition the
        # world does not meet is reported now, rather than dispatched and refused downstream
        # where the reason is a UI message about tab icons.
        cannot = self._can_run_here(leg, state)
        if cannot:
            if getattr(leg, "optional", False):
                # SKIPPED, NOT FAILED. Only the trim before the VILLAGE is required — the
                # barter output has to fit somewhere. The pre-gather clear frees space before
                # buying, which is worth doing and not worth stranding a mission over, and
                # the gather port has a market of its own.
                logger.info(f"[mission_runner] skipping {leg.id}: {cannot}")
                leg.done = True
                return self._start_next_leg(state)
            self.status, self.reason = FAILED, cannot
            logger.warning(f"[mission_runner] {cannot}")
            return False

        short = self._short_of_a_round() if leg.kind == "sail_to_village" else None
        if short:
            self.status = FAILED
            self.reason = f"not one round can be played: {short}. Stopped before sailing on"
            logger.warning(f"[mission_runner] {self.reason}")
            return False

        self._leg = leg
        self._from = getattr(state, "port", None) or self._last_port
        if self._needs_a_look(leg):
            # WHERE THE LEG STARTS IS ON THE SCREEN (user, 2026-12-18): the port overworld
            # names the port. Go and read it before measuring the leg, never guess.
            self._look_first, self._steps = True, []
            self._runner = _OneGoalLeg(ArriveAshore("finding out which port this leg starts "
                                                    "from"), support=True)
            logger.info(f"[mission_runner] {leg.id}: no port read here — looking at the "
                        "overworld's port name before measuring the leg")
            return True
        steps = self._runner_for(leg)
        self._steps = list(steps) if steps else []
        self._runner = self._steps.pop(0) if self._steps else None
        if self._runner is None:
            self.status = FAILED
            self.reason = f"no work order for a {leg.kind!r} leg ({leg.id})"
            logger.warning(f"[mission_runner] {self.reason}")
            return False
        if leg.kind == "sail_to_village":
            # THE LINE ITSELF. Picking this leg is the departure, and after it the mission
            # never gathers or trims again — recorded where it survives a restart.
            #
            # ONLY IF GATHERING ACTUALLY FINISHED. This marker is monotonic by design
            # ("Never moves backwards") and is read after a restart to SKIP the check and
            # the plan entirely, so writing it on a false premise cannot be undone by
            # anything later observed — only by six hours passing.
            #
            # Live 2026-09-02: Tripoli's Candle buy returned `met: False` at 206/704, the
            # leg was marked done regardless, this line ran, and the run was killed
            # mid-voyage. The relaunch read "already bartering (3387s ago) — skipping the
            # check and the plan", sailed straight to Svear with 206 Candle, and bartered
            # 2 rounds where 6 were planned. It never entered a market at all.
            #
            # Re-planning after a restart is cheap and self-correcting: the plan buys only
            # the SHORTFALL, so a full hold orders nothing. That is a worse-case extra
            # remote check, against a voyage spent carrying materials for a third of the job.
            if not self.gathering_is_complete():
                logger.warning(
                    "[mission_runner] sailing to the village with gathering INCOMPLETE — "
                    f"still wanted: {self._everything_still_wanted()}. Not recording "
                    "'bartering': a restart must re-plan and finish the gather, not resume "
                    "on the assumption that the hold is loaded.")
            else:
                try:
                    from brain import mission_progress
                    mission_progress.advance("bartering")
                except Exception as exc:
                    logger.debug(f"[mission_runner] could not record the departure: {exc}")
        logger.info(f"[mission_runner] next leg: {leg.id} ({leg.kind})")
        return True

    def _at_the_last_village(self) -> bool:
        """In a chain: is the village the fleet is at, or put to sea from, the stage before's?"""
        return bool(self.chain and self.chain.came_from and not self.chain.left_it)

    def _goods_aboard(self) -> int:
        planned = {str(m).lower(): q for m, q in (self.chain.aboard if self.chain else {}).items()}
        return sum({**planned, **self._materials_aboard}.values())

    def _short_of_a_round(self) -> Optional[str]:
        """A stage short of ONE material makes nothing for the last one, so a chain says so while there
        is still a port to stop in. Only what was read counts."""
        read = {m: self._materials_aboard.get(str(m).lower())
                for m in (self.chain.a_round if self.chain else {})}
        return ", ".join(f"{m} {have} of {self.chain.a_round[m]}" for m, have in read.items()
                         if have is not None and have < self.chain.a_round[m]) or None

    def _here(self, state) -> Optional[tuple]:
        port = getattr(state, "port", None)
        return self._position(port)

    def _position(self, port) -> Optional[tuple]:
        """Where a port is, however its name is spelled. The screen says "Mérida" and "Rio de
        Janeiro"; `coords` is keyed "Merida" and "Rio De Janeiro". Looked up exactly, 14 ports
        had no position, and a leg from one skipped the supply check (2026-12-27)."""
        return next((at for name, at in self.coords.items() if _same_port(name, port)), None)

    def _first_of_the_trip(self, here, runnable):
        """The gather to sail to next, by the whole trip that is left and not by the next hop.

        Nearest first would undo the plan: from Palma it takes Málaga before Antalya, and then
        has the whole Mediterranean to come back through to a village that is just past Málaga.
        """
        if self.days_fn is None or here is None or len(runnable) < 2 \
                or any(t.kind != "gather" for t in runnable):
            return None
        from brain.gathering_solver import plan_gathering
        from brain.sea_distance import village_position
        trip = plan_gathering([t.id for t in runnable], {t.id: [t.location] for t in runnable},
                              self.coords, here, end=village_position(self.village),
                              days_fn=self.days_fn)
        return next((t for t in runnable if trip.route and t.location == trip.route[0]), None)

    def _distance(self, here, location) -> float:
        there = self._position(location)
        if here is None or there is None:
            return 0.0                          # unknown is not far, it is unranked
        return ((here[0] - there[0]) ** 2 + (here[1] - there[1]) ** 2) ** 0.5

    # ── a leg, as work orders ────────────────────────────────────────────────

    _MEASURED = ("gather", "sail_to_village", "sail_to_sell")

    def _needs_a_look(self, leg) -> bool:
        return (self.days_fn is not None
                and leg.kind in self._MEASURED and not self._from
                and self._last_world != "village")

    def _steps_after_the_look(self) -> None:
        """The look is over: measure the leg from what it read, and start it."""
        self._look_first = False
        self._from = self._last_port
        if (self.chain and self._leg.kind == "sail_to_village" and self._last_world == "village"
                and not self._at_the_last_village()):
            steps = [_OneGoalLeg(ArriveAshore("the village this stage is played at"), support=True)]
        else:
            steps = list(self._runner_for(self._leg) or [])
        self._runner = steps.pop(0) if steps else None
        self._steps = steps
        if self._runner is None:
            self.status = FAILED
            self.reason = f"no work order for a {self._leg.kind!r} leg ({self._leg.id})"

    def _note_where(self, state) -> None:
        """The last place the fleet was READ to be. A leg starts in a market or on the map as
        often as on the overworld, and neither names the port."""
        port, where = getattr(state, "port", None), getattr(state, "state", None)
        if port:
            self._last_port, self._last_world = port, "port"
        elif where == "village" or (where == "sea" and self._last_world != "village"):
            # Put to sea from a village, the fleet is still in its waters until a port is read.
            self._last_port, self._last_world = None, where
        if self._at_the_last_village() and (port or (
                where == "sea" and getattr(self._leg, "kind", None) == "sail_to_village")):
            # Kept for a restart: the next village the fleet stands in is this stage's.
            from brain import mission_progress
            self.chain.left_it = True
            mission_progress.note(left_it=True)

    def _start_of_leg(self) -> Optional[tuple]:
        """Where the leg starts: the port it was read at, or the village it was read at.

        NEVER THE VILLAGE BY DEFAULT (2026-12-18). With no port read where the leg began, this
        used to answer the village — so the leg FROM Hangzhou TO Qashqai measured 0 days and
        sailed straight, 14 days on 13 of supply, and the leg from Las Palmas measured from the
        Gulf and was wrongly routed. Unknown is None, and the caller says so."""
        from brain.sea_distance import village_position
        if self._from:
            return self._position(self._from)
        if self._last_world == "village":
            return village_position(self.chain.came_from if self._at_the_last_village()
                                    else self.village)
        return None

    def _boom_still_on(self, p: dict):
        from brain.boom_runner import BoomStillOn
        from brain.canals import crossing
        start, there = self._start_of_leg(), self._position(p["sell_port"])
        days = self.days_fn(start, there) if self.days_fn and start and there else None
        harbour = None if self._from else self._port_by(self.village)
        return BoomStillOn(port=p["sell_port"], good=p.get("good") or self.good, days=days,
                           legs=2 if days is not None and crossing(start, there) else 1,
                           harbour=_VoyageStep(harbour) if harbour else None)

    def _sale(self, p: dict):
        """The sale at the end of the voyage: the hold as it comes, or at the port's bazaar."""
        if p.get("keep_aboard"):               # "without selling": the look at the port is the end
            return _OneGoalLeg(ArriveAshore("the goods stay aboard, as asked"), support=True)
        if p.get("boom"):
            from brain.boom_runner import BoomSale
            return BoomSale(port=p["sell_port"], good=p.get("good") or self.good)
        if p.get("bazaar"):
            from brain.bazaar_runner import BazaarSale
            return BazaarSale(port=p["sell_port"], good=p.get("good") or self.good,
                              listed_until=(self.two_days or {}).get("bazaar_ends"))
        return _OneGoalLeg(SellHold(everything=True))

    def _carried(self) -> float:
        """The days of supply the leg can count on: what the village left room for, what the command
        names, or what the harbour loads beside the materials aboard."""
        from brain.supply_planner import DEFAULT_SUPPLY_DAYS, days_aboard
        if not self._from and self._last_world == "village":
            return (self.chain.kept_there if self._at_the_last_village()
                    else self._kept_at_the_village())
        return (self.supply_days or days_aboard(self._goods_aboard())
                or DEFAULT_SUPPLY_DAYS)

    def _kept_at_the_village(self) -> float:
        from brain.supply_planner import village_reserve_days
        return self.village_days or village_reserve_days(self.supply_days)

    def _days_to_carry(self, start, there) -> Optional[float]:
        from brain.sea_distance import days_to_carry
        days = self.days_fn(start, there)
        return None if days is None else days_to_carry(start, there, days)

    def _longest_leg(self, start, there) -> Optional[float]:
        """The days that must be aboard to sail it without a stop: by a canal, the longer side of it."""
        from brain.canals import crossing
        from brain.sea_distance import port_position, sailing_days
        way = crossing(start, there)
        if way is None:
            return self._days_to_carry(start, there)
        return max(sailing_days(port_position(way.enter), start),
                   sailing_days(port_position(way.leave), there))

    def _days_out_and_back(self, village: str, back: float) -> Optional[float]:
        """The days to the village and on to a harbour, or None where they cannot be measured."""
        from brain.sea_distance import village_position
        start, there = self._start_of_leg(), village_position(village)
        days = self._longest_leg(start, there) if self.days_fn and start and there else None
        return None if days is None else days + back

    def _too_far(self, destination: str) -> bool:
        """Beyond the supplies by the chart (an upper bound), so sailed by a route. So is a leg a
        canal shortens, however short: `RouteRunner` is what takes the fleet through one."""
        if self.days_fn is None:
            return False
        from brain.canals import crossing
        from brain.sea_distance import village_position
        start = self._start_of_leg()
        there = self._position(destination) or village_position(destination)
        if start is None or there is None:
            logger.warning(f"[mission_runner] cannot measure the way to {destination}: no "
                           "port or village read where this leg starts — sailing straight")
            return False
        if crossing(start, there) is not None:
            return True
        days = self._days_to_carry(start, there)
        return days is not None and days > self._carried()

    def _no_way_back(self, village: str) -> bool:
        """Should the fleet supply at the village's nearest port first? A village has no harbour
        (user, 2026-12-18): the leg there and the leg from there to its nearest port are sailed on
        what was loaded at the last port. Yes when the two together are beyond the supplies, and only
        then (user, 2026-12-31): a port on the way is a stop of some 8 minutes for nothing."""
        if self.days_fn is None:
            return False
        from brain.sea_distance import village_position
        start, at = self._start_of_leg(), village_position(village)
        port = self._port_by(village)
        if start is None or at is None or port is None or _same_port(port, self._from):
            return False
        there, back = self._days_to_carry(start, at), self._days_to_carry(at, self.coords[port])
        if there is None or back is None:
            return False
        if there + back > self._carried():
            logger.info(f"[mission_runner] {village} is {there:.1f} days out and {back:.1f} more "
                        f"to {port}, beyond {self._carried():.0f} days of supply — supplying at "
                        f"{port} first")
            return True
        return False

    def _route_to(self, place: str, leg_days: Optional[float] = None) -> _RouteStep:
        from brain.supply_planner import DEFAULT_SUPPLY_DAYS
        return _RouteStep(place, leg_days or self.supply_days or DEFAULT_SUPPLY_DAYS)

    def _way_home(self, start: Optional[str], port: str) -> list:
        """From a harbour to the sale, the hold full of what the village gave. The harbour says whether
        the supplies that fit beside it last the whole way; a route goes by what does fit."""
        from brain.canals import crossing
        from brain.supply_planner import MIN_SUPPLY_DAYS
        here, there = self._position(start), self._position(port)
        days = self._longest_leg(here, there) if self.days_fn and here and there else None
        if days is None:
            return [self._voyage_to(port)]
        direct = self._route_to(port, max(days, MIN_SUPPLY_DAYS)) if crossing(here, there) \
            else _VoyageStep(port)
        if days <= MIN_SUPPLY_DAYS:
            return [direct]
        return [_DirectIfSupplied(days, [direct], [_RoomForGoods(), self._route_to(port)],
                                  stop=self._stop_between(start, port, here, there))]

    def _stop_between(self, origin: str, place: str, start, there, back: float = 0.0) -> Optional[Callable]:
        """Finds the port that makes two legs of this one, among the user's own stops where they gave any.
        None for a way through a canal, which is the route runner's."""
        from brain.activities.route_planner import given_stops
        from brain.canals import crossing
        from brain.route_stops import one_stop
        if crossing(start, there):
            return None
        given = given_stops(origin, place)
        return lambda lasts, detour: one_stop(start, there, lasts, back, detour, given)

    def _direct_if_supplied(self, place: str, direct: list, otherwise: list,
                            back: float = 0.0) -> list:
        """`otherwise`, unless the leg is longer than the days aboard: then the harbour is asked for them
        first. `back` is the way from a village to a harbour."""
        from brain.canals import crossing
        from brain.sea_distance import village_position
        start, there = self._start_of_leg(), self._position(place) or village_position(place)
        if not self._from or self.days_fn is None or start is None or there is None:
            return otherwise                    # no harbour to ask, or no way to measure
        days = self._longest_leg(start, there)
        if days is None:
            return otherwise
        if crossing(start, there):              # the route runner takes the fleet through it
            direct = [self._route_to(place, days + back)]
        if days + back <= self._carried():
            return direct if crossing(start, there) else otherwise
        logger.info(f"[mission_runner] {place} is {days + back:.1f} days: direct, if the harbour can "
                    "load for it")
        return [_DirectIfSupplied(days + back, direct, otherwise,
                                  stop=self._stop_between(self._from, place, start, there, back),
                                  lasts=self._carried())]

    def _from_the_last_village(self, place: str) -> Optional[list]:
        """The way out of the village a chain's last stage was played at, by what is aboard. None when the
        fleet is not there."""
        if self._from or self._last_world != "village" or not self._at_the_last_village():
            return None
        return [_ByWhatIsAboard(lambda days: [
            *self._look_at_the_prices(), *self._ways_from_the_last_village(place, days)])]

    def _look_at_the_prices(self) -> list:
        """With goods of an earlier stage aboard, the map that is opened to sail says what they bring elsewhere
        (user, 2027-01-01: "that page can be checked both in port or sailing")."""
        from brain.activities.world_map import ReadCargoPrice
        return [_OneGoalLeg(ReadCargoPrice(), support=True)] if self.chain and self.chain.came_from else []

    def _ways_from_the_last_village(self, place: str, aboard: Optional[float]) -> list:
        """Straight there when what is aboard lasts the way, else by a port on the way that it
        reaches, else by the harbour beside the village."""
        from brain.activities.route_planner import given_stops
        from brain.canals import crossing
        from brain.route_stops import days_to_a_harbour, is_village, one_stop
        from brain.sea_distance import village_position
        from brain.supply_planner import MIN_SUPPLY_DAYS, days_aboard
        village = is_village(place)
        there = self._position(place) or village_position(place)
        back = days_to_a_harbour(place) if village else 0.0
        step = _VoyageStep(place, kind="village" if village else "port")
        days = self._days_to_carry(self._start_of_leg(), there) if self.days_fn else None
        aboard = aboard or self.chain.kept_there
        logger.info(f"[mission_runner] {place} is {'?' if days is None else round(days + back)} days from "
                    f"{self.chain.came_from}, with {aboard:.0f} days aboard")
        if days is not None and days + back <= aboard:
            return [step]
        loads = days_aboard(self._goods_aboard())
        beside = self._port_by(self.chain.came_from)
        start = self._start_of_leg()
        port = (one_stop(start, there, loads, back, _ON_THE_WAY, given_stops(beside, place), first=aboard)
                if loads and beside and there and not crossing(start, there) else None) or beside
        if port is None or _same_port(port, place):
            return [step]
        at = self._position(port)
        longest = self._longest_leg(at, there) if self.days_fn else None
        if longest is None:
            return [_VoyageStep(port), self._route_to(place)]
        if crossing(at, there):
            step = self._route_to(place, max(longest + back, MIN_SUPPLY_DAYS))
        if longest + back <= MIN_SUPPLY_DAYS:
            return [_VoyageStep(port), step]
        return [_VoyageStep(port),
                _DirectIfSupplied(longest + back, [step], [self._route_to(place)],
                                  stop=self._stop_between(port, place, at, there, back),
                                  lasts=loads)]

    def _voyage_to(self, port: str):
        if self._too_far(port):
            logger.info(f"[mission_runner] {port} is beyond the supplies, or shorter by a canal "
                        "— sailing a route")
            return self._route_to(port)
        return _VoyageStep(port)

    def _port_by(self, village: str) -> Optional[str]:
        """The port nearest the village by sea."""
        from brain.sea_distance import sailing_days, village_position
        at = village_position(village)
        if at is None:
            return None
        near = sorted(self.coords, key=lambda p: (self.coords[p][0] - at[0]) ** 2
                      + (self.coords[p][1] - at[1]) ** 2)[:8]
        by_sea = [(sailing_days(at, self.coords[p]), p) for p in near]
        by_sea = [(d, p) for d, p in by_sea if d is not None]
        return min(by_sea)[1] if by_sea else (near[0] if near else None)

    def _runner_for(self, leg):
        """The steps this leg is made of, or None if nothing here knows the kind.

        Saying so beats inventing a work order for a leg nobody designed.
        """
        p = leg.params
        if leg.kind == "gather":
            # THE SHELF IS THE AUTHORITY, NOT THE PLAN. Once the fleet is standing in a
            # market, which port the KB thinks sources a material stops mattering — the
            # goods are right there on the page (user, 2026-08-29). So the leg carries the
            # WHOLE outstanding list and buys whatever of it this market has.
            #
            # `assign_purchases` pins each material to the FIRST port of the planned route
            # that sources it, which was sound while `run_mission` walked that route in
            # order. This runner re-decides the next leg from where the fleet actually is,
            # so the moment the itinerary diverges the assignment describes a journey that
            # never happened — a stored conclusion (Guiding Principle #2).
            #
            # Live 2026-08-29: Iron was pinned to Amsterdam because Amsterdam led the route.
            # A misread port sent the fleet to Tripoli first, and when it reached Barcelona —
            # a known Iron source, with Iron on the shelf — it bought only the Matchlock Gun
            # it had been assigned and left the Iron behind.
            wanted = self._everything_still_wanted()
            if p.get("only_sells"):
                # A PORT CALLED AT TO SELL (`brain.voyage_planner`): the trim after the gathers does it.
                return (self._from_the_last_village(p["port"])
                        or self._direct_if_supplied(p["port"], [_VoyageStep(p["port"])],
                                                    [self._voyage_to(p["port"])]))
            return [*(self._from_the_last_village(p["port"])
                      or self._direct_if_supplied(p["port"], [_VoyageStep(p["port"])],
                                                  [self._voyage_to(p["port"])])),
                    _RoomForGoods(None if p.get("fill") else sum(wanted.values()),
                                  self._goods_aboard()),
                    _OneGoalLeg(Hold(orders=wanted,
                                     fill=p.get("fill", False), until=p.get("until")))]
        if leg.kind == "sail_to_village":
            from brain.route_stops import days_to_a_harbour, is_village
            on = self._from_the_last_village(p["village"])
            if on is not None:                  # the barter is a leg of its own in a chain
                return on
            to_village = _VoyageStep(p["village"], kind="village",
                                     min_supply_days=self.min_supply_days)
            direct = [_VoyageStep(p["village"], kind="village",
                                  min_supply_days=self.min_supply_days)]
            if self._too_far(p["village"]):
                # A route ends at a village as well as at a port (user, 2026-12-25). The planner
                # keeps the days back to a harbour out of its last leg.
                to_village = [self._route_to(p["village"])]
            elif self._no_way_back(p["village"]):
                to_village = [_VoyageStep(self._port_by(p["village"])), to_village]
            else:
                to_village = [to_village]
            usual = to_village
            back = days_to_a_harbour(p["village"]) if is_village(p["village"]) else 0.0
            to_village = self._direct_if_supplied(p["village"], direct, to_village, back=back)
            if to_village is usual and self._from:
                if self.chain:                  # a restart in the harbour, the supplies aboard
                    to_village = [_DirectIfSupplied(self._carried(), direct,
                                                    [self._route_to(p["village"])], _steps=usual)]
                # The village has no harbour to sell supplies at. At Svear on 2026-12-30 the fleet came
                # with Trade's 1,621 aboard and 307 cookies found no room.
                aboard = self._goods_aboard()
                more = None if self.output is None else max(
                    0, round(self.output * _NEGOTIATED) - aboard)
                to_village = [_RoomForGoods(more, aboard, self._days_out_and_back(p["village"], back)),
                              *self._look_at_the_prices(), *to_village]
            if self.two_days or self.chain:
                return to_village               # the barter leg asks for both days itself
            return [*to_village, _OneGoalLeg(Barter(good=self.good, village=p["village"],
                                                    supply_days=self._kept_at_the_village()))]
        if leg.kind == "barter" and self.two_days:
            from brain import mission_progress
            from brain.two_day_barter import TwoDayBarter
            entered = (mission_progress.current() or {}).get("entered_at") or 0.0
            return [self._at_its_grade(TwoDayBarter(
                good=p.get("good", self.good), village=self.village, entered=entered,
                note=mission_progress.note, supply_days=self._kept_at_the_village(),
                needs_grade=self.chain.grade if self.chain else None, **self.two_days))]
        if leg.kind == "barter":
            return [self._at_its_grade(_OneGoalLeg(Barter(
                good=p.get("good", self.good), village=self.village,
                supply_days=self._kept_at_the_village(),
                most_rounds=self.chain.rounds if self.chain else None,
                leftovers=bool(self.chain and self.chain.leftovers),
                keep=self.chain.keep if self.chain else (),
                needs_grade=self.chain.grade if self.chain else None)))]
        if leg.kind == "sail_route":
            return [_VoyageStep(p["route"], kind="route"),
                    _OneGoalLeg(SellHold(everything=True))]
        if leg.kind == "sail_to_sell":
            before = [self._boom_still_on(p)] if p.get("boom") else []
            if self._from:
                return [*before, *self._way_home(self._from, p["sell_port"]), self._sale(p)]
            if self._too_far(p["sell_port"]):
                # From the village: a route is planned from a port, and the village has no
                # harbour to supply at, so its own port comes first.
                port = self._port_by(self.village)
                return [*before, _VoyageStep(port), *self._way_home(port, p["sell_port"]),
                        self._sale(p)]
            return [*before, _VoyageStep(p["sell_port"]), self._sale(p)]
        if leg.kind == "sell":
            return [_OneGoalLeg(SellHold(everything=True))]
        if leg.kind == "supply_verify":
            # "Can this leg be supplied at all? A port can; being adrift or in a building
            # cannot." That is what a successful hold read establishes — the fleet panel
            # opens at a port and at sea, and the dispatcher routes out of a building to
            # reach it. The days aboard ride along on the same reading, and the village leg
            # weighs them against its own floor.
            return [_OneGoalLeg(ReadHold())]

        if leg.kind == "sell_surplus":
            # CLEARING AND TRIMMING ARE TWO JOBS, and `trim_before_gather` asks for both:
            # `params={"good": ..., "keep_qty": ..., "clear": True}`. This branched on
            # `clear` and returned, dropping `keep_qty` on the floor — so the node its own
            # comment describes as "clear the non-materials AND trim the materials to plan
            # before buying anything" only ever did the first half.
            #
            # They are not interchangeable. `FreeHold` protects everything in `self.keep`,
            # which is exactly the barter's materials — so a clear cannot touch a MATERIAL
            # surplus by construction. Live 2026-09-07 the hold reached San Village carrying
            # 2,876 Pig against a plan of 1,505; `trim_before_gather` had run, sold nothing,
            # and reported done. 1,812 of that Pig came home unused.
            #
            # Clear first: it disposes of whole goods and shortens the grid the trim then
            # has to read.
            keep_qty = p.get("keep_qty") or {}
            steps = []
            if p.get("clear"):
                steps.append(_OneGoalLeg(FreeHold(keep=tuple(self.keep))))
            if keep_qty:
                steps.append(_OneGoalLeg(TrimHold(keep_qty=dict(keep_qty))))
            return steps or None
        return None
