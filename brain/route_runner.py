"""The task runner for a long voyage: plan it in the game's route planner, then sail it. PASSIVE.

User, 2026-12-17: the game can plan a voyage with a resupply at every stop, up to 20 a day, so a
voyage longer than the supplies is one route, not a chain of legs the bot sails one by one. The
resupplies happen at sea as the fleet passes each port; it does not put in.

    where is the fleet?   -> ArriveAshore     (once, when no screen has named the port)
    which way?            -> PlanRoute        the world map, Route tab
    sail it               -> SailRunner       the saved route, or the port itself when one leg will do
    there?                -> the port the fleet comes ashore in, against `to`
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from loguru import logger

from brain.activities.route_planner import PlanRoute
from brain.activities.sea import ArriveAshore
from brain.dispatcher import BLOCKED, FINISHED
from brain.sail_runner import ARRIVED, SailRunner, _same_place

UNDER_WAY = "under-way"
DONE = "done"
FAILED = "failed"
_AT_SEA = ("sea", "sea_cinematic")


@dataclass
class RouteRunner:
    to: str
    leg_days: float = 12
    plan_only: bool = False            # save the route, do not sail it

    status: str = UNDER_WAY
    reason: str = ""
    route: Optional[str] = None
    stops: list = field(default_factory=list)

    _pending: Any = None
    _voyage: Optional[SailRunner] = None
    _here: Optional[str] = None
    _asked_where: bool = False

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        where = getattr(state, "state", None)
        if where in _AT_SEA:
            self._here = None
        elif getattr(state, "port", None):
            self._here = state.port

        if isinstance(self._pending, PlanRoute):
            self._absorb_the_plan(result)
            result = None
        elif isinstance(self._pending, ArriveAshore) and (
                self._here or getattr(result, "status", None) in (FINISHED, BLOCKED)):
            self._pending, result = None, None

        if self._voyage is not None:
            goal = self._voyage.next_goal(result, state)
            if goal is not None:
                return goal
            return self._voyage_over()

        if self.status != UNDER_WAY:
            return None
        if self._pending is None:
            if not self._here and not self._asked_where:
                self._asked_where = True
                self._pending = ArriveAshore("finding out which port this is")
                return self._pending
            if not self._here:
                return self._end(FAILED, "a route is planned from a port, and the fleet is in none")
            if _same_place(self._here, self.to):
                return self._end(DONE, f"already at {self.to}")
            self._pending = PlanRoute(to=self.to, origin=self._here, leg_days=self.leg_days)
        return self._pending

    def _absorb_the_plan(self, result) -> None:
        status = getattr(result, "status", None)
        seen = getattr(result, "observed", None) or {}
        if status == BLOCKED:
            self._pending = None
            self._end(FAILED, f"the route could not be planned: {getattr(result, 'detail', '')}")
            return
        if status != FINISHED:
            return
        self._pending = None
        self.route, self.stops = seen.get("route"), list(seen.get("stops") or ())
        logger.info(f"[route] {self.route or 'no route'}: {' -> '.join(self.stops)}")
        if self.plan_only:
            self._end(DONE, f"route {self.route!r} saved" if self.route else
                      f"{self.to} is one leg away")
            return
        self._voyage = (SailRunner(self.route, kind="route") if self.route
                        else SailRunner(self.to))

    def _voyage_over(self) -> None:
        voyage, self._voyage = self._voyage, None
        if voyage.status != ARRIVED:
            return self._end(FAILED, voyage.reason or "the voyage did not arrive")
        if not _same_place(voyage.port, self.to):
            return self._end(FAILED, f"ashore at {voyage.port}, not {self.to}")
        return self._end(DONE, f"arrived at {self.to}")

    def _end(self, status: str, why: str) -> None:
        self.status, self.reason = status, why
        logger.info(f"[route] {status}: {why}")
        return None
