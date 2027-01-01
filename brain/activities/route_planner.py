"""Plan a voyage in the game's own route planner, and save it. Worked by `WorldMapActivity`.

User, 2026-12-17: the game can plan a long voyage with a resupply at every stop, "but the route
planning is purely based on swiping, searching for port is not supported". So a stop is added the
way a hand adds it: the map is moved until the port is in view, zoomed in a level, and its name is tapped.

ONE ACTION A STEP, and each is checked on the next: a tapped port must bring the yellow disc of a
new stop up where its castle was; a leg drawn RED (the fleet cannot sail it) or longer than the
supplies is taken back with Undo, and the next port is tried. Which port to try comes from the chart
(`brain.route_stops`); whether it can be reached comes from the game.

THE FEWEST STOPS (user): the 20 under "Remaining Supply Count" is how many resupplies the game makes
in a DAY, so each leg goes as far as the supplies allow.

THE SLOT. A route is saved into the list's one `Empty Slot`. The "+" rows under it buy a slot for
1,400 RED GEMS and are never touched. With no empty slot, a route listed in `bot_routes.json` is
deleted to free it — one this bot saved, or one the user gave it — those nobody keeps first; a route
the user did not give it never is. A route saved FOR a destination (`keep_route`) is sailed again
by the next voyage there (user, 2026-12-18: a repeated task reuses its routes).

A LEG'S STOPS OUTLIVE ITS ROUTE (user, 2026-12-19). Four slots cannot hold every route, so the stops of
each one saved are kept by leg. Planned again, they are placed first, without trying the ports that did
not do; each is still checked as any other, and one that no longer does falls back to the search.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Tuple

from loguru import logger

from brain.dispatcher import BLOCKED, FINISHED, UNREAD, WORKING, ActivityResult

_BOT_ROUTES = Path(__file__).resolve().parents[2] / "memory" / "knowledge" / "world_map" / "bot_routes.json"
_PLANNED_ROUTES = _BOT_ROUTES.with_name("planned_routes.json")

_SAME_PLACE = 15               # px: a disc no further than this from the last one has not moved
_ON_ITS_CASTLE = 45            # px: a new disc this near the castle tapped is that port's
_NEAR_ONE_IN = 60              # px: the same, one level in, where a castle's place is less exact
_SNAP = 40                     # px: a plate this near where the chart puts a port is that port's
_MAX_MODE_TAPS = 4             # towards the map's `Invest` mode; past them the route is planned without
_MAX_MISSES = 2                # taps on a castle that add nothing, before it is passed over
_MAX_DRAGS = 6                 # to bring one port into view
# A long swipe FLINGS the map: live 2026-12-17 one of 700 px took it from Ohlone past Valparaíso to
# Patagonia, and `map_shift` cannot match frames that far apart, or over clouds. Short drags move it
# 2.2 px for each px of finger (measured the same day), and are measured.
_PLAN_DRAG = (450, 250)
_REANCHOR = 600                # px: how far out the reckoning may be and still be put right
_REANCHOR_SPREAD = 20          # px: how closely the ports in view must agree on the correction
_MIN_VOTES = 3
_CLEAR = 45                    # px kept between a drag's touch-down and anything drawn on the map
# Where the map will not move, the port is tapped wherever on the map it is.
_ANYWHERE = (0.04, 0.08, 0.96, 0.86)
_MAX_TRIES = 8                 # ports tried for one leg
_MAX_STOPS = 20
_MAX_UNDOS = 3
_MAX_ENTRIES = 3               # taps on `Empty Slot`, or on Save
# A PORT'S BADGE COVERS ITS CASTLE (user, 2026-12-18). A tap that misses every castle puts a waypoint
# on the sea, with the same badge and the same days chip: live that day "San Juan" went in on the
# water between Santo Domingo and San Juan and the fleet stopped there. Under the badge of each of
# 13 port stops, 17-36% of the spot was castle-white before the tap; under the sea point, 0%.
_CASTLE_UNDER = 0.08
# A VILLAGE CAN BE A STOP (user, 2026-12-25; the planner says so itself: "Seas, Cities, and Villages").
# It is a house and no number, drawn here from where the chart puts a port's number, less `_lower()`:
# Qashqai (-30, -28) and Nubia (-30, -27). Under a badge the house is 13-17% white, open water 0%.
_VILLAGE_AT = (-30, 5)
_HOUSE_UNDER = 0.04
# px: a number placed by its name one level in is drawn 20 lower one level out, where the labels keep
# their size, so its castle is this far over it. The 8 ports added by name were tapped 10-14 over it.
_CASTLE_OVER_NAMED = 12
# Zoomed in a level, about the middle, a point moves 2.84 times as far out: this near the middle,
# a port and the name under it stay on the screen. Fractions of the frame.
_ZOOM_SAFE = (0.36, 0.37, 0.64, 0.63)
# The same for the closest level, two in, where a point moves 8.7 times as far out: clear of the
# title above and the planner's hint and buttons below.
_DEEP_SAFE = (0.465, 0.46, 0.535, 0.53)


@dataclass(frozen=True)
class PlanRoute:
    """Plan and save a route from `origin`, where the fleet is, to `to`, no leg longer than
    `leg_days`. FINISHED carries the saved route's name, or None when `to` is a single leg away
    and needs no route."""
    to: str
    origin: str = ""
    leg_days: float = 12
    kind: str = "route"                # the tab the route list is on
    # A route for a voyage that is still to come (`brain.barter_chain_command`): it will be sailed from
    # `leaves_from`, by exactly these `stops`. The planner measures its first leg from where the fleet
    # is NOW, so that one is not judged by its length; red still refuses it.
    leaves_from: str = ""
    stops: tuple = ()

    @property
    def where(self) -> str:
        return self.to

    def __str__(self) -> str:
        return f"plan a route to {self.to}, no leg over {self.leg_days:g} days"

    @property
    def reached_by(self) -> str:
        return ("tapping Empty Slot in the Route tab's list, then the castle of each stop in turn on "
                "the map, then Save and OK")


def _bot_routes_file() -> dict:
    try:
        return json.loads(_BOT_ROUTES.read_text())
    except (OSError, ValueError):
        return {}


def bot_routes() -> List[str]:
    return list(_bot_routes_file().get("routes", []))


def kept_routes() -> dict:
    """{"origin -> destination": route name} — routes saved to be sailed again, for a task that
    repeats. BY LEG, not by destination (user, 2026-12-18): a route is planned from a port, and
    the one from Cape Town to Hangzhou is no way to Hangzhou from Lisbon."""
    return dict(_bot_routes_file().get("kept", {}))


def _leg(origin: str, to: str) -> str:
    return f"{origin} -> {to}"


def kept_route(origin: str, to: str, leg_days: float = 12) -> Optional[str]:
    """The route kept for this leg, if `leg_days` of supply last for its longest one."""
    from brain.sail_runner import _same_place
    for leg, name in kept_routes().items():
        start, _, end = leg.partition(" -> ")
        if end and _same_place(start, origin) and _same_place(end, to):
            # Routes saved before their legs were written down were planned for 12 days.
            needs = _bot_routes_file().get("needs", {}).get(leg, 12)
            if needs <= leg_days:
                return name
            logger.info(f"[route] {name!r} has a leg of {needs:g} days, and the fleet carries "
                        f"{leg_days:g} — not sailing it")
    return None


def keep_route(origin: str, to: str, name: str, needs: float = 12) -> None:
    """`needs`: the days of supply the route's longest leg takes."""
    kept = {d: n for d, n in kept_routes().items() if n != name}
    kept[_leg(origin, to)] = name
    _write_bot_routes(bot_routes() + [name], kept, needs={_leg(origin, to): needs})


