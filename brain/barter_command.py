"""The `barter` command — one typed line drives a whole barter mission.

    barter Box of Nutmeg at Melanesian Village, then take the route jakarta to london
    barter Camas at Apache Village, and sail to Edinburgh
    barter Pulque at Apache Village

Grammar:  barter <good> at <village>[ over two days][, then take the route <name> | and sail to <port>]
(`then`/`and` are interchangeable and the comma is optional.)

Flow (docs/barter_command_flow.md):

    parse → CHECK the village REMOTELY from port → PLAN (capacity + supply aware)
          → GATHER → supply-verify → sail → BARTER → route/sail tail → SELL

The CHECK runs BEFORE the graph is built, not as a node inside it: every downstream
node is parameterised by what it returns (how many rounds are left today, this 6-hour
window's material quantities, which ports sell them), so it cannot be scheduled
alongside the work it configures.  It is also what makes an unknown village work with
no manual KB entry — the check writes the invariants back on first read.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Optional

from loguru import logger

from brain import mission_progress
from brain.activities.bootstrap import establish_position
from brain.supply_planner import (MIN_SUPPLY_DAYS, VILLAGE_LEG_RESERVE_DAYS,
                                  village_reserve_days)

# barter <good> at <village> [ [,] over two days ] [ [,] (then|and) (take the route <name> | sail to <port>) ]
#                                                   [ and sell at the bazaar | boom ]
#                            [ [,] (carrying|with) <N> days of supply ]
#                            [ [,] spending up to <N> blue gems on gifts ]
_COMMAND_RE = re.compile(
    r"^\s*barter\s+(?P<good>.+?)\s+at\s+(?P<village>.+?)"
    r"(?P<two>\s*,?\s+(?:over|across|for)\s+(?:two|2)\s+days)?"
    r"(?:\s*,?\s*(?:then|and)\s+(?:"
    r"take\s+the\s+route\s+(?P<route>.+?)"
    r"|sail(?:\s+(?:back\s+)?to)\s+(?P<port>.+?)"
    r"(?P<nosell>\s*(?:,?\s*(?:but|and)\s+)?(?:do\s+not|don't|without)\s+sell(?:ing)?(?:\s+it)?)?"
    r"(?:\s*,?\s*(?:and\s+)?sell(?:\s+(?:it|them))?\s+(?:at|in|during)\s+(?:the|its)\s+"
    r"(?P<event>bazaar|boom))?"
    r"))?"
    r"(?:\s*,?\s*(?:carrying|with)\s+(?P<supply>\d+(?:\.\d+)?)\s*days?(?:'s|')?\s+(?:of\s+)?"
    r"suppl(?:y|ies))?"
    r"(?:\s*,?\s*(?:and\s+)?spending\s+(?:up\s+to|at\s+most)\s+(?P<gems>\d[\d,]*)\s+blue\s+gems?"
    r"(?:\s+on\s+gifts?)?)?"
    r"\s*[.!]?\s*$",
    re.IGNORECASE,
)


@dataclass
class BarterCommand:
    good: str
    village: str
    tail_kind: str = "none"       # 'route' | 'sail' | 'sail_only' | 'none'
    #                               'sail_only' = go there and STOP. The hold is the point:
    #                               a mission can exist to MOVE goods, not to turn them into
    #                               ducats, and selling at the wrong port is not undoable.
    tail_value: Optional[str] = None
    # The days of supply the fleet carries (user, 2026-12-18): a leg longer than this is sailed
    # by a route the game resupplies on, planned once and kept. None sails every leg straight, and
    # they are then calculated (`_days_kept`). Never under `MIN_SUPPLY_DAYS`.
    supply_days: Optional[float] = None
    # "...and sell at the bazaar" (user, 2026-12-27): wait in the port for it, and never sell at
    # the ordinary price. See `brain.bazaar_runner`.
    bazaar: bool = False
    # "...and sell at the boom": look again that it is on before the last voyage, and sell only at a
    # boom's price. See `brain.boom_runner`.
    boom: bool = False
    # "...over two days" (user, 2026-12-29): today's rounds, the daily reset, then the new day's. See
    # `brain.two_day_barter`.
    two_days: bool = False
    # "...spending up to 500 blue gems on gifts": the most a barter in stages may spend, in all, to
    # raise a village's amity to what a good takes. 0: Friendship Tokens only.
    gift_gems: int = 0

    def describe(self) -> str:
        tail = {"route": f", then take the route {self.tail_value}",
                "sail": f", and sail to {self.tail_value}"
                        + (" and sell at the bazaar" if self.bazaar else "")
                        + (" and sell at the boom" if self.boom else ""),
                "sail_only": f", and sail to {self.tail_value} without selling",
                }.get(self.tail_kind, "")
        supply = f", carrying {self.supply_days:g} days of supply" if self.supply_days else ""
        days = " over two days" if self.two_days else ""
        gems = f", spending up to {self.gift_gems:,} blue gems on gifts" if self.gift_gems else ""
        return f"barter {self.good} at {self.village}{days}{tail}{supply}{gems}"


def parse_barter_command(text: str) -> Optional[BarterCommand]:
    """Parse a barter command line, or None if it isn't one.

    Names are taken verbatim (minus surrounding punctuation) — village and port
    matching is the navigator's job, and it is already fuzzy."""
    m = _COMMAND_RE.match(text or "")
    if not m:
        return None
    good = _clean(m.group("good"))
    village = _clean(m.group("village"))
    if not good or not village:
        return None
    supply = max(MIN_SUPPLY_DAYS, float(m.group("supply"))) if m.group("supply") else None
    two = bool(m.group("two"))
    gems = int((m.group("gems") or "0").replace(",", ""))
    if m.group("route"):
        return BarterCommand(good, village, "route", _clean(m.group("route")), supply,
                             two_days=two, gift_gems=gems)
    if m.group("port"):
        # "...and sail to Port Said but do not sell it" — the qualifier is what separates a
        # DELIVERY from a sale, and the two are not recoverable from each other.
        kind = "sail_only" if m.group("nosell") else "sail"
        return BarterCommand(good, village, kind, _clean(m.group("port")), supply,
                             bazaar=(m.group("event") or "").lower() == "bazaar",
                             boom=(m.group("event") or "").lower() == "boom", two_days=two,
                             gift_gems=gems)
    return BarterCommand(good, village, supply_days=supply, two_days=two, gift_gems=gems)


def _clean(s: Optional[str]) -> str:
    return " ".join((s or "").strip(" \t,.;:").split())


# ── Live driver ───────────────────────────────────────────────────────────────

def _last_known_hold(max_age_s: float = 3600.0):
    """The hold as last SEEN at a market, if recent enough — else None.

    The hold can only be read at a market, but it does not stop being true once the fleet
    sails. Live 2026-08-22 a mission carrying three rounds' materials planned zero rounds
    because the clear step reported "not at a port — cannot sell surplus here" and the
    planner then priced every round as if the hold were empty.

    Bounded by age and dropped outright whenever the bot buys, sells or barters, because a
    hold the bot has since changed is worse than no hold at all.
    """
    from memory.observed_facts import recall
    seen = recall("hold", max_age_s=max_age_s)
    if seen is None:
        return None
    hold, age = seen
    logger.info(f"[barter_command] hold not readable here — using the last sighting "
                f"{hold} from {age:.0f}s ago")
    return hold


