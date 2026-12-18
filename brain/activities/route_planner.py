"""Plan a voyage in the game's own route planner, and save it. Worked by `WorldMapActivity`.

User, 2026-12-17: the game can plan a long voyage with a resupply at every stop, "but the route
planning is purely based on swiping, searching for port is not supported". So a stop is added the
way a hand adds it: the map is moved until the port is in view and its castle is tapped.

ONE ACTION A STEP, and each is checked on the next: a tapped castle must bring the yellow disc of a
new stop up where the castle was; a leg drawn RED (the fleet cannot sail it) or longer than the
supplies is taken back with Undo, and the next port is tried. Which port to try comes from the chart
(`brain.route_stops`); whether it can be reached comes from the game.

THE FEWEST STOPS (user): the 20 under "Remaining Supply Count" is how many resupplies the game makes
in a DAY, so each leg goes as far as the supplies allow.

THE SLOT. A route is saved into the list's one `Empty Slot`. The "+" rows under it buy a slot for
1,400 RED GEMS and are never touched. With no empty slot, a route THIS BOT saved is deleted to free
it (they are listed in `bot_routes.json`); a route the user saved never is.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Tuple

from loguru import logger

from brain.dispatcher import BLOCKED, FINISHED, UNREAD, WORKING, ActivityResult

_BOT_ROUTES = Path(__file__).resolve().parents[2] / "memory" / "knowledge" / "world_map" / "bot_routes.json"

# Where on the map a castle may be tapped: clear of the buttons, the left-hand list and buttons, the
# supply readout top right and the legend bottom right. Fractions of the frame.
_SAFE = (0.13, 0.17, 0.78, 0.80)
_SAME_PLACE = 15               # px: a disc no further than this from the last one has not moved
_ON_ITS_CASTLE = 45            # px: a new disc this near the castle tapped is that port's
_SNAP = 40                     # px: a plate this near where the chart puts a port is that port's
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


@dataclass(frozen=True)
class PlanRoute:
    """Plan and save a route from `origin`, where the fleet is, to `to`, no leg longer than
    `leg_days`. FINISHED carries the saved route's name, or None when `to` is a single leg away
    and needs no route."""
    to: str
    origin: str = ""
    leg_days: float = 12
    kind: str = "route"                # the tab the route list is on

    @property
    def where(self) -> str:
        return self.to

    def __str__(self) -> str:
        return f"plan a route to {self.to}, no leg over {self.leg_days:g} days"

    @property
    def reached_by(self) -> str:
        return ("tapping Empty Slot in the Route tab's list, then the castle of each stop in turn on "
                "the map, then Save and OK")


def bot_routes() -> List[str]:
    try:
        return list(json.loads(_BOT_ROUTES.read_text()).get("routes", []))
    except (OSError, ValueError):
        return []


def _write_bot_routes(names: List[str]) -> None:
    _BOT_ROUTES.write_text(json.dumps({
        "why": "Routes this bot saved in the game's route list. Only these may be deleted to free "
               "the slot for a new one; the user's own routes never are.",
        "routes": sorted(set(names))}, indent=2) + "\n")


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
    def on_list(self, goal, els) -> ActivityResult:
        from actions import ui
        from vision.region_detectors import route_planner as rp
        rows = rp.route_rows(els)
        names = [n for n, _ in rows]
        if self.direct:
            return ActivityResult(FINISHED, {"route": None, "stops": [goal.to]},
                                  detail=f"{goal.to} is one leg away: no route is needed")
        if self.saved and not (self.name and any(n.lower() == self.name.lower() for n in names)):
            # The card's name went unread (live 2026-12-17): the route saved is the row that was
            # not there when the planner was opened.
            new = [n for n in names if n not in self.before and not n.lower().startswith("empty")]
            if len(new) == 1:
                self.name = new[0]
        if self.name and any(n.lower() == self.name.lower() for n in names):
            _write_bot_routes(bot_routes() + [self.name])
            logger.info(f"[route] saved {self.name!r}: {' -> '.join(self.stops)} "
                        f"({', '.join(f'{d}d' for d in self.days)})")
            return ActivityResult(FINISHED, {"route": self.name, "stops": list(self.stops),
                                             "days": list(self.days)},
                                  detail=f"route {self.name!r} to {goal.to} saved")
        if self.deleting and rp.empty_slot(els) is not None and self.deleting not in names:
            _write_bot_routes([n for n in bot_routes() if n != self.deleting])
            self.deleting = None
        empty = rp.empty_slot(els)
        if empty is not None:
            self.entries += 1
            if self.entries > _MAX_ENTRIES:
                return ActivityResult(BLOCKED, {}, detail="Empty Slot does not open the planner")
            self.before = names
            ui.tap_element(empty, why="route: plan a new route in the empty slot")
            return self._did(goal, "opened the route planner")
        ours = [(n, e) for n, e in rows if n in bot_routes()]
        if ours and not self.deleting:
            name, row = ours[-1]
            self.deleting = name
            # The bin is the last thing on its row; nothing names it.
            ui.tap_at(row.x2 - 38, row.cy, why=f"route: delete {name!r}, saved by this bot, to "
                                               "free its slot")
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
        if self.stops and self.stops[-1] == goal.to:
            if len(self.stops) == 1:
                cancel = rp.buttons(els).get("cancel")
                if cancel is None:
                    return ActivityResult(UNREAD, {}, detail="the planner's Cancel is not in view")
                self.direct = True
                ui.tap_element(cancel, why=f"route: {goal.to} is one leg away, no route is needed")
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

        from brain.route_stops import next_stops
        refused = self.refused.setdefault(here, [])
        options = next_stops(here, goal.to, goal.leg_days, refused, self.reach.get(here))
        if not options or len(refused) >= _MAX_TRIES:
            return ActivityResult(BLOCKED, {"stops": list(self.stops), "refused": refused},
                                  detail=f"no port within {goal.leg_days:g} days of {here} brings "
                                         f"{goal.to} nearer")
        name = options[0]
        plate = self._predict(name, frame)
        box = _ANYWHERE if self.at_edge else _SAFE
        x1, y1 = frame.width * box[0], frame.height * box[1]
        x2, y2 = frame.width * box[2], frame.height * box[3]
        if not (x1 <= plate[0] <= x2 and y1 <= plate[1] <= y2):
            return self._drag_towards(goal, name, plate, frame, els)
        self.drags, self.at_edge = 0, False
        plate = self._snap(plate, frame)
        castle = (round(plate[0]), round(plate[1]) - _lower())
        self.trying, self.misses, self.unread = (name, castle), 0, 0
        ui.tap_at(*castle, why=f"route: add {name} as stop {len(self.stops) + 1}")
        return self._did(goal, f"tapped {name}'s castle")

    # ── each tap, checked ────────────────────────────────────────────────────
    def _judge(self, goal, frame, els) -> ActivityResult:
        from actions import ui
        from vision.region_detectors import route_planner as rp
        name, castle = self.trying
        disc = rp.last_disc(frame)
        if disc is None or _near(disc, self.last, _SAME_PLACE):
            self.misses += 1
            if self.misses < _MAX_MISSES:
                ui.tap_at(*castle, why=f"route: add {name}, the last tap added nothing")
                return self._did(goal, f"tapped {name}'s castle again")
            return self._pass_over(goal, name, "tapping its castle added no stop")
        if not _near(disc, castle, _ON_ITS_CASTLE):
            return self._take_back(goal, name, f"the stop went in at {disc}, not on its castle "
                                               f"at {castle}", els, disc)
        days, sailable = rp.leg_days(frame, disc), rp.leg_is_sailable(frame, disc)
        if days is None and sailable is not False and self.unread < 1:
            self.unread += 1
            return ActivityResult(WORKING, {"did": f"looking again at the days to {name}",
                                            "stops": len(self.stops)}, detail=str(goal))
        if sailable is False:
            return self._take_back(goal, name, "its leg is drawn red: the fleet cannot sail it",
                                   els, disc)
        if days is None or days > goal.leg_days:
            if days:
                from brain.route_stops import reach_from
                here = self.stops[-1] if self.stops else goal.origin
                reach = reach_from(here, name, days, goal.leg_days)
                # Days far off the chart's say the stop is some other port: learn nothing from it.
                if reach is not None and 0.5 <= goal.leg_days / reach <= 1.3:
                    self.reach[here] = min(reach, self.reach.get(here, reach))
            return self._take_back(goal, name, f"its leg is {days} days, over {goal.leg_days:g}",
                                   els, disc)
        from brain.sea_distance import port_position
        self.stops.append(name)
        self.days.append(days)
        self.last, self.trying = disc, None
        self.anchor = ((disc[0], disc[1] + _lower()), port_position(name))
        logger.info(f"[route] stop {len(self.stops)}: {name}, {days} days")
        return self._did(goal, f"took {name} as stop {len(self.stops)}, {days} days")

    def _take_back(self, goal, name, why, els, at=None) -> ActivityResult:
        from actions import ui
        from vision.region_detectors import route_planner as rp
        logger.info(f"[route] not {name}: {why}")
        self.refused.setdefault(self.stops[-1] if self.stops else goal.origin, []).append(name)
        self.trying = None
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

    def _pass_over(self, goal, name, why) -> ActivityResult:
        logger.info(f"[route] not {name}: {why}")
        self.refused.setdefault(self.stops[-1] if self.stops else goal.origin, []).append(name)
        self.trying = None
        return self._did(goal, f"passed over {name}")

    # ── where a port is on the screen ────────────────────────────────────────
    def _predict(self, name, frame) -> Tuple[float, float]:
        """Where `name`'s number is drawn, from the last place both the screen and the chart
        agree on. The world wraps east to west, so the short way round is taken."""
        from brain import sea_distance as sd
        from brain.activities.world_map import _ONE_LEVEL_OUT, _PX_PER_UNIT
        (sx, sy), (cx, cy) = self.anchor
        px, py = sd.port_position(name)
        width = sd.world_width()
        dx = (px - cx + width / 2) % width - width / 2
        k = _PX_PER_UNIT * _ONE_LEVEL_OUT
        return sx + dx * k, sy + (py - cy) * k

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
    return planning.on_list(goal, els)