def reserve_route(leaves_from: str, to: str, name: str, days) -> None:
    """Keep a route for a voyage that is still to come: nothing deletes it until `release_routes`.
    `days`: the game's own, for every leg after the first, which was measured from elsewhere."""
    leg = _leg(leaves_from, to)
    keep_route(leaves_from, to, name, max(days, default=0))
    _write_bot_routes(bot_routes(), days={leg: list(days)}, reserved=[leg])


def route_from(leaves_from: str, to: str) -> Optional[Tuple[str, List[int]]]:
    """(name, days of the legs after the first) of a route saved by `reserve_route`, or None."""
    leg = _leg(leaves_from, to)
    days, name = _bot_routes_file().get("days", {}).get(leg), kept_routes().get(leg)
    return (name, days) if name and days is not None else None


def release_routes() -> None:
    """The voyage they were reserved for is over: they are kept routes like any other."""
    if _bot_routes_file().get("reserved"):
        _write_bot_routes(bot_routes(), reserved=[])


def forget_route(name: str) -> None:
    """The game's route of this name is not the one the bot saved: neither sail it nor delete it."""
    _write_bot_routes([n for n in bot_routes() if n != name],
                      {d: n for d, n in kept_routes().items() if n != name})


def given_stops(origin: str, to: str) -> List[str]:
    """The user's stops for this leg, without the destination (`planned_routes.json`)."""
    from brain.sail_runner import _same_place
    return next((r["stops"][:-1] for r in json.loads(_PLANNED_ROUTES.read_text())["routes"]
                 if _same_place(r["from"], origin) and _same_place(r["to"], to)), [])


def known_stops(origin: str, to: str) -> List[str]:
    """The stops of the last route saved for this leg, whether the game still holds it or not; or the
    user's, from `planned_routes.json`."""
    from brain.sail_runner import _same_place
    legs = [(*leg.partition(" -> ")[::2], stops)
            for leg, stops in _bot_routes_file().get("stops", {}).items()]
    legs += [(r["from"], r["to"], r["stops"]) for r in json.loads(_PLANNED_ROUTES.read_text())["routes"]]
    for start, end, stops in legs:
        if end and _same_place(start, origin) and _same_place(end, to):
            return [*stops[:-1], to]          # the destination as it is spelled this time
    return []


def _next_known(known: List[str], stops: List[str], refused: List[str], to: str) -> Optional[str]:
    """The next of the known stops: a refused one is passed over for the one after it, and `to` is not
    tried before its turn."""
    if any(s not in known for s in stops):
        return None
    ahead = known[known.index(stops[-1]) + 1 if stops else 0:]
    return next((s for s in ahead if s not in refused and (s != to or ahead == [to])), None)


def _write_bot_routes(names: List[str], kept: Optional[dict] = None,
                      stops: Optional[dict] = None, needs: Optional[dict] = None,
                      days: Optional[dict] = None, reserved: Optional[list] = None) -> None:
    kept = kept_routes() if kept is None else kept
    stops = {**_bot_routes_file().get("stops", {}), **(stops or {})}
    needs = {**_bot_routes_file().get("needs", {}), **(needs or {})}
    days = {**_bot_routes_file().get("days", {}), **(days or {})}
    reserved = _bot_routes_file().get("reserved", []) if reserved is None else reserved
    names = sorted(set(names))
    _BOT_ROUTES.write_text(json.dumps({
        "why": "Routes this bot may delete from the game's route list to free a slot: the ones it "
               "saved, and any the user gave it. A route the user did not give it never is. "
               "`kept` are the routes saved for a destination, to be sailed again; they are "
               "deleted last. `stops` are the stops of each leg's last route, kept after the route "
               "is deleted so that it is planned again without a search. `needs` are the days of "
               "supply the longest leg of a kept route takes. `days` are the game's days of "
               "each leg after the first, for a route planned before its voyage, and `reserved` "
               "the ones a mission still has to sail, never deleted.",
        "routes": names,
        "kept": {d: n for d, n in kept.items() if n in names},
        "stops": stops,
        "needs": {d: n for d, n in needs.items() if kept.get(d) in names},
        "days": {d: n for d, n in days.items() if kept.get(d) in names},
        "reserved": [d for d in reserved if kept.get(d) in names]},
        indent=2) + "\n")


def _may_delete(rows) -> list:
    """The rows this bot may delete, the ones nobody is keeping first."""
    ours = {n.lower() for n in bot_routes()}
    kept = {n.lower() for n in kept_routes().values()}
    waiting = {kept_routes().get(leg, "").lower() for leg in _bot_routes_file().get("reserved", [])}
    mine = [(n, e) for n, e in rows if n.lower() in ours and n.lower() not in waiting]
    return [r for r in mine if r[0].lower() not in kept] + [r for r in mine if r[0].lower() in kept]


def _near(a, b, d) -> bool:
    return a is not None and b is not None and abs(a[0] - b[0]) <= d and abs(a[1] - b[1]) <= d


def _label(e) -> str:
    return (getattr(e, "label", "") or "").strip()