def _complete_materials_from_kb(trade, good: str, village: str = "") -> None:
    """Add materials the KB knows and this read did not return, at their last-known ratio.

    Mutates `trade`. Loud on purpose: a filled ratio is a guess where every other number came
    off the screen, and the log is the only place that distinction survives.
    """
    try:
        from memory.barter_kb import load_recipe
        known = load_recipe(good)
    except Exception as exc:
        logger.debug(f"[barter_command] could not load the KB recipe for {good!r}: {exc}")
        return
    if not known or not getattr(known, "inputs", None):
        return

    have = {(m or "").strip().lower() for m in (getattr(trade, "materials", {}) or {})}
    for inp in known.inputs:
        name = (inp.material or "").strip()
        if not name or name.lower() in have:
            continue
        trade.materials[name] = int(inp.ratio)
        logger.warning(
            f"[barter_command] {good!r} at {village or 'this village'}: the read did not "
            f"return {name!r}, which the KB knows is required. Planning with its last-known "
            f"ratio {inp.ratio} — A GUESS, where every other quantity was read from the "
            "screen. Without it the fleet would arrive unable to barter at all.")


def _recipe_is_partial(trade, good: str) -> bool:
    """True when the cached recipe names fewer materials than the KB knows for `good`.

    Materials are invariant, so fewer can only mean the read that produced the cache scrolled
    short of the whole list. Compared by NAME — the quantities are volatile and re-roll every
    few hours, but which materials a recipe takes does not.
    """
    try:
        from memory.barter_kb import load_recipe
        known = load_recipe(good)
    except Exception as exc:
        logger.debug(f"[barter_command] could not load the KB recipe for {good!r}: {exc}")
        return False
    if not known or not getattr(known, "inputs", None):
        return False
    known_names = {(i.material or "").strip().lower() for i in known.inputs}
    cached_names = {(m or "").strip().lower() for m in (getattr(trade, "materials", {}) or {})}
    missing = known_names - cached_names
    if missing:
        logger.warning(f"[barter_command] cached recipe for {good!r} is missing "
                       f"{sorted(missing)} — the KB knows {sorted(known_names)}")
    return bool(missing)


def _cached_trade(prog: Optional[dict]):
    """The recipe recorded when this task started, or None if there is none.

    Re-reading it every run is what dragged the fleet back to the world map. The snapshot
    can go stale — the window re-rolls roughly every six hours — and that is accepted: a
    stale ratio yields less output, while a re-check risks the position we already hold.
    """
    recipe = (prog or {}).get("recipe")
    if not isinstance(recipe, dict) or not recipe.get("materials"):
        return None
    return SimpleNamespace(good=recipe.get("good"), obtain=int(recipe.get("obtain") or 0),
                           materials=dict(recipe["materials"]))


def _depart_village_to_sea(max_backs: int = 4) -> bool:
    """Back out of a village until the world map can be opened. True when it can.

    A village is a PLACE, so leaving it is never done to satisfy a state test — but the tail
    genuinely requires it, and that is the task's call to make (see
    docs/one_loop_task_drives_state.md, "the state machine owns the HOW, the task owns the
    WHETHER"). This is still the task making it; what changed is that the decision now
    travels as a WORK ORDER instead of running its own loop.

    It was a `for attempt in range(max_backs)` that captured a screen, ran `where_am_i`,
    decided, and pressed — the shape Guiding Principle #5 removes. Every part has an owner:
    the perceiving is the dispatcher's and arrives as `state`; the pressing is one Back per
    tick from `to_intent`; and the screens that end by FINISHING rather than by Back (the
    idle lock, `loading`) are the clearing activities' business, which is where they belonged
    all along — `finish_current_activity()` was firing on ordinary villages and skipping the
    Back it was standing in for, which is why
    `test_it_backs_out_until_it_reaches_the_sea` counted one press where two were due.
    """
    from brain.barter_runner import HAVE_CLEAR, NEED_CLEAR, BarterTaskRunner
    from brain.run_goal import run_task

    runner = run_task(BarterTaskRunner(village="", good="", status=NEED_CLEAR),
                      max_ticks=max_backs * 2)
    if runner.status != HAVE_CLEAR:
        logger.warning(f"[barter_command] could not reach the sea from the village — "
                       f"{runner.reason or 'the tail cannot open the world map from here'}")
        return False
    return True



# ── over two days (`brain.two_day_barter`) ────────────────────────────────────

def _check_two_days(cmd, trade, rounds_left: int, rounds_a_day: int, free_space: int,
                    cushion: float, here: Optional[str], aboard: Optional[dict],
                    read_schedule: bool) -> tuple:
    """(times, plan for both days). Asked before anything is bought; `times.verdict` says whether the
    two-day plan holds. The schedule is read only when the arrival is right and `read_schedule`."""
    from datetime import datetime, timezone

    from brain import two_day_barter as td
    from brain.barter_mission_live import catalogue_coords, plan_barter_task
    from brain.barter_quantity import plan_two_days
    from brain.boom_catch import _way
    from brain.boom_watch import sailing_time
    from brain.sea_distance import port_position, village_position
    from memory.barter_kb import load_recipe
    from memory.places import fold_name

    plan = plan_two_days(trade.obtain, trade.materials, rounds_left, rounds_a_day, free_space,
                         materials_on_hand=aboard, cushion=cushion)

    def takes(*places):
        way = _way(*places)
        return None if way is None else sailing_time(*way)

    trip, recipe = None, load_recipe(cmd.good)
    if here and recipe is not None:
        coords = catalogue_coords()
        route = plan_barter_task(recipe, cmd.village, cmd.tail_value or "", plan.rounds, coords,
                                 coords.get(fold_name(here).title()), needs=plan.total_needs,
                                 output_per_round=trade.obtain, already_held=aboard).gather_route
        trip = takes(port_position(here), *map(port_position, route), village_position(cmd.village))
    times = td.check_arrival(datetime.now(timezone.utc), trip)
    if times.verdict == td.GO and cmd.bazaar and read_schedule:
        from brain.barter_runner import NEED_SCHEDULE, BarterTaskRunner
        from brain.run_goal import run_task
        read = run_task(BarterTaskRunner(village=cmd.village, good=cmd.good, status=NEED_SCHEDULE))
        if read.reason:
            logger.warning(f"[barter_command] the event schedule was not read: {read.reason}")
        times = td.check_bazaar(times, read.events, cmd.tail_value,
                                takes(village_position(cmd.village), port_position(cmd.tail_value)),
                                rounds_a_day)
    return times, plan


def _two_days_record(cmd, times, rounds_a_day: int) -> dict:
    """What the barter leg needs of the plan, kept with the mission so a restart has it too."""
    from brain import two_day_barter as td
    from brain.boom_catch import _way
    from brain.boom_watch import sailing_time
    from brain.sea_distance import port_position, village_position

    latest = None
    if times.bazaar_ends is not None:
        sail = sailing_time(*_way(village_position(cmd.village), port_position(cmd.tail_value)))
        latest = td.leave_by(times.bazaar_ends, sail).timestamp()
    return {"reset": times.reset.timestamp(), "leave_by": latest, "rounds_a_day": rounds_a_day,
            "bazaar_ends": times.bazaar_ends.timestamp() if times.bazaar_ends else None}


def _where_from(from_port: Optional[str], here: Optional[dict]) -> Optional[str]:
    """The port the trip is measured from: given, read at the start, or the last one seen."""
    if from_port:
        return from_port
    if (here or {}).get("port"):
        return here["port"]
    if (here or {}).get("state") in ("sea", "sea_cinematic"):
        return None                         # the last port is where the voyage began, not where we are
    from memory.observed_facts import recall
    seen = recall("settlement", max_age_s=86400.0)
    return seen[0] if seen else None


def _resume_two_days(cmd, prog: dict) -> dict:
    """The barter leg and what follows it, with everything before it settled. `TwoDayBarter` works
    out from the clock and the last entry which of the two days it is, and sails there if need be."""
    from brain.barter_mission_live import catalogue_coords
    from brain.mission import Opportunity, build_barter_graph

    trade = _cached_trade(prog)
    opp = Opportunity(kind="seasonal_barter", good=cmd.good,
                      sell_port=(cmd.tail_value if cmd.tail_kind == "sail" else "") or "",
                      village=cmd.village, rounds=int(prog.get("rounds") or 0), recipe=None)
    graph = build_barter_graph(opp, SimpleNamespace(purchases={}, needs={}), tail=_tail_of(cmd))
    for t in graph:
        if t.id == "barter":
            break
        t.done = True
    return _walk(cmd, graph, catalogue_coords(), trade.materials if trade else {})


