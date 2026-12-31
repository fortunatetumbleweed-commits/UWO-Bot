"""The task runner for a long voyage: plan it in the game's route planner, then sail it. PASSIVE.

User, 2026-12-17: the game can plan a voyage with a resupply at every stop, up to 20 a day, so a
voyage longer than the supplies is one route, not a chain of legs the bot sails one by one. The
resupplies happen at sea as the fleet passes each port; it does not put in.

    where is the fleet?   -> ArriveAshore     (until a screen names the port)
    shorter by a canal?   -> CanalRunner      through it first, then the rest from the far end
    which way?            -> PlanRoute        the world map, Route tab
    sail it               -> SailRunner       the saved route, or the port itself when one leg will do
    there?                -> the port the fleet comes ashore in, against `to`
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from loguru import logger

from brain.activities.route_planner import (PlanRoute, forget_route, keep_route, kept_route, known_stops,
                                            reserve_route)
from brain.activities.sea import ArriveAshore
from brain.dispatcher import BLOCKED, FINISHED
from brain.sail_runner import ARRIVED, SailRunner, _same_place

UNDER_WAY = "under-way"
DONE = "done"
FAILED = "failed"
_AT_SEA = ("sea", "sea_cinematic")
# How many looks IN A ROW at the port screen, with no name read, before it is called unreadable.
_ARRIVAL_LOOKS = 3
# How many looks for the name of the port a route starts from. The arrival's loading picture, its
# banner and the daily news each cover it, one after the other (Doha, 2026-12-29).
_WHERE_LOOKS = 8


@dataclass
class RouteRunner:
    to: str
    leg_days: float = 12
    plan_only: bool = False            # save the route, do not sail it
    # A task that repeats (user, 2026-12-18): sail the route kept for `to` when there is one, and
    # keep the route planned for it when there is not.
    keep: bool = False
    canals: bool = True                # go through a canal where that is worth it (user, 2026-12-26)
    # Plan and reserve the route a later leg of the mission leaves `leaves_from` by, through exactly
    # these stops. With `plan_only`.
    leaves_from: str = ""
    via: tuple = ()

    status: str = UNDER_WAY
    reason: str = ""
    route: Optional[str] = None
    stops: list = field(default_factory=list)

    _pending: Any = None
    _voyage: Optional[SailRunner] = None
    _canal: Any = None
    _crossed: bool = False
    _here: Optional[str] = None
    _where_looks: int = 0
    _arrival_unread: bool = False     # arrived with no port name read; reading it first
    _arrival_looks: int = 0
    _replanned: bool = False          # a saved route ended elsewhere, and the way was planned again
    _state: Any = None

    def _straight(self) -> SailRunner:
        from brain.route_stops import is_village
        return SailRunner(self.to, kind="village" if is_village(self.to) else "port")

    def _in_the_village(self) -> bool:
        """A village's own screen reports no name, so being in one is the arrival."""
        from brain.route_stops import is_village
        return getattr(self._state, "state", None) == "village" and is_village(self.to)

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        self._state = state
        where = getattr(state, "state", None)
        if where in _AT_SEA:
            self._here = None
        elif getattr(state, "port", None):
            self._here = state.port

        if self._canal is not None:
            goal = self._canal.next_goal(result, state)
            if goal is not None:
                return goal
            self._canal_over()
            result = None

        if isinstance(self._pending, PlanRoute):
            self._absorb_the_plan(result)
            result = None
        elif isinstance(self._pending, ArriveAshore) and (
                self._here or getattr(result, "status", None) in (FINISHED, BLOCKED)):
            self._pending, result = None, None

        if self._arrival_unread and self._pending is None:
            self._arrival_unread = False
            return self._judge_the_arrival(where)

        if (getattr(self._voyage, "kind", None) == "route" and where in _AT_SEA
                and getattr(result, "status", None) == BLOCKED
                and (getattr(result, "observed", None) or {}).get("moving") is False):
            # STOPPED AT SEA ON A ROUTE. Live 2026-12-18 a route ran out on the water off San Juan:
            # sailing it again cannot bring the fleet in, so the port itself is made for.
            logger.info(f"[route] stopped at sea on {self.route!r} — sailing straight to {self.to}")
            self._voyage, result = self._straight(), None

        if self._voyage is not None:
            goal = self._voyage.next_goal(result, state)
            if goal is not None:
                return goal
            return self._voyage_over()

        if self.status != UNDER_WAY:
            return None
        if self._pending is None:
            if not self._here and self._where_looks < _WHERE_LOOKS:
                self._where_looks += 1
                self._pending = ArriveAshore("finding out which port this is")
                return self._pending
            if not self._here:
                return self._end(FAILED, "a route is planned from a port, and the fleet is in none")
            if _same_place(self._here, self.to) and not self.leaves_from:
                return self._end(DONE, f"already at {self.to}")
            self._canal = self._through_a_canal()
            if self._canal is not None:
                return self._canal.next_goal(None, state)
            if self._crossed and self._one_leg_away():
                self._voyage = self._straight()
                return self._voyage.next_goal(None, state)
            kept = (kept_route(self._here, self.to, self.leg_days)
                    if self.keep and not self.plan_only else None)
            if kept:
                logger.info(f"[route] sailing {kept!r}, the route kept for {self.to}")
                self.route, self.stops = kept, known_stops(self._here, self.to)
                self._voyage = SailRunner(kept, kind="route", ends_at=self._route_ends_at())
                return self.next_goal(None, state)
            self._pending = PlanRoute(to=self.to, origin=self._here, leg_days=self.leg_days,
                                      leaves_from=self.leaves_from, stops=tuple(self.via))
        return self._pending

    def _through_a_canal(self):
        """The runner for a canal that shortens the way from here, or None."""
        if not self.canals or self.plan_only:
            return None
        from brain.canal_runner import CanalRunner
        from brain.canals import crossing
        from brain.route_stops import position
        a, b = position(self._here), position(self.to)
        way = crossing(a, b) if a and b else None
        if way is None:
            return None
        by_sea = f"{way.by_sea:.0f}" if way.by_sea is not None else "no way"
        logger.info(f"[route] {self.to} by the canal from {way.enter} to {way.leave}: "
                    f"{way.days:.0f} days of sailing at most, {by_sea} by sea")
        return CanalRunner(way, self._here, leg_days=self.leg_days, keep=self.keep)

    def _canal_over(self) -> None:
        from brain.canal_runner import CROSSED, REFUSED
        canal, self._canal = self._canal, None
        if canal.status == CROSSED:
            self._here, self._crossed = canal.way.leave, True
        elif canal.status == REFUSED:
            # The fleet is at the near end with the canal shut to it: the rest goes by sea.
            logger.warning(f"[route] {canal.reason} — going on to {self.to} by sea")
            self._here, self.canals = canal.way.enter, False
        else:
            self._end(FAILED, canal.reason)

    def _one_leg_away(self) -> bool:
        from brain.route_stops import position
        from brain.sea_distance import sailing_days
        a, b = position(self._here), position(self.to)
        days = sailing_days(a, b) if a and b else None
        return days is not None and days <= self.leg_days

    def _absorb_the_plan(self, result) -> None:
        status = getattr(result, "status", None)
        seen = getattr(result, "observed", None) or {}
        if status == BLOCKED:
            self._pending = None
            self._end(FAILED, f"the route could not be planned: {getattr(result, 'detail', '')}")
            return
        if status != FINISHED:
            return
        origin = self._pending.origin                 # the port the route was planned from
        self._pending = None
        self.route, self.stops = seen.get("route"), list(seen.get("stops") or ())
        logger.info(f"[route] {self.route or 'no route'}: {' -> '.join(self.stops)}")
        if self.leaves_from and self.route:
            reserve_route(self.leaves_from, self.to, self.route, (seen.get("days") or ())[1:])
        elif self.keep and self.route:
            keep_route(origin, self.to, self.route, self._needs(seen.get("days") or ()))
        if self.plan_only:
            self._end(DONE, f"route {self.route!r} saved" if self.route else
                      f"{self.to} is one leg away")
            return
        last = self.stops[-1] if self.stops else self.to
        self._voyage = (SailRunner(self.route, kind="route", ends_at=self._route_ends_at())
                        if self.route
                        else self._straight() if last == self.to else SailRunner(last))

    def _needs(self, days) -> float:
        """The days of supply the longest leg of the route takes, the way back from a village counted."""
        from brain.route_stops import days_to_a_harbour, is_village
        if not days or None in days:
            return self.leg_days
        back = days_to_a_harbour(self.to) if is_village(self.to) else 0.0
        return max(*days, days[-1] + back)

    def _route_ends_at(self) -> str:
        return self.stops[-1] if self.stops else self.to

    def _on_from(self, port: str):
        """Ashore where a route planned a leg short ends: the last leg is sailed straight. None when
        this is not that port."""
        if not self.stops or not _same_place(port, self.stops[-1]):
            return None
        logger.info(f"[route] {port} is where the route ends — sailing straight to {self.to}")
        self.stops, self._voyage = [], self._straight()
        self._arrival_looks = 0
        return self._voyage.next_goal(None, self._state)

    def _voyage_over(self):
        voyage, self._voyage = self._voyage, None
        if voyage.status != ARRIVED and voyage.elsewhere and not self._replanned:
            # NOT THE ROUTE THE BOT SAVED UNDER THAT NAME (2026-12-29). It is somebody else's now, so
            # it is left alone, and the way is planned again.
            logger.warning(f"[route] {voyage.destination!r} ends at {voyage.elsewhere}, not {self.to} — "
                           "planning the way again")
            forget_route(voyage.destination)
            self._replanned, self.route, self.stops = True, None, []
            self._pending = PlanRoute(to=self.to, origin=self._here, leg_days=self.leg_days)
            return self._pending
        if voyage.status != ARRIVED:
            return self._end(FAILED, voyage.reason or "the voyage did not arrive")
        if self._in_the_village():
            return self._end(DONE, f"arrived at {self.to}")
        if voyage.port is None:
            # AN UNREAD NAME IS NOT ANOTHER PORT (2026-12-18). The fleet came in at Kochi on the
            # arrival card, where no port name is read, and this ended the mission with "ashore
            # at None, not Kochi". Go and read it on the overworld, then judge.
            return self._read_the_arrival()
        if not _same_place(voyage.port, self.to):
            return self._on_from(voyage.port) or self._end(FAILED, f"ashore at {voyage.port}, not {self.to}")
        return self._end(DONE, f"arrived at {self.to}")

    def _read_the_arrival(self):
        self._arrival_unread = True
        self._arrival_looks += 1
        self._pending = ArriveAshore(f"reading which port this is: {self.to}? "
                                     f"(look {self._arrival_looks})")
        return self._pending

    def _judge_the_arrival(self, where: Optional[str]):
        if self._in_the_village():
            return self._end(DONE, f"arrived at {self.to}")
        if where != "port_overworld":
            # ANOTHER SCREEN STARTS THE COUNT AGAIN (user, 2026-12-20): a notice over the port is
            # no look at the port, and it is cleared before the name is looked for again.
            self._arrival_looks = 0
        if not self._here and self._arrival_looks < _ARRIVAL_LOOKS:
            # THE ARRIVAL IS STILL PLAYING. Live 2026-12-20 at Hangzhou: the card, the same card
            # again, then a level-up notice, and the mission ended seconds before the port showed.
            return self._read_the_arrival()
        if not self._here:
            return self._end(FAILED, f"ashore after the route to {self.to}, and no port name "
                                     "could be read")
        if not _same_place(self._here, self.to):
            return self._on_from(self._here) or self._end(FAILED, f"ashore at {self._here}, not {self.to}")
        return self._end(DONE, f"arrived at {self.to}")

    def _end(self, status: str, why: str) -> None:
        self.status, self.reason = status, why
        logger.info(f"[route] {status}: {why}")
        return None