class RoutePlanning:
    """What one PlanRoute has settled so far. Dies with the goal."""

    def __init__(self) -> None:
        self.zoom_steps = 0
        self.centred = False
        self.anchor: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None
        self.stops: List[str] = []
        self.days: List[int] = []
        self.last: Optional[Tuple[int, int]] = None     # the yellow disc of the last stop taken
        self.refused: dict = {}                         # from a port: the ports that did not do
        self.mode_taps = 0
        self.why_not = ""                               # and what was wrong with the last of them
        self.trying: Optional[Tuple[str, Tuple[int, int]]] = None
        self.misses = 0
        self.unread = 0
        self.undoing = 0
        self.dragged = None
        self.moving = (0, 0)
        self.drags = 0
        self.entries = 0
        self.saves = 0
        self.name: Optional[str] = None                # the route's name, from the save card
        self.direct = False
        self.deleting: Optional[str] = None
        self.taken_back: Optional[Tuple[int, int]] = None     # the disc of the stop undone
        self.undone = ""                                      # and its port
        self.reach: dict = {}          # from a port: how far a leg goes, in the chart's days
        self.at_edge = False           # the last drag did not move the map
        self.saved = False             # the save card was answered
        self.waited = 0                # looks since Save was pressed
        self.before: List[str] = []    # the saved routes when the planner was opened
        self.slot_y: Optional[float] = None    # where the empty slot was, which the route takes
        self.closer: Optional[str] = None      # zoomed in, to find this port by its name
        self.tap_frame = None                  # the map before a stop's first tap
        self.out_frame = None                  # the map where routes are planned, before zooming in
        self.close_up = False                  # the stop being tried was tapped by its name, one in
        self.crowded = False                   # and other ports stand close round it
        self.zoom_back = False                 # tapped one level in: to be judged there, or further out
        self.near = False                      # the last stop was taken one level in: still there
        self.near_from = None                  # the map there, when it was zoomed back out
        self.look_close = 0                    # 1: zoomed in to read a hidden chip; 2: has looked
        self.close_days: Optional[int] = None  # the days read there
        self.covered: set = set()              # ports whose name cannot be read one level in
        self.deep = False                      # zoomed in to the closest level
        self.deep_from = None                  # the map one level in, before that zoom
        self.short = False             # the route ends a leg short of a port that cannot be named

    # ── the cards ────────────────────────────────────────────────────────────
    def on_card(self, goal, frame, els) -> Optional[ActivityResult]:
        """A card of the planner's, answered. None when no such card is up."""
        from actions import ui
        from vision.region_detectors import route_planner as rp
        if rp.is_expand_dialog(els):
            cancel = next((e for e in els if _label(e).lower() == "cancel"), None)
            if cancel is None:
                return ActivityResult(BLOCKED, {}, detail="the red-gem slot card is up and its "
                                                          "Cancel cannot be found — not touching it")
            ui.tap_element(cancel, why="route: never buy a route slot with red gems")
            return self._did(goal, "refused the slot that costs red gems")
        if rp.is_delete_dialog(els):
            word = "ok" if self.deleting else "cancel"
            button = next((e for e in els if _label(e).lower() in (word, word + "ay")), None)
            if button is None:
                return ActivityResult(UNREAD, {}, detail=f"the delete card has no {word!r} in view")
            ui.tap_element(button, why=(f"route: delete {self.deleting!r}, which this bot saved"
                                        if self.deleting else "route: delete nothing"))
            return self._did(goal, f"answered the delete card with {word}")
        saved = rp.save_dialog(els, frame)
        if saved is not None:
            name, ok = saved
            if ok is None:
                return ActivityResult(UNREAD, {}, detail="the save card's OK cannot be found")
            self.name, self.saved = name or self.name, True
            ui.tap_at(*ok, why=f"route: save it as {self.name!r}")
            return self._did(goal, f"saved the route as {self.name!r}")
        return None

    # ── the list of saved routes ─────────────────────────────────────────────
    def on_list(self, goal, els, frame=None) -> ActivityResult:
        from actions import ui
        from vision.region_detectors import route_planner as rp
        rows = rp.route_rows_read_closely(frame, els)
        names = [n for n, _ in rows]
        if self.direct:
            stops = list(self.stops) or [goal.to]
            return ActivityResult(FINISHED, {"route": None, "stops": stops},
                                  detail=f"{stops[-1]} is one leg away: no route is needed")
        # SAVE PRESSED IS ENOUGH: the card may be answered by someone else. Live 2026-12-18 it came
        # up over a screen read as unknown, the dispatcher's rule said OK, and the list came back
        # with the route saved and nobody here knowing.
        if self.saved or self.saves:
            # THE ROW THAT WAS NOT THERE BEFORE IS THE ROUTE SAVED, whatever the card said: its
            # typing cursor is read with the name. Live 2026-12-19 "Sailing Route 2" came back as
            # 4, the name of another kept route, and its record was written over.
            # A piece of a name known before ("Route", over a busy map) is that row read badly.
            new = [n for n in names if "empty slot" not in n.lower()
                   and not any(n.lower() in b.lower() for b in self.before)]
            # But `before` can be misread too: live 2026-12-25 "Sailing Route 1" was read as a second
            # "2", so 1 looked new. The card and the row now in the empty slot's place both said 2.
            there = next((n for n, e in rows if self.slot_y is not None
                          and abs(e.cy - self.slot_y) < 30), None)
            agreed = bool(self.name and there and there.lower() == self.name.lower())
            if len(new) == 1 and not agreed:
                self.name = new[0]
        if self.name and any(n.lower() == self.name.lower() for n in names):
            _write_bot_routes(bot_routes() + [self.name],
                              stops={_leg(goal.leaves_from or goal.origin, goal.to):
                                     list(self.stops)})
            logger.info(f"[route] saved {self.name!r}: {' -> '.join(self.stops)} "
                        f"({', '.join(f'{d}d' for d in self.days)})")
            return ActivityResult(FINISHED, {"route": self.name, "stops": list(self.stops),
                                             "days": list(self.days)},
                                  detail=f"route {self.name!r} to {goal.to} saved")
        empty = next((e for n, e in rows if "empty slot" in n.lower()), None)
        if self.deleting and empty is not None and self.deleting not in names:
            _write_bot_routes([n for n in bot_routes() if n.lower() != self.deleting.lower()],
                              {d: n for d, n in kept_routes().items()
                               if n.lower() != self.deleting.lower()})
            self.deleting = None
        if empty is not None:
            self.entries += 1
            if self.entries > _MAX_ENTRIES:
                return ActivityResult(BLOCKED, {}, detail="Empty Slot does not open the planner")
            self.before, self.slot_y = names, getattr(empty, "cy", None)
            ui.tap_element(empty, why="route: plan a new route in the empty slot")
            return self._did(goal, "opened the route planner")
        # NOTHING IS DELETED ONCE SAVE IS PRESSED. Live 2026-12-19 the new row could not be told from
        # one read badly, and a kept route was deleted to make room for a route already saved.
        if self.saved or self.saves:
            return ActivityResult(UNREAD, {"routes": names},
                                  detail="the route just saved cannot be told on the list")
        # A row between two others that cannot be read may be the empty slot. Rows are 61 px apart.
        if any(b.cy - a.cy > 90 for (_, a), (_, b) in zip(rows, rows[1:])):
            return ActivityResult(UNREAD, {"routes": names},
                                  detail="a row of the list cannot be read: deleting nothing")
        # NEVER A ROUTE THAT APPEARED SINCE THE PLANNER OPENED: that is the one just saved, and the
        # game names it "Sailing Route 1" again, a name the bot's list may still hold from before
        # (live 2026-12-18 it deleted the Ceylon -> Hangzhou route it had saved a minute earlier).
        ours = [(n, r) for n, r in _may_delete(rows) if not self.before or n in self.before]
        if ours and not self.deleting:
            name, row = ours[0]
            self.deleting = name
            # The bin is the last thing on its row; nothing names it.
            ui.tap_at(row.x2 - 38, row.cy, why=f"route: delete {name!r}, which this bot may "
                                               "delete, to free its slot")
            return self._did(goal, f"asked to delete {name!r}")
        if rows:
            return ActivityResult(BLOCKED, {"routes": names},
                                  detail="no empty route slot, and every saved route is the user's; "
                                         "one must be deleted by hand (a '+' costs red gems)")
        return ActivityResult(UNREAD, {}, detail="the list of saved routes is not in view")

    # ── the planner ──────────────────────────────────────────────────────────
    def on_planner(self, act, goal, frame, els) -> ActivityResult:
        from actions import ui
        from brain import sea_distance as sd
        from brain.activities.world_map import _ONE_LEVEL_OUT
        from vision.region_detectors import route_planner as rp

        if self.zoom_steps == 0 and not self.stops and (
                rp.resupplies(els) is not None or rp.last_disc(frame) is not None):
            # A route somebody else began: this one starts from the fleet, so it starts empty.
            cancel = rp.buttons(els).get("cancel")
            self.entries += 1
            if cancel is None or self.entries > _MAX_ENTRIES:
                return ActivityResult(BLOCKED, {}, detail="the planner holds stops and will not clear")
            ui.tap_element(cancel, why="route: the planner holds stops this plan did not place")
            return self._did(goal, "cleared a route begun before")
        if self.zoom_steps == 0 and self.mode_taps < _MAX_MODE_TAPS:
            # The numbers under the ports say where the map is, and only `Invest` mode draws them. In
            # `Momentum` the reckoning was 50 px out after five drags, and both taps missed Cambridge
            # Bay's castle (live 2026-12-31).
            from vision.region_detectors.map_mode import read_map_mode
            done = act._to_invest_mode(read_map_mode(frame, els))
            if done:
                self.mode_taps += 1
                return self._did(goal, done)
        if self.zoom_steps < 2:
            # One level out, where a leg of two weeks fits on the screen: the normal level first,
            # because the map keeps whatever level it was left at.
            level = 1.0 if self.zoom_steps == 0 else _ONE_LEVEL_OUT
            act._set_zoom(level, frame, "a route is planned one level out")
            self.zoom_steps += 1
            return self._did(goal, "set the map's zoom")
        if act._zoom_was_lost(frame):
            act._set_zoom(act._zoom, frame, "the last zoom changed nothing")
            return self._did(goal, "zoomed the map again")
        if not self.centred:
            here = next((e for e in els if "my location" in _label(e).lower()), None)
            if here is None:
                return ActivityResult(UNREAD, {}, detail="no My Location button in this parse")
            ui.tap_element(here, why="route: centre the map on the fleet")
            self.centred = True
            return self._did(goal, "centred the map on the fleet")
        if self.anchor is None:
            origin = sd.port_position(goal.origin)
            if origin is None:
                return ActivityResult(BLOCKED, {}, detail=f"the fleet's port {goal.origin!r} is not "
                                                          "on the chart")
            # My Location puts the fleet's port, the number under its castle, in the middle.
            self.anchor = ((frame.width / 2, frame.height / 2), origin)

        if self.zoom_back and self.deep:
            self.deep = False
            ui.zoom_map_out(frame=frame, why=f"route: one level out, {self.trying[0]} tapped")
            return self._did(goal, f"one level out, {self.trying[0]} tapped")
        if self.zoom_back:
            self.zoom_back = False
            self.near = self._goes_in_close_up(goal, frame, els)
            if not self.near:
                ui.zoom_map_out(frame=frame, why=f"route: back out, to judge {self.trying[0]}")
                return self._did(goal, f"back out to judge {self.trying[0]}")
            # Taken. Nothing was tapped for that, so this step goes on to the next stop, or to Save.
        if self.near_from is not None:
            before, self.near_from = self.near_from, None
            if _unchanged(before, frame):
                self.near_from = frame
                ui.zoom_map_out(frame=frame, why="route: the last zoom changed nothing")
                return self._did(goal, "zoomed out again")
        if self.closer is not None:
            return self._read_the_name(goal, frame, els)
        if self.undoing:
            return self._check_the_undo(goal, frame, els)
        if self.trying is not None:
            return self._judge(goal, frame, els)
        dragged = self.dragged is not None
        self._measure(frame)
        if dragged and self._stray(frame, els):
            return self._take_back(goal, "the stop a drag put in", "the drag's touch went to a "
                                   "castle", els, rp.last_disc(frame))

        here = self.stops[-1] if self.stops else goal.origin
        if self.short or (self.stops and self.stops[-1] == goal.to):
            if len(self.stops) <= 1:
                cancel = rp.buttons(els).get("cancel")
                if cancel is None:
                    return ActivityResult(UNREAD, {}, detail="the planner's Cancel is not in view")
                self.direct = True
                ui.tap_element(cancel, why=f"route: {(self.stops or [goal.to])[-1]} is one leg away, "
                                           "no route is needed")
                return self._did(goal, "left the planner: one leg is enough")
            # SAVE IS PRESSED ONCE. Once its card is answered the planner lingers a moment, Save
            # still gold, and then gives way to the route list: a second press, live 2026-12-17,
            # landed on that list's "Go to City" and put the fleet to sea. A press the card has
            # not answered yet is waited on, and pressed again only after two looks.
            if self.saved or (self.saves and self.waited < 2):
                self.waited += 1
                if self.waited > 4:
                    return ActivityResult(BLOCKED, {}, detail="the planner did not close after Save")
                return ActivityResult(WORKING, {"did": "waiting for the planner to close",
                                                "stops": len(self.stops)}, detail=str(goal))
            save = rp.buttons(els).get("save")
            self.saves, self.waited = self.saves + 1, 0
            if save is None or self.saves > _MAX_ENTRIES:
                return ActivityResult(BLOCKED, {}, detail="Save cannot be pressed")
            ui.tap_element(save, why=f"route: save the {len(self.stops)} stops to {goal.to}")
            return self._did(goal, "pressed Save")
        if len(self.stops) >= _MAX_STOPS:
            return ActivityResult(BLOCKED, {}, detail=f"{_MAX_STOPS} stops and not at {goal.to}")

        from brain.route_stops import is_village, next_stops
        refused = self.refused.setdefault(here, [])
        if goal.stops and refused:
            return ActivityResult(BLOCKED, {"stops": list(self.stops), "refused": refused},
                                  detail=f"the leg from {here} to {refused[-1]} is no good: "
                                         f"{self.why_not}")
        options = ([goal.stops[len(self.stops)]] if goal.stops
                   else next_stops(here, goal.to, goal.leg_days, refused, self.reach.get(here)))
        known = None if goal.stops else _next_known(known_stops(goal.origin, goal.to), self.stops,
                                                    refused, goal.to)
        if known is not None:
            options = [known]
        if not options or len(refused) >= _MAX_TRIES:
            return ActivityResult(BLOCKED, {"stops": list(self.stops), "refused": refused},
                                  detail=f"no port within {goal.leg_days:g} days of {here} brings "
                                         f"{goal.to} nearer")
        name = options[0]
        plate = self._predict(name, frame)
        if self.near:
            # Still one level in, about the same middle. A next port in view here is tapped here
            # (user, 2026-12-26); for one further off the map goes back out, where a drag goes far.
            self.near = False
            if name not in self.covered and _inside(plate, frame, _ZOOM_SAFE):
                self.closer = name
                return self._read_the_name(goal, frame, els)
            self.near_from = frame
            ui.zoom_map_out(frame=frame, why=f"route: back out, to go on to {name}")
            return self._did(goal, f"zoomed out to go on to {name}")
        # Where the map will not move, the port is tapped where the chart puts it: zoomed in about
        # the middle, it would leave the screen. The badge check below still guards the tap.
        box = (_ANYWHERE if self.at_edge else _DEEP_SAFE if name in self.covered else _ZOOM_SAFE)
        if not _inside(plate, frame, box):
            return self._drag_towards(goal, name, plate, frame, els)
        self.drags, self.at_edge = 0, False
        if _inside(plate, frame, _ZOOM_SAFE):
            # Ports can stand closer together than the chart is right: find it by its NAME, which
            # only the next level in draws (user, 2026-12-18).
            self.closer, self.out_frame = name, frame
            ui.zoom_map_in(frame=frame, why=f"route: read the names round {name}")
            return self._did(goal, f"zoomed in to find {name} by its name")
        if not is_village(name):                     # the numbers are the ports'
            plate = self._snap(plate, frame)
        castle = (round(plate[0]), round(plate[1]) - _lower())
        self.trying, self.misses, self.unread = (name, castle), 0, 0
        self.tap_frame, self.close_up = frame, False
        self.look_close, self.close_days = 0, None
        ui.tap_at(*castle, why=f"route: add {name} as stop {len(self.stops) + 1}")
        return self._did(goal, f"tapped {name}'s castle")

    def _read_the_name(self, goal, frame, els) -> ActivityResult:
        """One level in: tap the port by its NAME (user, 2026-12-26). A name that cannot be read is
        looked for at the closest level, and tapped there; one not in view there either passes the
        port over."""
        from actions import ui
        from brain.route_stops import is_village
        from brain.activities.world_map import _ONE_LEVEL_IN, _ONE_LEVEL_OUT
        from vision.region_detectors import route_planner as rp
        name, self.closer = self.closer, None
        if self.deep and self.deep_from is not None:
            before, self.deep_from = self.deep_from, None
            if _unchanged(before, frame):
                self.closer = name
                ui.zoom_map_in(frame=frame, why="route: the last zoom changed nothing")
                return self._did(goal, "zoomed in again")
        at = (rp.village_plate_of if is_village(name) else rp.plate_of)(name, frame, els)
        if at is None and not self.deep and (
                name not in self.covered or _inside(self._predict(name, frame), frame, _DEEP_SAFE)):
            return self._separate(goal, name, frame)
        if at is not None:
            # From where the route is planned Kochi's castle and Kozhikode's are 42 px apart; one
            # level in there are no castles, but each name is a target of its own. `trying` keeps
            # where the castle stands out there, for a stop that has to be judged from there.
            label = rp.name_label(name, frame, els)
            mx, my = frame.width / 2, frame.height / 2
            k = _ONE_LEVEL_OUT / (_ONE_LEVEL_IN if self.deep else 1.0)
            out = (mx + (at[0] - mx) * k, my + (at[1] - my) * k)
            again = self.trying is not None and self.trying[0] == name
            self.trying = (name, (round(out[0]), round(out[1]) - _CASTLE_OVER_NAMED))
            if not again:
                self.misses, self.unread = 0, 0
            self.look_close, self.close_days = 0, None
            self.tap_frame, self.close_up, self.zoom_back = self.out_frame, True, True
            self.crowded = self.deep or rp.crowded(at, els)
            ui.tap_at(round(label.cx), round(label.cy),
                      why=f"route: add {name} as stop {len(self.stops) + 1}, by its name")
            return self._did(goal, f"tapped {name}'s name, {'two levels' if self.deep else 'one level'} in")
        if self.deep:
            self.deep = False
            ui.zoom_map_out(frame=frame, why=f"route: one level out, {name} not named close up")
        ui.zoom_map_out(frame=frame, why=f"route: back out, {name} not named in view")
        if name == goal.to and self._last_leg_is_short(goal):
            # Its castle is not tapped on the chart's word: another place may lie over it (see
            # `_separate`). The port list names it plainly, so the last leg is sailed from there.
            self.short = True
            return self._did(goal, f"{name} cannot be named: ending the route a leg short of it")
        return self._pass_over(goal, name, "its name is not on the map one level in")

    def _separate(self, goal, name, frame) -> ActivityResult:
        """ZOOM IN TO SEPARATE THE PLACES, THEN SELECT (user, 2026-12-22). Live that day the name of
        Lusitanian Village lay over Porto's one level in, and further out its house lay over Porto's
        castle. The closest level draws them three times further apart, but shows so little that the
        port must be in the middle first: if it is not, back out, where it is dragged there."""
        from actions import ui
        self.covered.add(name)
        if not _inside(self._predict(name, frame), frame, _DEEP_SAFE):
            ui.zoom_map_out(frame=frame, why=f"route: back out, to bring {name} to the middle")
            return self._did(goal, f"back out to bring {name} to the middle")
        self.closer, self.deep, self.deep_from = name, True, frame
        ui.zoom_map_in(frame=frame, why=f"route: {name}'s name is covered: closer, to separate it")
        return self._did(goal, f"zoomed in further to separate {name} from what covers it")

    # ── each tap, checked ────────────────────────────────────────────────────
    def _judge(self, goal, frame, els) -> ActivityResult:
        from actions import ui
        from vision.region_detectors import route_planner as rp
        name, castle = self.trying
        disc = rp.last_disc(frame)
        covered = disc is None and bool(self.stops) and rp.resupplies(els) == len(self.stops)
        if covered:
            # THE COUNT SAYS IT WENT IN. Every stop but the last is a resupply, so one more than
            # before is one more stop. Live 2026-12-21 Calais's cost tag covered the top of
            # Antwerp's badge, a day away, and the route was given up with both stops in it.
            logger.info(f"[route] {name}: its badge is covered, but the resupply count went up")
            disc = castle
        if disc is None or _near(disc, self.last, _SAME_PLACE):
            self.misses += 1
            if self.misses < _MAX_MISSES and self.close_up and self.crowded:
                self.closer, self.out_frame = name, frame
                ui.zoom_map_in(frame=frame, why=f"route: in again to tap {name}'s name, the last "
                                                "tap added nothing")
                return self._did(goal, f"zoomed in to tap {name}'s name again")
            if self.misses < _MAX_MISSES:
                self.close_up = False                    # standing alone, its castle will do
                ui.tap_at(*castle, why=f"route: add {name}, the last tap added nothing")
                return self._did(goal, f"tapped {name}'s castle again")
            return self._pass_over(goal, name, "tapping its castle added no stop")
        if not _near(disc, castle, _ON_ITS_CASTLE):
            return self._take_back(goal, name, f"the stop went in at {disc}, not on its castle "
                                               f"at {castle}", els, disc)
        by_name = covered and self.close_up            # a name tapped is its port, never the sea
        if self.tap_frame is not None and not by_name and not self._on_a_place(name, disc):
            return self._take_back(goal, name, f"the stop at {disc} is on the sea: its badge "
                                               "covers no castle", els, disc)
        # Under a covered badge the chip is not where it is looked for: Antwerp's 1 read as 91.
        days = self.close_days or (None if covered else rp.leg_days(frame, disc))
        sailable = rp.leg_is_sailable(frame, disc)
        if days is None and sailable is not False and not covered and self.unread < 1:
            self.unread += 1
            return ActivityResult(WORKING, {"did": f"looking again at the days to {name}",
                                            "stops": len(self.stops)}, detail=str(goal))
        if sailable is False:
            return self._take_back(goal, name, "its leg is drawn red: the fleet cannot sail it",
                                   els, disc)
        if days is None and not self.look_close and _inside(castle, frame, _ZOOM_SAFE):
            # ZOOM IN TO SEPARATE THEM (user, 2026-12-21): the badges and tags keep their size and
            # the ports move apart, so what one stop covers of the next comes clear.
            self.look_close, self.zoom_back = 1, True
            ui.zoom_map_in(frame=frame, why=f"route: read the days to {name}, covered from here")
            return self._did(goal, f"zoomed in to read the days to {name}")
        if days is None:
            # UNREAD IS NOT LONG. The chip can be hidden: the stop before's resupply cost is drawn
            # just above it, and lies over the new chip when the leg is short (Ceylon to Kochi,
            # live 2026-12-20, a day's sail, passed over). The chart then says how long the leg is.
            from brain.route_stops import position
            from brain.sea_distance import sailing_days
            here = self.stops[-1] if self.stops else goal.origin
            a, b = position(here), position(name)
            chart = sailing_days(a, b) if a and b else None
            if chart is not None and chart <= self._limit(goal, name):
                days = max(1, round(chart))
                logger.info(f"[route] {name}: its days cannot be read; the chart makes the leg "
                            f"from {here} {chart:.1f} days")
        limit = self._limit(goal, name)
        if days is None or days > limit:
            if days:
                from brain.route_stops import reach_from
                here = self.stops[-1] if self.stops else goal.origin
                reach = reach_from(here, name, days, goal.leg_days)
                # Days far off the chart's say the stop is some other port: learn nothing from it.
                if reach is not None and 0.5 <= goal.leg_days / reach <= 1.3:
                    self.reach[here] = min(reach, self.reach.get(here, reach))
            return self._take_back(goal, name, f"its leg is {days} days, over {limit:g}",
                                   els, disc)
        self._take(name, disc, days)
        return self._did(goal, f"took {name} as stop {len(self.stops)}, {days} days")

    def _take(self, name, disc, days) -> None:
        from brain.route_stops import position
        self.stops.append(name)
        self.days.append(days)
        self.last, self.trying = disc, None
        self.anchor = ((disc[0], disc[1] + _lower()), position(name))
        logger.info(f"[route] stop {len(self.stops)}: {name}, {days} days")

    def _goes_in_close_up(self, goal, frame, els) -> bool:
        """One level in, is the stop just tapped plainly good? Then it is taken from here (user,
        2026-12-26). ONLY A YES IS BELIEVED: anything less is judged from further out, as before.

        Measured on the 23 stops tapped by name by then: the days were right on all 21 badges seen
        here, which map to where they stand further out within 5 px, but four green legs read as
        red, by the red FLAGS beside the names, which are drawn only at this level."""
        from brain.activities.world_map import _ONE_LEVEL_OUT
        from vision.region_detectors import route_planner as rp
        self.look_close, self.close_days = 2, None
        disc = rp.last_disc(frame) or rp.disc_from_its_edge(frame)
        if disc is None or self.trying is None:
            return False
        name, (cx, cy) = self.trying
        mx, my = frame.width / 2, frame.height / 2
        here = (mx + (cx - mx) / _ONE_LEVEL_OUT, my + (cy - my) / _ONE_LEVEL_OUT)
        if not _near(disc, here, _NEAR_ONE_IN):          # the stop before, when the tap missed
            return False
        days = self.close_days = rp.leg_days(frame, disc)
        logger.info(f"[route] {name}: one level in its chip reads {days} days")
        if days is None or days > self._limit(goal, name) or rp.leg_is_sailable(frame, disc) is not True:
            return False
        if self.stops and rp.resupplies(els) != len(self.stops):
            return False                                 # the count does not say it went in
        out = (round(mx + (disc[0] - mx) * _ONE_LEVEL_OUT), round(my + (disc[1] - my) * _ONE_LEVEL_OUT))
        if not self._on_a_place(name, out):
            return False
        self._take(name, out, days)
        return True

    def _on_a_place(self, name, at) -> bool:
        """Did the map show the port's castle, or the village's house, where the stop went in? An emblem
        hides it: Algiers was refused as open sea (2027-01-01). Then the NAME that was tapped says it."""
        from brain.route_stops import is_village
        from vision.region_detectors import route_planner as rp
        return (rp.castle_under(self.tap_frame, at) >= (_HOUSE_UNDER if is_village(name) else _CASTLE_UNDER)
                or (self.close_up and rp.emblem_over(self.tap_frame, at)))

    def _take_back(self, goal, name, why, els, at=None) -> ActivityResult:
        from actions import ui
        from vision.region_detectors import route_planner as rp
        logger.info(f"[route] not {name}: {why}")
        self.refused.setdefault(self.stops[-1] if self.stops else goal.origin, []).append(name)
        self.trying, self.why_not = None, why
        undo = rp.buttons(els).get("undo")
        if undo is None:
            return ActivityResult(UNREAD, {}, detail="Undo is not in view")
        self.undoing, self.taken_back, self.undone = self.undoing + 1, at, name
        ui.tap_element(undo, why=f"route: take {name} back — {why}")
        return self._did(goal, f"took {name} back")

    def _check_the_undo(self, goal, frame, els) -> ActivityResult:
        """Did the Undo take the stop back? Pressed again ONLY on evidence that it did not: the
        resupply count still one too high, or the rejected disc still there. The last good stop's
        disc is no evidence either way: the drags that found the rejected port may have taken it
        out of view, and live 2026-12-17 reading its absence as a failed Undo pressed Undo twice
        more and took back the two good stops."""
        from actions import ui
        from vision.region_detectors import route_planner as rp
        count = rp.resupplies(els)
        expect = len(self.stops) - 1 if self.stops else None
        disc = rp.last_disc(frame)
        still_there = _near(disc, self.taken_back, _SAME_PLACE)
        if count is not None and expect is not None and count < expect:
            return ActivityResult(BLOCKED, {"stops": list(self.stops)},
                                  detail=f"the planner holds fewer stops than {self.stops}")
        not_taken = still_there or (count is not None and count == (expect or 0) + 1
                                    and expect is not None)
        if not not_taken:
            self.undoing = 0
            return self._did(goal, f"{self.undone} was taken back")
        if self.undoing >= _MAX_UNDOS:
            return ActivityResult(BLOCKED, {}, detail="Undo does not take the stop back")
        undo = rp.buttons(els).get("undo")
        if undo is None:
            return ActivityResult(UNREAD, {}, detail="Undo is not in view")
        self.undoing += 1
        ui.tap_element(undo, why="route: the last Undo took nothing back")
        return self._did(goal, f"pressed Undo again for {self.undone}, {self.undoing}")

    def _limit(self, goal, name) -> float:
        """No limit on the first leg of a route that leaves from somewhere else."""
        return math.inf if goal.leaves_from and not self.stops else _limit(goal, name)

    def _last_leg_is_short(self, goal) -> bool:
        """Is the destination within one load of supplies of the last stop, by the chart? Never asked of
        a route that has its stops given: it has to end where it says."""
        if goal.stops:
            return False
        from brain.route_stops import position
        from brain.sea_distance import sailing_days
        a, b = position(self.stops[-1] if self.stops else goal.origin), position(goal.to)
        days = sailing_days(a, b) if a and b else None
        return days is not None and days <= _limit(goal, goal.to)

    def _pass_over(self, goal, name, why) -> ActivityResult:
        from brain.route_stops import is_village
        if name == goal.to and is_village(name) and self._last_leg_is_short(goal):
            # The game leaves villages off the map at times (user, 2026-12-24); the typed search
            # still finds them, so the last leg is sailed that way.
            self.trying, self.short = None, True
            return self._did(goal, f"{name} would not go in ({why}): ending the route a leg short")
        logger.info(f"[route] not {name}: {why}")
        self.refused.setdefault(self.stops[-1] if self.stops else goal.origin, []).append(name)
        self.trying, self.why_not = None, why
        return self._did(goal, f"passed over {name}")

    # ── where a port is on the screen ────────────────────────────────────────
    def _predict(self, name, frame) -> Tuple[float, float]:
        """Where `name`'s number is drawn, from the last place both the screen and the chart
        agree on. The world wraps east to west, so the short way round is taken."""
        from brain import sea_distance as sd
        from brain.activities.world_map import _ONE_LEVEL_OUT, _PX_PER_UNIT
        from brain.route_stops import is_village
        (sx, sy), (cx, cy) = self.anchor
        px, py = sd.port_position(name) or sd.village_position(name)
        ox, oy = _VILLAGE_AT if is_village(name) else (0, 0)
        width = sd.world_width()
        dx = (px - cx + width / 2) % width - width / 2
        k = _PX_PER_UNIT * _ONE_LEVEL_OUT
        return sx + dx * k + ox, sy + (py - cy) * k + oy

    def _snap(self, plate, frame):
        """The number drawn nearest to where the chart puts it, if one is near enough."""
        try:
            from vision.region_detectors.investment_plates import read_plates_from_afar
            near = [p.centre for p in read_plates_from_afar(frame) if _near(p.centre, plate, _SNAP)]
        except Exception as exc:                     # noqa: BLE001 — the chart's place will do
            logger.debug(f"[route] plates not read: {exc}")
            near = []
        if not near:
            return plate
        return min(near, key=lambda c: (c[0] - plate[0]) ** 2 + (c[1] - plate[1]) ** 2)

    def _drag_towards(self, goal, name, plate, frame, els=()) -> ActivityResult:
        from actions import ui
        from brain.activities.world_map import _MAP_PER_FINGER
        self.drags += 1
        if self.drags > _MAX_DRAGS:
            self.drags, self.at_edge = 0, False
            return self._pass_over(goal, name, "the map would not bring it into view")
        want = (frame.width / 2 - plate[0], frame.height / 2 - plate[1])
        finger = tuple(max(-m, min(m, round(w / _MAP_PER_FINGER))) for w, m in zip(want, _PLAN_DRAG))
        self.dragged, self.moving = frame, (finger[0] * _MAP_PER_FINGER, finger[1] * _MAP_PER_FINGER)
        ui.drag(*finger, frame=frame, start=_quiet_start(frame, els, finger),
                why=f"route: bring {name} into view")
        return self._did(goal, f"moved the map towards {name}, drag {self.drags}")

    def _measure(self, frame) -> None:
        """Where did the last drag take the map? `map_shift` reads it, the asked move stands in when
        it cannot, and the numbers drawn on the map have the last word (`_reanchor`). A move of
        nothing is a true reading: at the edge of the world the map stops (live 2026-12-17, short of
        Valparaíso), and taking the asked move instead put the reckoning 430 px out."""
        if self.dragged is None:
            return
        from vision.region_detectors.map_shift import map_shift
        asked = self.moving
        moved = map_shift(self.dragged, frame)
        if moved is None:
            moved = asked
        self.at_edge = abs(moved[0]) + abs(moved[1]) < 0.2 * (abs(asked[0]) + abs(asked[1]))
        if self.at_edge:
            logger.info(f"[route] the map moved {moved} of {asked} asked: it is at its edge")
        self.dragged, self.moving = None, (0, 0)
        self._shift(moved)
        self._reanchor(frame)

    def _stray(self, frame, els) -> bool:
        """Did the drag put a stop in? Read from the planner's own count, which is one fewer than
        the stops from two up, and is not shown below two; with none yet, any stop disc."""
        from vision.region_detectors import route_planner as rp
        count, n = rp.resupplies(els), len(self.stops)
        if n == 0:
            return rp.last_disc(frame) is not None
        return count is not None and count > n - 1

    def _shift(self, moved) -> None:
        (sx, sy), at = self.anchor
        self.anchor = ((sx + moved[0], sy + moved[1]), at)
        if self.last is not None:
            self.last = (round(self.last[0] + moved[0]), round(self.last[1] + moved[1]))

    def _reanchor(self, frame) -> None:
        """Put the reckoning right from the ports in view. Every number drawn on the map is paired
        with every port the chart puts within `_REANCHOR` of it, and the correction most of the
        numbers agree on wins: a vote, because the drags can be out by more than ports are apart."""
        from brain import sea_distance as sd
        try:
            from vision.region_detectors.investment_plates import read_plates_from_afar
            plates = [p.centre for p in read_plates_from_afar(frame) if p.whole]
        except Exception as exc:                     # noqa: BLE001 — the reckoning stands
            logger.debug(f"[route] plates not read: {exc}")
            return
        if len(plates) < _MIN_VOTES:
            return
        m = _REANCHOR
        where = [w for w in (self._predict(n, frame) for n in sd.all_ports())
                 if -m < w[0] < frame.width + m and -m < w[1] < frame.height + m]

        def support(o):
            hits = []
            for px, py in plates:
                d = [(px - wx - o[0], py - wy - o[1]) for wx, wy in where]
                d = [e for e in d if abs(e[0]) <= _REANCHOR_SPREAD and abs(e[1]) <= _REANCHOR_SPREAD]
                if d:
                    hits.append(min(d, key=lambda e: e[0] ** 2 + e[1] ** 2))
            return hits

        pairs = sorted(((px - wx, py - wy) for px, py in plates for wx, wy in where
                        if abs(px - wx) <= m and abs(py - wy) <= m),
                       key=lambda o: o[0] ** 2 + o[1] ** 2)
        best, hits = None, []
        for o in pairs:
            h = support(o)
            if len(h) > len(hits):
                best, hits = o, h
        if best is None or len(hits) < max(_MIN_VOTES, 0.4 * len(plates)):
            logger.info(f"[route] the ports in view do not agree where the map is "
                        f"({len(hits)} of {len(plates)})")
            return
        import statistics
        mx = best[0] + statistics.median(e[0] for e in hits)
        my = best[1] + statistics.median(e[1] for e in hits)
        logger.info(f"[route] {len(hits)} of {len(plates)} ports in view put the reckoning off by "
                    f"({mx:.0f},{my:.0f}): corrected")
        self._shift((mx, my))

    def _did(self, goal, what) -> ActivityResult:
        return ActivityResult(WORKING, {"did": what, "stops": len(self.stops)}, detail=str(goal))