def _resume_tail_as_a_mission(cmd, prog: dict) -> dict:
    """The sale leg alone, walked by the dispatcher like the rest of a mission."""
    from brain.barter_mission_live import catalogue_coords
    from brain.mission import SubTask
    from brain.mission_runner import DONE, MissionRunner
    from brain.run_goal import run_task
    from brain.canals import voyage_days

    trade = _cached_trade(prog)
    leg = SubTask(id="sail_to_sell", kind="sail_to_sell", location=cmd.tail_value or "",
                  params={"sell_port": cmd.tail_value, "good": cmd.good, "bazaar": cmd.bazaar,
                          "boom": cmd.boom})
    mission = MissionRunner(subtasks=[leg], coords=catalogue_coords(), good=cmd.good,
                            village=cmd.village,
                            keep=("Water", "Food", *sorted((trade.materials if trade else {}))),
                            min_supply_days=_village_leg_floor(cmd),
                            days_fn=voyage_days, supply_days=cmd.supply_days,
                            village_days=_village_days(cmd))
    # It starts where the barter left it: at the village, just put to sea. Not knowing that, it
    # waited at sea for a port name to read, and none ever came (live 2026-12-18, Tucano).
    mission._last_world = "village"
    runner = run_task(mission, max_ticks=_MISSION_MAX_TICKS)
    ok = runner.status == DONE
    if ok:
        mission_progress.finish()
    return {"ok": ok, "step": "mission", "command": cmd,
            "reason": "sold at " + str(cmd.tail_value) if ok else runner.where_it_stopped()}


def _resume_tail(cmd, prog: dict) -> dict:
    """Run the TAIL phase: take the route (or sail to the sell port), then sell.

    Reached when the barter already succeeded. Re-running the barter here would spend
    another of the day's limited rounds on materials that are no longer aboard, so the
    phase record is what stops it.
    """
    from brain.barter_mission_live import make_live_executors
    from brain.mission import SubTask

    ex = make_live_executors()

    # LEAVE THE VILLAGE FIRST. The tail needs the world map, and a village has no world-map
    # control — the fleet must be at sea before the Route tab can be reached (user,
    # 2026-08-23). `open_world_map` now refuses from a village rather than tapping the
    # calibrated port globe into whatever sits at that coordinate, so without a deliberate
    # departure the tail simply cannot start.
    _depart_village_to_sea()

    # A VOYAGE THE SUPPLIES CANNOT MAKE IS THE MISSION'S, resumed or not (2026-12-18). The
    # executor below sails straight there; from the Gulf to Edinburgh that is far past the 12
    # days aboard, and it ignores the route the first run kept for the leg. The mission runner
    # measures the leg, sails the kept route, and sells.
    if cmd.tail_kind == "sail":
        return _resume_tail_as_a_mission(cmd, prog)

    if cmd.tail_kind == "route":
        leg = ex["sail_route"](SubTask(id="sail_route", kind="sail_route",
                                       location=cmd.tail_value or "",
                                       params={"route": cmd.tail_value}))
    elif cmd.tail_kind in ("sail", "sail_only"):
        leg = ex["sail_to_sell"](SubTask(id="sail_to_sell", kind="sail_to_sell",
                                         location=cmd.tail_value or "",
                                         params={"sell_port": cmd.tail_value}))
    else:
        leg = {"ok": True, "reason": "no tail requested"}
    if not leg.get("ok"):
        return {"ok": False, "step": "tail", "command": cmd,
                "reason": leg.get("reason", "could not run the tail leg")}

    # `sail_only` IS THE WHOLE TAIL. "sail to Port Said but do not sell it" asks for the
    # voyage and nothing after it, so selling here would do the one thing the command ruled
    # out — and the hold is the deliverable.
    if cmd.tail_kind == "sail_only":
        mission_progress.finish()
        return {"ok": True, "step": "mission", "command": cmd,
                "reason": f"sailed to {cmd.tail_value or 'the destination'} — the goods "
                          "stay in the hold, as asked"}

    res = ex["sell"](SubTask(id="sell", kind="sell", location=cmd.tail_value or "",
                             params={"sell_port": cmd.tail_value, "good": cmd.good}))
    if res.get("ok"):
        mission_progress.finish()
    return {"ok": bool(res.get("ok")), "step": "mission", "command": cmd, "sell": res,
            "reason": res.get("reason", "")}


def _try_barter_here(cmd, position: dict = None) -> Optional[dict]:
    """Already at the village? Then read the ratio off the PANEL and barter. No world map.

    ENTRY BY PERCEPTION, not by rote. A task is a set of steps with preconditions, not a
    fixed sequence to replay from the top: the bot perceives, works out which steps are
    already satisfied, and joins at the first one that is not (user, 2026-08-23).

    Here that matters concretely. A recipe's MATERIALS are fixed knowledge — Box of Nutmeg at
    Melanesian Village always takes Ebony, Coral and Textiles — and the only volatile part is
    the RATIO, which the barter panel shows directly. Standing in the village, the bot can tap
    Barter, tap the good, and read it. The remote check exists to read a village the fleet has
    NOT sailed to; using it here means opening the world map, and a village has no world-map
    control — so the fleet must leave the very place it needs to be. Live 2026-08-23:

        [open_world_map] the fleet is AT 'village' — cannot open the world map from here
        FAILED at step check: could not open the world map

    Returns a mission result when the barter was done here, or None to fall through to the
    ordinary check-and-plan path.
    """
    from brain.barter_runner import HAVE_PANEL, NEED_PANEL, BarterTaskRunner
    from brain.run_goal import run_task

    at_village, why = _at_a_village(position)
    if not at_village:
        logger.info(f"[barter_command] not at the village ({why}) — planning the trip")
        return None

    logger.info(f"[barter_command] at the village ({why}) — reading the ratio from the "
                "panel instead of opening the world map")
    # ASKED FOR, NOT DONE HERE (Guiding Principle #7). This opened the panel, selected the
    # good and read it back — three UI steps in the task runner. They were invisible to the
    # layering guard because they arrived through `barter_mission_live`, a task module that
    # imported thirteen UI modules on this one's behalf; one hop was enough to hide them.
    probe = run_task(BarterTaskRunner(village=cmd.village, good=cmd.good, status=NEED_PANEL),
                     max_ticks=12)
    if probe.status != HAVE_PANEL:
        logger.info(f"[barter_command] the panel did not answer here ({probe.reason}) — "
                    "falling back to the check-and-plan path")
        return None

    state = probe.panel
    if state is None or state.rounds_remaining < 1:
        short = getattr(state, "shortfall", None) if state else None
        logger.info(f"[barter_command] the hold funds no full round here "
                    f"(short {short}) — falling back to the check-and-plan path")
        return None

    two_days = None
    if cmd.two_days:
        from datetime import datetime, timedelta, timezone

        from brain import two_day_barter as td
        from brain.barter_quantity import MAX_DAILY_BARTER_ROUNDS
        times = td.check_arrival(datetime.now(timezone.utc), timedelta(0))
        logger.info(f"[barter_command] two days: {times.why}")
        if times.verdict == td.STOP:
            return {"ok": False, "step": "two-days", "command": cmd, "reason": times.why}
        if cmd.bazaar:
            logger.warning("[barter_command] the event schedule cannot be read from a village: the "
                           "fleet plays the new day's rounds without a time to leave by")
        two_days = _two_days_record(cmd, times, MAX_DAILY_BARTER_ROUNDS)

    logger.info(f"[barter_command] the panel funds {state.rounds_remaining} round(s) — "
                "skipping the check and the plan, bartering now")
    mission_progress.start(cmd.village, cmd.good, state.rounds_remaining)
    mission_progress.advance("gathering")
    mission_progress.advance("bartering")
    if two_days is not None:
        mission_progress.note(two_days=two_days)
        return _resume_two_days(cmd, {"rounds": state.rounds_remaining,
                                      "recipe": {"good": cmd.good,
                                                 "materials": dict(state.materials or {})}})
    return _resume_at_village(cmd, {"rounds": state.rounds_remaining})


