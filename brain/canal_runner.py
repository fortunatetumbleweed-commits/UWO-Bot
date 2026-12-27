"""The task runner for getting through a canal. PASSIVE.

    not at its near end?  -> the voyage there    SailRunner, or RouteRunner when it is a long one
    cross                 -> UseCanal            the Immigration Office
    across?               -> ArriveAshore        the name of the port the fleet is in

A confirmed crossing is not an arrival. The first loading screen still names the port being LEFT,
so only the far port's own overworld says the fleet is through.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loguru import logger

from brain.activities.immigration import UseCanal
from brain.activities.sea import ArriveAshore
from brain.canals import Crossing
from brain.dispatcher import BLOCKED, FINISHED
from brain.sail_runner import ARRIVED, SailRunner, _same_place

UNDER_WAY = "under-way"
CROSSED = "crossed"
REFUSED = "refused"           # at the near end, and not going through: the voyage goes by sea
FAILED = "failed"             # never got to the canal, or nobody can say where the fleet is
_LOOKS = 8                    # at the far port's name: two loading screens and an animation first
_TRIES = 2


@dataclass
class CanalRunner:
    way: Crossing
    here: str
    leg_days: float = 12
    keep: bool = False

    status: str = UNDER_WAY
    reason: str = ""

    _voyage: Any = None
    _pending: Any = None
    _looks: int = 0
    _tries: int = 0

    def next_goal(self, result, state):
        if self.status != UNDER_WAY:
            return None
        if self._voyage is None and self._pending is None:
            if _same_place(self.here, self.way.enter):
                return self._cross()
            self._voyage, result = self._voyage_there(), None
        if self._voyage is not None:
            goal = self._voyage.next_goal(result, state)
            if goal is not None:
                return goal
            voyage, self._voyage = self._voyage, None
            port = getattr(voyage, "port", None)
            if voyage.status not in (ARRIVED, "done") or (
                    port and not _same_place(port, self.way.enter)):
                return self._end(FAILED, voyage.reason or f"ashore at {port}, not {self.way.enter}")
            return self._cross()

        status = getattr(result, "status", None)
        if isinstance(self._pending, UseCanal):
            if status == BLOCKED:
                return self._end(REFUSED, getattr(result, "detail", "") or "the canal was refused")
            if status == FINISHED:
                self._looks = 0
                return self._look()
            return self._pending
        port = getattr(state, "port", None)
        if port and _same_place(port, self.way.leave):
            return self._end(CROSSED, f"through the canal to {self.way.leave}")
        if port and _same_place(port, self.way.enter) and status == FINISHED:
            if self._tries < _TRIES:
                logger.info(f"[canal] still at {port} — the crossing did not take")
                return self._cross()
            return self._end(REFUSED, f"still at {port} after {self._tries} crossings")
        if status in (FINISHED, BLOCKED):
            if self._looks >= _LOOKS:
                return self._end(FAILED, "crossed, and no port name could be read after it")
            return self._look()
        return self._pending

    def _voyage_there(self):
        from brain.route_runner import RouteRunner
        from brain.route_stops import position
        from brain.sea_distance import sailing_days
        a, b = position(self.here), position(self.way.enter)
        days = sailing_days(a, b) if a and b else None
        if days is not None and days > self.leg_days:
            return RouteRunner(to=self.way.enter, leg_days=self.leg_days, keep=self.keep,
                               canals=False)
        return SailRunner(self.way.enter)

    def _cross(self):
        self._tries += 1
        self._pending = UseCanal(to=self.way.leave)
        return self._pending

    def _look(self):
        self._looks += 1
        self._pending = ArriveAshore(f"through the canal to {self.way.leave}? (look {self._looks})")
        return self._pending

    def _end(self, status: str, why: str) -> None:
        self.status, self.reason = status, why
        logger.info(f"[canal] {status}: {why}")
        return None