def _quiet_start(frame, els, finger) -> Tuple[int, int]:
    """Where the finger goes down for a drag: the spot nearest the usual one with nothing under it.
    The planner takes a touch on a port's castle as a tap, so a drag begun there adds the port and
    moves nothing; the drags after it then took hold of that stop and pulled it along the coast
    (live 2026-12-17). A castle stands over its number, so the clearance reaches up."""
    w, h = frame.width, frame.height
    dx, dy = finger
    home = (w / 2 - dx / 2, h / 2 - dy / 2)
    marks = [e for e in els if e.x2 - e.x1 < 400 and e.y2 - e.y1 < 300]
    near = _marks_nearby(frame)

    def clear(x, y) -> bool:
        if near is not None and near[min(int(y) // 4, near.shape[0] - 1),
                                     min(int(x) // 4, near.shape[1] - 1)]:
            return False
        return all(not (e.x1 - _CLEAR <= x <= e.x2 + _CLEAR
                        and e.y1 - _CLEAR - _lower() <= y <= e.y2 + _CLEAR) for e in marks)

    def inside(x, y) -> bool:
        return all(0.1 * w <= px <= 0.9 * w and 0.14 * h <= py <= 0.82 * h
                   for px, py in ((x, y), (x + dx, y + dy)))

    spots = sorted(((home[0] + 40 * i, home[1] + 40 * j) for i in range(-12, 13)
                    for j in range(-8, 9)),
                   key=lambda p: (p[0] - home[0]) ** 2 + (p[1] - home[1]) ** 2)
    spot = next((p for p in spots if inside(*p) and clear(*p)), home)
    return round(spot[0]), round(spot[1])


def _marks_nearby(frame):
    """Where on the map a touch would land on or near something drawn on it, at a quarter scale.
    OmniParser misses most of them: a castle, a village's house, a red '4' plate. What they share
    and the terrain and the cloud do not is white drawn sharply against dark, a 7 px window
    spanning over 110 levels of grey (measured 2026-12-17: the cloud, none)."""
    try:
        import numpy as np
        from PIL import Image, ImageFilter
        grey = frame.convert("L")
        span = (np.asarray(grey.filter(ImageFilter.MaxFilter(7))).astype(int)
                - np.asarray(grey.filter(ImageFilter.MinFilter(7))).astype(int))
        mark = (np.asarray(frame.convert("RGB")).min(axis=2) > 185) & (span > 110)
        small = Image.fromarray((mark * 255).astype(np.uint8)).reduce(4)
        reach = 2 * (_CLEAR // 4) + 1
        return np.asarray(small.filter(ImageFilter.MaxFilter(reach))) > 0
    except Exception as exc:                         # noqa: BLE001 — OmniParser's boxes remain
        logger.debug(f"[route] marks not read: {exc}")
        return None


def _limit(goal, name) -> float:
    """The longest leg there may be to `name`: to a village, with the days back to a harbour kept."""
    from brain.route_stops import days_to_a_harbour, is_village
    return goal.leg_days - days_to_a_harbour(name) if is_village(name) else goal.leg_days


def _unchanged(before, frame) -> bool:
    """Is the map just as it was before a zoom?"""
    from vision.region_detectors.map_shift import map_shift
    moved = map_shift(before, frame)
    return moved is not None and max(map(abs, moved)) < 20


def _inside(at, frame, box) -> bool:
    return (frame.width * box[0] <= at[0] <= frame.width * box[2]
            and frame.height * box[1] <= at[1] <= frame.height * box[3])


def _lower() -> int:
    from brain.activities.world_map import _LOWER_FROM_AFAR
    return _LOWER_FROM_AFAR


def step(planning: RoutePlanning, act, goal, frame, els) -> ActivityResult:
    """One step of PlanRoute on whatever of the map is up."""
    from vision.region_detectors import route_planner as rp
    card = planning.on_card(goal, frame, els)
    if card is not None:
        return card
    if rp.is_open(els):
        return planning.on_planner(act, goal, frame, els)
    if not act._ensure_tab("route", goal):
        return ActivityResult(UNREAD, {"tab": "route"}, detail="could not select the Route tab")
    if act._tick_frame is None:                    # the tab changed under us: look again
        return ActivityResult(WORKING, {"did": "selected the Route tab"}, detail=str(goal))
    return planning.on_list(goal, els, frame)