def _at_a_village(position: dict = None) -> tuple:
    """(are we at a village?, why). Includes the village's SUB-SCREENS, not just its landing.

    `state == "village"` alone is too narrow. Live 2026-08-23 a run began with the BARTER
    sub-menu still open from the previous run; the classifier's first verdict was 'building'
    (corrected afterwards to 'village'), the narrow test failed, and the fleet sailed away
    from the village it was standing in — for the second time that day.

    INTERPRETED, NOT RE-OBSERVED (Guiding Principle #7). This used to capture a screen, sweep
    for blockers, capture again, run `where_am_i`, and then run OmniParser a second time to
    read the left menu — five perception calls to answer a question about a screen that had
    already been perceived. The sweep is the dispatcher's `unblock` and the perceiving is the
    dispatcher's; what belongs here is only the reading of the evidence.

    THE EVIDENCE IS STILL PLURAL, which is the part that mattered. The left menu was decisive
    because it is INDEPENDENT of the classifier that got it wrong — and `sub_menu` and
    `scene_type` are two more independent reads, carried through from the same observation.
    Any one of them naming a village is enough; the classifier alone was what was too narrow.

    And the left-menu read is not lost by removing it from here: `brain/perceive.py` runs the
    SAME `{barter, gifting}` check inside `_classify_nav_state` now. This copy was written
    when the classifier did not, and it has been re-deriving a signal already folded into the
    verdict it was second-guessing.
    """
    # ESTABLISHED ONCE, NOT PER CALLER. `run_barter_command` has just bootstrapped — three
    # perceives and a full clearing pass — and this used to do the whole thing again seconds
    # later, on a screen nothing had touched. Live 2026-08-30 that was 9 captures and 84
    # seconds before the first tap, with "position established: 'village'" logged twice.
    #
    # A caller that already knows passes it; one that does not still asks.
    if position is None:
        from brain.activities.bootstrap import establish_position
        position = establish_position()
        if not position.get("ok"):
            return False, position.get("reason") or "position could not be established"

    state = position.get("state")
    sub_menu = (position.get("sub_menu") or "").lower()
    scene = (position.get("scene_type") or "").lower()

    if state in _VILLAGE_STATES:
        return True, f"state is {state!r}"
    if sub_menu in _VILLAGE_SUB_MENUS:
        return True, f"state is {state!r} but the {sub_menu!r} sub-menu is a village's"
    if scene == "village":
        return True, f"state is {state!r} but the scene reads as a village"
    return False, f"state is {state!r}, sub_menu={sub_menu or None}, scene={scene or None}"


# The states and sub-screens that ARE a village. Kept beside VillageActivity.SERVES, which
# is the same fact for the dispatcher; they are asserted equal in the tests so the two cannot
# drift apart the way two lists of where the market works once did.
_VILLAGE_STATES = ("village", "sub_menu:barter")
_VILLAGE_SUB_MENUS = ("barter", "gifting")


# Each pass must commit something or the loop stops; this only bounds a pathological
# case where the panel keeps claiming rounds that never commit.
_MAX_BARTER_PASSES = 4


def _resume_at_village(cmd, prog: dict, position: dict = None) -> dict:
    """Run the BARTER phase: get to the village, then barter. Nothing else.

    No village check and no cargo check — both questions were closed by the phases before
    this one. The materials are aboard or they are not, and nothing readable from the water
    or the village changes that now.

    Sails only when the fleet is NOT already at a village — `drive_sail_to` is emphatically
    not a no-op there (see the comment below).
    """
    from brain.barter_mission_live import make_live_executors
    from brain.mission import SubTask

    # OPT-IN: let the ONE loop drive this phase instead of the direct calls below. Flagged
    # because the loop is unproven against real screens and this mission finally works
    # end to end — see docs/one_loop_task_drives_state.md. UWO_TASK_LOOP=1 to try it.
    from brain import barter_task
    if barter_task.enabled():
        res = barter_task.run_barter_phase(cmd.village, cmd.good,
                                           int(prog.get("rounds") or 0))
        if res.get("ok"):
            mission_progress.finish()
        return {"ok": bool(res.get("ok")), "step": "mission", "command": cmd,
                "barter": res, "reason": res.get("reason", "")}

    ex = make_live_executors()

    # ALREADY THERE? Then do not sail. `drive_sail_to` is NOT a no-op at a village: its INIT
    # phase sees `state='village'` with `port=None` — a village's name cannot be read from
    # its interior — assumes it is in the wrong place, and presses Back to exit to sea.
    # Live 2026-08-23 that took the fleet OUT of Melanesian Village and set it searching the
    # world map for the village it had been standing in.
    #
    # Being in a village while the mission is in its BARTERING phase is the evidence that
    # matters: the phase is only reached by sailing here. This mirrors what the task-loop
    # path already does (brain/barter_task.BarterPhaseTask.next_step).
    at_village, why = _at_a_village(position)
    logger.info(f"[barter_command] perceived before deciding: at_village={at_village} ({why})")

    if not at_village:
        logger.info(f"[barter_command] not at a village ({why}) — sailing to {cmd.village}")
        sailed = ex["sail_to_village"](SubTask(id="sail_to_village", kind="sail_to_village",
                                               location=cmd.village,
                                               params={"village": cmd.village}))
        if not sailed.get("ok"):
            return {"ok": False, "step": "sail_to_village", "command": cmd,
                    "reason": sailed.get("reason", "could not reach the village")}
    else:
        logger.info(f"[barter_command] already at a village and the mission is bartering "
                    f"for {cmd.village} — not sailing anywhere")

    res = ex["barter"](SubTask(id="barter", kind="barter", location=cmd.village,
                               params={"rounds": int(prog.get("rounds") or 0),
                                       "good": cmd.good, "village": cmd.village}))
    if not res.get("ok"):
        return {"ok": False, "step": "mission", "command": cmd, "barter": res,
                "reason": res.get("reason", "")}

    # KEEP BARTERING WHILE THE MATERIALS LAST. One successful call is not the end of the
    # phase: the ratio moves with amity tiers and the stock refresh, so more rounds can be
    # fundable after a batch that the plan never anticipated. Bounded, because each pass must
    # make progress or stop.
    for _ in range(_MAX_BARTER_PASSES):
        if not res.get("more_rounds_fundable"):
            break
        logger.info(f"[barter_command] {res['more_rounds_fundable']} more round(s) fundable "
                    "— bartering again before the tail")
        again = ex["barter"](SubTask(id="barter", kind="barter", location=cmd.village,
                                     params={"rounds": int(res["more_rounds_fundable"]),
                                             "good": cmd.good, "village": cmd.village}))
        if not again.get("ok") or not again.get("committed"):
            logger.info("[barter_command] no further round committed — done bartering")
            break
        res = again

    # THE TAIL IS PART OF THE TASK. `barter <good> at <village>, then take the route <name>`
    # is one job, and the barter node has just advanced the phase to `sailing_route`.
    # Finishing here would drop the route and the sale on the floor — live 2026-08-23 the
    # resume path did exactly that.
    if cmd.tail_kind in ("route", "sail", "sail_only"):
        logger.info(f"[barter_command] bartered — now the tail: {cmd.tail_kind} "
                    f"{cmd.tail_value!r}")
        tail = _resume_tail(cmd, prog)
        return {**tail, "barter": res}

    mission_progress.finish()
    return {"ok": True, "step": "mission", "command": cmd, "barter": res,
            "reason": res.get("reason", "")}

def run_barter_command(text: str, *, cargo_capacity: Optional[int] = None,
                       cargo_used: Optional[int] = None, dry_run: bool = False,
                       cushion: Optional[float] = None,
                       clear_surplus: bool = False,
                       from_port: Optional[str] = None,
                       allow_low_stock: bool = False, worth=None) -> dict:
    """Parse → remote check → plan → run the mission.  Returns a structured result;
    every early exit says exactly which step could not be completed.

    `cargo_capacity` / `cargo_used` override the live fleet read (useful when the main
    menu can't be read, or to plan against a hypothetical hold).  `cushion` overrides
    `cushion_for(grade)`, the hedge against the check going stale under the mission (6-hour
    re-roll, or an amity tier crossing mid-barter; none at Friendly); 0.0 plans on the snapshot exactly.
    `dry_run` stops after the plan — it still performs the remote check, because the plan
    has no meaning without this window's live quantities.  `worth(plan, task_plan)` is asked
    once, before anything is bought: the reason it returns ends the mission there."""
    from brain.barter_quantity import (cushion_for, free_space_for_barter,
                                       plan_barter_rounds)

    # ALREADY UNDER WAY? Then the gathering questions are settled and re-asking them is
    # what does the damage. Live 2026-08-22 a fleet standing IN Melanesian Village opened
    # the world map to run a REMOTE check on that same village, could not open the map from
    # a village, pressed Back three times, and ended up at sea — a voyage undone by a step
    # that had already been completed (user: "if it has started sailing to the village,
    # then no check for material anymore, just arrive and barter").
    cmd = parse_barter_command(text)
    if cmd is None:
        return {"ok": False, "step": "parse", "reason":
                f"could not parse {text!r} — expected: barter <good> at <village>"
                "[, then take the route <name> | and sail to <port>]"}
    logger.info(f"[barter_command] {cmd.describe()}")

    # WHERE ARE WE? — BEFORE ANY WORK ORDER IS ACCEPTED.
    #
    # A fresh run knows nothing: the phone may be locked, the daily news up, a perk banner
    # over the port name — and any of those makes sea and port indistinguishable. Taking the
    # order first means the preamble starts navigating on an unknown position, which is how
    # `open_world_map` came to be holding a lock screen on 2026-08-28: it waited for a
    # TransientActivity it reached zero times, then read "Season" out of an Investment Season
    # banner, called it a port name, and reported "Overworld confirmed".
    #
    # The dispatcher peels one layer per tick — lock, notice, unnameable chromed screen —
    # and stops at a state the task runner can be asked about. Nothing is guessed, and a
    # position that cannot be established is reported as unknown rather than invented.
    if not dry_run:
        here = establish_position()
        if not here.get("ok"):
            return {"ok": False, "step": "bootstrap", "command": cmd,
                    "reason": here.get("reason", "position could not be established")}
        logger.info(f"[barter_command] starting from {here.get('port') or here.get('state')}")

    from brain.barter_chain_command import run_chain, takes_over
    if takes_over(cmd, None if dry_run else here):      # a material of it is bartered too
        return run_chain(cmd, here=None if dry_run else here, dry_run=dry_run, capacity=cargo_capacity,
                         from_port=from_port)
    if cmd.gift_gems:
        logger.warning("[barter_command] gifts are given only in a barter in stages; none here")

    if not dry_run:
        from brain.activities.route_planner import release_routes
        release_routes()                    # a chain that was given up holds no route slot
    prog = None if dry_run else mission_progress.current()
    if prog and (prog.get("village") or "").lower() != cmd.village.lower():
        prog = None                                   # a different village — not our mission

    if prog and mission_progress.at_least("sailing_route", village=cmd.village):
        logger.info(f"[barter_command] the barter is done for {cmd.village} "
                    f"({prog.get('age_s', 0):.0f}s ago) — resuming at the TAIL: take the "
                    "route and sell. The barter is not re-run.")
        return {**_resume_tail(cmd, prog), "resumed_from": prog.get("phase")}

    if prog and mission_progress.at_least("bartering", village=cmd.village):
        logger.info(f"[barter_command] already {prog.get('phase')} for {cmd.village} "
                    f"({prog.get('age_s', 0):.0f}s ago) — skipping the check and the plan, "
                    "arriving and bartering with what is aboard")
        if cmd.two_days and prog.get("two_days"):
            return {**_resume_two_days(cmd, prog), "resumed_from": prog.get("phase")}
        return {**_resume_at_village(cmd, prog, position=None if dry_run else here),
                "resumed_from": prog.get("phase")}

    # ENTRY BY PERCEPTION: if the fleet is already standing in the village, the ratio is on
    # the panel in front of it and the whole check-and-plan preamble is moot.
    if not dry_run and prog is None and worth is None:      # `worth` is asked before any trade
        done_here = _try_barter_here(cmd, position=None if dry_run else here)
        if done_here is not None:
            return {**done_here, "entered_at": "barter"}

    # ── CHECK: ONCE, when the task starts. ────────────────────────────────────
    # Thereafter the recipe recorded then is the recipe we use, even if the window has
    # re-rolled underneath us (user 2026-08-22: "we just use the originally recipe, even if
    # the time has changed and refreshed, it is ok, it just means we may get less"). Getting
    # less is a cost; re-checking costs a trip to the world map every run, and it is that
    # trip which sailed the fleet out of the village it had already reached.
    check = None
    trade = _cached_trade(prog)
    rounds_remaining = (prog or {}).get("rounds_remaining")
    # A CACHED RECIPE MISSING A MATERIAL THE KB KNOWS IS A PARTIAL READ, NOT A RECIPE.
    #
    # Materials are INVARIANT — a recipe does not lose an ingredient between runs — so if the
    # cache names fewer than the KB does, what was cached is a trade-list read that scrolled
    # short. `write_back_invariants` already protects the KB from this ("keeping known
    # material 'Matchlock Gun' that this read did not return"); nothing protected the PLAN.
    #
    # Live 2026-08-26: the cached recipe held {Iron, Candle} while the KB held {Iron, Candle,
    # Matchlock Gun}, and every run that day planned from it. The fleet would have reached
    # Svear with two of three materials and been unable to barter at all — after two voyages
    # to fetch them (user: "if the plan missed matchlock we need to replan, otherwise the
    # barter will not work").
    if trade is not None and _recipe_is_partial(trade, cmd.good):
        logger.warning("[barter_command] the cached recipe is missing a material the KB "
                       "knows — discarding it and re-checking the village")
        mission_progress.finish()
        prog, trade, rounds_remaining = None, None, None

    if trade is not None:
        logger.info(f"[barter_command] reusing the recipe from the start of this task "
                    f"({prog.get('age_s', 0):.0f}s ago): {cmd.good} {trade.obtain} ← "
                    f"{trade.materials} — not re-checking {cmd.village}")
    else:
        # THE RECIPE IS ASKED FOR, NOT FETCHED (Guiding Principle #7).
        #
        # This was `read_village_barter_remote(...)` — a task module reaching past the
        # dispatcher to drive the world map itself, with its own `for i in range(max_scrolls)`
        # inside. Now the passive runner returns a `RemoteCheck` work order, `run_task` turns
        # the crank, and `WorldMapActivity` does the reading one screen per tick. The partial
        # -read refusal moved with it: the activity will not certify a short list, and the
        # runner will not plan from one.
        from brain.barter_runner import FAILED as _TASK_FAILED, BarterTaskRunner
        from brain.run_goal import run_task

        runner = run_task(BarterTaskRunner(village=cmd.village, good=cmd.good))
        if runner.status == _TASK_FAILED or not runner.trades:
            return {"ok": False, "step": "check", "command": cmd,
                    "reason": runner.reason or f"could not read {cmd.village}"}
        # The runner IS the reading: it carries the trades and the day's rounds, and answers
        # `trade_for` / `rounds_remaining` exactly as `VillageCheck` did. Adapting it into a
        # `VillageCheck` would mean importing one from `actions` — the reach this change
        # exists to remove.
        check = runner
        trade = check.trade_for(cmd.good)
        if trade is None:
            return {"ok": False, "step": "check", "command": cmd,
                    "reason": f"{cmd.village} does not barter {cmd.good!r} — it offers "
                              f"{[t.good for t in check.trades]}"}
        # A FRESH READ CAN BE PARTIAL TOO. `_recipe_is_partial` guards the CACHED path; this
        # is the same condition arriving by the other route, and it was left open — live
        # 2026-08-27 the read reached the bottom of the list, still never returned Matchlock
        # Gun, and the plan was built from two of three materials anyway.
        #
        # The material list is INVARIANT, so a missing one is a reading failure and not a
        # recipe change. Completing it from the KB is what lets the mission proceed; refusing
        # would be safe and would also block every run until the read is fixed, and arriving
        # with two of three materials is the one outcome that guarantees no barter at all.
        #
        # The RATIO is filled from the KB too, and that is an estimate — ratios re-roll (Iron
        # went 102 -> 126 overnight). It only has to be close: the plan's numbers are a
        # guide, the panel decides each round, and the +15% cushion is sized for exactly this.
        _complete_materials_from_kb(trade, cmd.good, cmd.village)
        rounds_remaining = check.rounds_remaining
    # The grade the recipe was read at: pinned with it, so a resumed run plans the same amounts.
    grade = (getattr(check, "amity_grade", None) if check is not None
             else (prog.get("recipe") or {}).get("amity"))
    if cushion is None:
        cushion = cushion_for(grade)
    if rounds_remaining is None:
        return {"ok": False, "step": "check", "command": cmd,
                "reason": "Daily Barter Progress unreadable — cannot size the mission"}
    if rounds_remaining <= 0:
        return {"ok": False, "step": "check", "command": cmd,
                "reason": f"no barter rounds left at {cmd.village} today "
                          f"({check.barters_used}/{check.barters_total} used)"}

    # ── CLEAR SURPLUS (opt-in): free the hold BEFORE the cargo read, so the plan
    # sizes against real space rather than space we are about to make. ───────────
    cleared = None
    if clear_surplus and not dry_run:
        from brain.barter_mission_live import clear_surplus_at_current_port
        cleared = clear_surplus_at_current_port(cmd.good)
        if not cleared.get("ok"):
            return {"ok": False, "step": "clear-surplus", "command": cmd,
                    "reason": f"could not clear surplus: {cleared.get('reason')}"}
        logger.info(f"[barter_command] cleared surplus at {cleared.get('port')}: "
                    f"{cleared.get('reason')}")

    # ── PLAN: rounds bounded by the daily allowance and the free hold ────────
    capacity, used = cargo_capacity, cargo_used
    # THE HOLD IS NOT READ TO START A MISSION (user, 2026-08-29).
    #
    # Two numbers came back and the plan uses ONE of them: `free_space_for_barter(capacity,
    # 0)` passes the cargo as literal zero, deliberately — "what is already in the hold is
    # deliberately NOT subtracted" (user, 2026-08-27). And capacity is a property of the
    # SHIP, constant for the whole mission.
    #
    # So the opening move was a read of the ☰ for a constant. The ☰ lives on the overworlds,
    # and live 2026-08-29 a run started in a village died on tick 2 — "cannot open the main
    # menu from 'village' (no ☰ there)" — before touching the game. Reading the hold is no
    # more the village's work than sailing was.
    #
    # Remembered instead: the capacity is stamped whenever the hold IS read somewhere it can
    # be. Only a fleet never once read falls through to asking.
    if capacity is None:
        try:
            from memory.observed_facts import recall
            seen = recall("fleet_capacity", max_age_s=None)
            if seen is not None:
                capacity, _age = seen[0], seen[1]
                logger.info(f"[barter_command] capacity {capacity} — the ship, remembered; "
                            "not re-reading the hold to start")
        except Exception as exc:
            logger.debug(f"[barter_command] no remembered capacity: {exc}")
    used = 0 if used is None and capacity is not None else used
    if capacity is None or used is None:
        # THE HOLD IS ASKED FOR, NOT FETCHED (Guiding Principle #7).
        #
        # This was a sixty-line ladder: read the fleet; if it came back empty, sweep for
        # blockers and read again; if it STILL came back empty and the reason mentioned a
        # missing ☰, walk to the port overworld and read a third time. Every rung had an
        # owner already. The sweep is the dispatcher's `unblock`, which runs on every tick.
        # The walk is its routing — `ReadHold` from inside a building now yields an
        # EXIT_BUILDING intent, one Back per tick, instead of an FSM path executed inside a
        # single call. What is left is one read, done by the activity that owns the screen.
        from brain.barter_runner import (FAILED as _TASK_FAILED, NEED_HOLD,
                                         BarterTaskRunner)
        from brain.run_goal import run_task

        hold = run_task(BarterTaskRunner(village=cmd.village, good=cmd.good,
                                         status=NEED_HOLD))
        if hold.status != _TASK_FAILED:
            capacity = capacity if capacity is not None else hold.capacity
            used = used if used is not None else hold.used
        _hold_reason = hold.reason
    if capacity is None or used is None:
        # Assuming an empty hold would over-plan the gather; assuming a full one would
        # abandon a good mission.  Neither is a guess worth making (never act blind).
        missing = "capacity" if capacity is None else "current cargo"
        # SAY WHY, NOT JUST WHAT. "cargo capacity unreadable" describes the symptom and
        # points at the market reader; twice at Bordeaux the actual cause was a full-screen
        # arrival gate hiding the ☰ so the main menu never opened. An unreadable value means
        # the wrong screen, something covering it, or a read aimed at the wrong place
        # (user, 2026-08-24) — the layer above can only choose between those if it is told.
        # THE LAST OBSERVATION, NOT A NEW ONE. This called `perceive()` purely to name the
        # screen in the message below — a full OmniParser pass for a log line, from inside a
        # task module (Guiding Principle #7). It cost 90-120s per test and made this file look
        # like it hung. `last_seen()` returns what was already observed and captures nothing;
        # it also answers the more useful question, since a fresh pass would describe the
        # screen AFTER the failure rather than during it.
        try:
            from brain.perceive import last_seen
            _where = getattr(last_seen(), "location", None)
        except Exception:
            _where = None
        logger.error(f"[barter_command] fleet unreadable while the screen reads {_where!r} "
                     f"— {_hold_reason}")
        # `cleared_surplus` rides along even on this early exit — if cargo was sold, the
        # caller must be told, whatever step we stopped at.
        return {"ok": False, "step": "plan", "command": cmd, "cleared_surplus": cleared,
                "reason": f"cargo {missing} unreadable on screen {_where!r} — the main menu "
                          "never opened (a gate or popup may be covering it); pass "
                          "cargo_capacity=/cargo_used= to plan against known numbers"}
    # SIZE THE MISSION ON THE SHIP, NOT ON TODAY'S CLUTTER. The budget is capacity minus a
    # supply reserve; what is already in the hold is deliberately NOT subtracted. Trade
    # goods aboard are fungible with the mission — they get trimmed, exchanged away by the
    # barter itself, or dumped on overflow — so counting them as unavailable makes the hold
    # its own obstacle (user, 2026-08-27).
    #
    # Subtracting them was circular: a full hold shrank the plan, and the trim then sized
    # itself on that shrunken plan and sold material the mission needed. Live 2026-08-27 at
    # Barcelona a hold of 3,040/4,952 planned ONE round of seven available and set out to
    # trim Iron 2,099 → 102 and Candle 148 → 61, when five rounds fit and it should have
    # been keeping 506 of each. `plan_barter_rounds` still caps rounds by what the OUTPUT
    # needs, so space remains a real limit — just not a self-inflicted one.
    free_space = free_space_for_barter(capacity, 0, _days_kept(cmd))
    plan = plan_barter_rounds(trade.obtain, trade.materials, rounds_remaining, free_space,
                              materials_on_hand=((cleared or {}).get("owned")
                                                 or _last_known_hold()),
                              cushion=cushion)
    logger.info(f"[barter_command] plan: {plan.rounds} round(s) "
                f"(limited by {plan.limited_by}), buy {plan.total_needs} "
                f"(+{plan.cushion:.0%} amity/refresh cushion), "
                f"expect ~{plan.output_qty} {cmd.good}")
    summary = {"command": cmd, "check": check, "plan": plan, "cleared_surplus": cleared,
               "cargo_capacity": capacity, "cargo_used": used}
    if plan.rounds <= 0 and cleared is None and not dry_run and worth is None:
        # BLOCKED BY SPACE, and the hold has not been cleared yet. This is precisely the
        # condition surplus-clearing exists to resolve, so do it and re-plan once rather
        # than reporting a dead end.
        #
        # Without this the mission deadlocks: the hold is too full to plan any rounds, and
        # the `sell_surplus` node that would empty it lives INSIDE the graph that is only
        # built when rounds > 0. Live 2026-08-21: a run left the hold at 3823/4108 after an
        # over-buy, and every subsequent mission exited at "plan: 0 round(s)" without ever
        # selling anything — the capability was present twice over and reachable neither way.
        # What the mission WOULD need if the hold were free. Used as the trim target: an
        # over-bought material is surplus above this, and trimming it is the only thing that
        # frees space when the hold is entirely materials (which whole-good clearing keeps).
        ideal = plan_barter_rounds(trade.obtain, trade.materials, rounds_remaining,
                                   free_space_for_barter(capacity, 0, _days_kept(cmd)),
                                   cushion=cushion)
        trim_to = {m: q for m, q in (ideal.total_needs or {}).items() if q > 0}
        logger.info(f"[barter_command] no feasible rounds with {free_space} free — clearing "
                    f"surplus and trimming materials to {trim_to}, then re-planning")
        from brain.barter_mission_live import clear_surplus_at_current_port
        cleared = clear_surplus_at_current_port(cmd.good, trim_to=trim_to or None)
        if cleared.get("ok"):
            logger.info(f"[barter_command] cleared surplus at {cleared.get('port')}: "
                        f"{cleared.get('reason')}")
            # RE-MEASURE AFTER CLEARING — asked for, not fetched. Same `ReadHold` work
            # order as the first read; the numbers changed because the hold did.
            from brain.barter_runner import NEED_HOLD, BarterTaskRunner
            from brain.run_goal import run_task

            re_read = run_task(BarterTaskRunner(village=cmd.village, good=cmd.good,
                                                status=NEED_HOLD))
            used = re_read.used if re_read.used is not None else used
            capacity = re_read.capacity if re_read.capacity is not None else capacity
            free_space = free_space_for_barter(capacity, 0, _days_kept(cmd))
            plan = plan_barter_rounds(trade.obtain, trade.materials, rounds_remaining,
                                      free_space,
                                      materials_on_hand=(cleared.get("owned")
                                                         or _last_known_hold()),
                                      cushion=cushion)
            logger.info(f"[barter_command] re-plan after clearing: {plan.rounds} round(s), "
                        f"buy {plan.total_needs}, expect ~{plan.output_qty} {cmd.good}")
        else:
            logger.warning(f"[barter_command] surplus clear failed: {cleared.get('reason')}")
        summary = {**summary, "plan": plan, "cleared_surplus": cleared,
                   "cargo_capacity": capacity, "cargo_used": used}

    if plan.rounds <= 0:
        return {"ok": False, "step": "plan", **summary,
                "reason": f"no feasible rounds: free space {free_space} < "
                          f"{plan.reserved_per_round} reserved for one round "
                          f"({plan.peak_per_round} nominal +{plan.cushion:.0%} cushion)"}
    two_days = None
    if cmd.two_days:
        from brain import two_day_barter as td
        from brain.barter_quantity import rounds_today
        rounds_a_day = (rounds_today(0, check.barters_total, grade) if check is not None
                        else (prog.get("two_days") or {}).get("rounds_a_day")) or rounds_remaining
        times, both = _check_two_days(
            cmd, trade, rounds_remaining, rounds_a_day, free_space, cushion,
            _where_from(from_port, None if dry_run else here),
            (cleared or {}).get("owned") or _last_known_hold(), read_schedule=not dry_run)
        logger.info(f"[barter_command] two days: {times.verdict} — {times.why}")
        summary["two_days"] = {
            "go": times.verdict == td.GO,
            "why": times.why + (" (the event schedule is not read in a dry run)"
                                if dry_run and cmd.bazaar else "")}
        if times.verdict == td.STOP and not dry_run:
            return {"ok": False, "step": "two-days", **summary, "reason": times.why}
        if times.verdict != td.NORMAL:
            plan = summary["plan"] = both
        if times.verdict == td.GO:
            two_days = _two_days_record(cmd, times, rounds_a_day)
        elif times.verdict == td.NORMAL:
            logger.warning("[barter_command] planning an ordinary one-day run instead")

    if dry_run:
        return {"ok": True, "step": "plan", "dry_run": True, **summary}

    if prog is None:                      # first run of this task — pin the recipe now
        mission_progress.start(cmd.village, cmd.good, plan.rounds,
                  recipe={"good": cmd.good, "obtain": trade.obtain,
                          "materials": dict(trade.materials), "amity": grade},
                  rounds_remaining=rounds_remaining)
    if cmd.two_days:                      # None too: a restart may find the day is past
        mission_progress.note(two_days=two_days)
    return {**summary, **_run_mission_for(
        cmd, trade, plan, from_port=from_port,
        # What the hold was measured to contain during the surplus clear, so the gather
        # legs cover only the shortfall instead of re-checking each port. Else the last
        # sighting, the one the round count above was planned from: live 2026-12-18 at Las
        # Palmas the plan counted 807 Copper Plate aboard and still routed back to Dover for it.
        already_held=((cleared or {}).get("owned") if isinstance(cleared, dict) else None)
        or _last_known_hold(),
        allow_low_stock=allow_low_stock, worth=worth)}


# A mission is many legs and every leg is many ticks — a voyage alone is dozens. The ceiling
# is a runaway guard, not a policy; `run_task` also stops on consecutive stalls, which is what
# actually catches a mission that is stuck.
_MISSION_MAX_TICKS = 600


def _days_kept(cmd: BarterCommand) -> float:
    """The days of supply the hold is planned with room for: the command's, or calculated for its way home."""
    from brain.route_stops import days_kept_at
    if cmd.supply_days:
        return cmd.supply_days
    if cmd.tail_kind == "route":                # the user's own route, whose legs are not known here
        return VILLAGE_LEG_RESERVE_DAYS
    kept = days_kept_at(cmd.village, cmd.tail_value)
    logger.info(f"[barter_command] keeping {kept:.1f} days of supply beside a full hold")
    return kept


def _village_days(cmd: BarterCommand) -> float:
    """The days a full hold does not eat into at the village."""
    return village_reserve_days(cmd.supply_days) if cmd.supply_days else _days_kept(cmd)


def _village_leg_floor(cmd: BarterCommand) -> float:
    """The supply a village leg may not fall under: the way back to a harbour, and a day. A village has
    none. Seven days where the chart cannot place it."""
    from brain.route_stops import days_to_a_harbour, is_village, on_the_chart
    if not is_village(cmd.village) or not on_the_chart(cmd.village):
        return village_reserve_days(cmd.supply_days)
    return min(village_reserve_days(cmd.supply_days), days_to_a_harbour(cmd.village) + 1.0)


def _tail_of(cmd: BarterCommand):
    """What the command says comes after the barter."""
    from brain.mission import MissionTail
    if cmd.tail_kind == "route":
        return MissionTail(kind="route", value=cmd.tail_value, sell_port=None)
    if cmd.tail_kind == "sail_only":
        logger.info(f"[barter_command] sailing to {cmd.tail_value!r} and STOPPING — "
                    "the goods stay in the hold, as asked")
        return MissionTail(kind="sail_only", value=cmd.tail_value, sell_port=None)
    if cmd.tail_kind == "sail":
        return MissionTail(kind="sail", value=cmd.tail_value, sell_port=cmd.tail_value,
                           bazaar=cmd.bazaar, boom=cmd.boom)
    logger.warning("[barter_command] no destination given — the mission ends at the "
                   "village; add 'then take the route X' or 'and sail to Y' to sell")
    return MissionTail(kind="none")


def _walk(cmd: BarterCommand, graph, coords, materials, output=None) -> dict:
    """Let the dispatcher walk the mission's legs."""
    from brain.canals import voyage_days
    from brain.mission_runner import DONE, MissionRunner
    from brain.run_goal import run_task

    logger.info(f"[barter_command] graph: {[t.id for t in graph]}")
    two_days = (mission_progress.current() or {}).get("two_days") if cmd.two_days else None
    runner = run_task(MissionRunner(subtasks=graph, coords=coords, good=cmd.good,
                                    village=cmd.village,
                                    keep=("Water", "Food", *sorted(materials)),
                                    min_supply_days=_village_leg_floor(cmd),
                                    days_fn=voyage_days,
                                    supply_days=cmd.supply_days,
                                    village_days=_village_days(cmd), two_days=two_days,
                                    output=output),
                      max_ticks=_MISSION_MAX_TICKS)
    ok = runner.status == DONE
    return {"ok": ok, "step": "mission",
            "reason": "every leg is done" if ok else runner.where_it_stopped(),
            "completed": runner.completed}


def _run_mission_for(cmd: BarterCommand, trade, plan, from_port: Optional[str] = None,
                     already_held: Optional[dict] = None,
                     allow_low_stock: bool = False, worth=None) -> dict:
    """Build the sub-task graph from the live plan and run it."""
    from brain.barter_mission_live import (catalogue_coords, current_position,
                                           make_live_executors, plan_barter_task)
    from brain.mission import Opportunity, build_barter_graph
    from memory.barter_kb import load_recipe

    recipe = load_recipe(cmd.good)          # written back by the check moments ago
    if recipe is None:
        return {"ok": False, "step": "plan",
                "reason": f"no recipe for {cmd.good!r} even after the check wrote back"}

    sell_port = cmd.tail_value if cmd.tail_kind == "sail" else None
    coords = catalogue_coords()
    start = None
    if from_port:
        from brain.barter_mission_live import _strip_accents
        start = coords.get(_strip_accents(from_port).title())
        if start is None:
            return {"ok": False, "step": "gather-plan",
                    "reason": f"start port {from_port!r} is not in the catalogue"}
        logger.info(f"[barter_command] start position given: {from_port} {start}")
    if start is None:
        start = current_position(coords)
    if start is None:
        # AN UNREADABLE PORT IS A WORSE ROUTE, NOT A DEAD MISSION (user, 2026-08-31: "from
        # port is only for good logging, for sailing it is really not important").
        #
        # The origin ORDERS the gather legs by distance; it does not decide which ports to
        # visit or whether the fleet can sail. Without it the legs run in an arbitrary order
        # — some extra sailing, and every leg still reachable, because choosing a destination
        # on the world map never depended on knowing where we started.
        #
        # This refused instead, and it cost two runs on consecutive days. Both times the
        # cause was the same and had nothing to do with legibility: the REMOTE CHECK leaves
        # the fleet on the world map, which paints no port name, so the very step that reads
        # the recipe guarantees the next one cannot see a port.
        #
        # The 2026-08-21 case this guard was written for is still respected — a MADE-UP
        # origin sent the fleet 5,948 units the wrong way. Ordering by nothing is not the
        # same as ordering by a fiction: we drop the ordering rather than invent a place.
        logger.warning("[barter_command] no readable port to order the gather route from — "
                       "running the legs unordered. Pass --from=<port> for a shorter route; "
                       "the mission does not need it to sail.")
    # What the hold was measured to contain during the surplus clear. Passing it means the
    # gather legs cover only the SHORTFALL — the mission does not sail to a port to
    # rediscover materials it is already carrying.
    held = already_held
    task_plan = plan_barter_task(recipe, cmd.village, sell_port or "", plan.rounds,
                                 coords, start, needs=plan.total_needs,
                                 output_per_round=trade.obtain,
                                 already_held=held)
    if task_plan.unsourced:
        return {"ok": False, "step": "gather-plan", "task_plan": task_plan,
                "reason": f"no known source port for {task_plan.unsourced} — the check "
                          "could not read their location pins"}

    # EVERY SOURCE SCARCE IS A REASON TO STAY HOME — unless this mission is worth sailing
    # for anyway (user, 2026-08-30: "If all ports have low stock, then just abandon the task
    # as non-profitable for the season"; and 2026-09-07: "I would like make it a switch that
    # can be on and off, this time it is for a special mission").
    #
    # Until now only the DETECTION existed: `plan_barter_task` logged "this task is not
    # profitable now" and carried on regardless, so the rule was a warning nobody obeyed.
    #
    # It is deliberately narrow. `low_everywhere` needs EVERY known source of a material to
    # be recorded scarce, within the season record's 72h life — one unvisited port is enough
    # to keep the mission running, which is why the Hutu run of 2026-09-07 sailed correctly
    # with Madeira and Bordeaux both low and Trabzon unknown.
    if task_plan.low_everywhere and not allow_low_stock:
        return {"ok": False, "step": "gather-plan", "task_plan": task_plan,
                "reason": (f"every known source is scarce this season for "
                           f"{task_plan.low_everywhere} — not profitable now; pass "
                           "--ignore-low-stock to sail anyway")}
    if task_plan.low_everywhere:
        logger.warning(f"[barter_command] every known source is scarce for "
                       f"{task_plan.low_everywhere} — sailing anyway, as asked")

    refused = worth(plan, task_plan) if worth is not None else None
    if refused:
        mission_progress.finish()          # nothing was begun, so there is nothing to resume
        return {"ok": False, "step": "worth", "task_plan": task_plan, "reason": refused}

    opp = Opportunity(kind="seasonal_barter", good=cmd.good, sell_port=sell_port or "",
                      village=cmd.village, rounds=plan.rounds, recipe=recipe)
    graph = build_barter_graph(opp, task_plan, tail=_tail_of(cmd))
    # CARGO DECIDES WHEN GATHERING IS DONE. No gather legs means the hold already covers the
    # recipe, so that phase is finished — record it, and nothing downstream re-opens the
    # question (user 2026-08-22: "each time the bot checks its cargo, and if it has
    # materials, it should mark it as finished").
    mission_progress.advance("gathering")          # the plan is made — remote checking is over
    if not any(t.kind == "gather" for t in graph):
        # Nothing left to gather: the hold already covers the recipe, so the surplus clear
        # that precedes this point was the last cargo question. Enter the barter phase.
        mission_progress.advance("bartering")

    # THE DISPATCHER WALKS THE MISSION NOW (user, 2026-08-29).
    #
    # `run_mission` walked the same graph but EXECUTED each leg — `executors[kind](task)`,
    # each running a whole leg to completion with its own loops inside. So the dispatcher
    # never saw the mission: it was handed "sail to Amsterdam" by an executor that had already
    # decided to gather there, and the reason why — Iron 822, at Amsterdam, because the plan
    # says so — lived a layer above anything it could consult.
    #
    # `MissionRunner` answers "which leg next, and what does that leg want" and nothing else.
    # The work order that reaches the dispatcher is `Hold({'Iron': 822})`, which names the
    # what and the where. Two levels of task-running became one.
    return {**_walk(cmd, graph, coords, trade.materials, plan.output_qty), "task_plan": task_plan}
