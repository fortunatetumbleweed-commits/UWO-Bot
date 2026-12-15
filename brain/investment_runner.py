"""The task runner for the investment run: every low port in sight, the nearest first. PASSIVE.

User, 2026-12-12: *"it opens the world map, look for the nearest port that is below 1000, if
found, the bot will sail to it and invest, then repeat until no port in sight is still below
1000."* Design: `docs/investment_run.md`.

One question per consult (Guiding Principle #7), and each answer is a goal with a place (#10):

    which port is low?     -> FindLowPort      the world map
    not there yet          -> SailRunner       map, harbour, sea
    there                  -> Invest           the Bureau
    none left              -> nothing more to ask

THE LIST OF LOW PORTS IS NEVER KEPT: the map is read again after every port (#2). What is kept is
which ports THIS RUN has dealt with, so one it could not fix is passed over and not sailed to
for ever, and where the map showed a port worth a look that then dropped out of view. That is a
place to look at again, never a verdict on it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from loguru import logger

from brain.activities.bureau import Invest
from brain.activities.sea import ArriveAshore
from brain.activities.world_map import FindLowPort
from brain.dispatcher import BLOCKED, FINISHED
from brain.investment import (CLOSED_TO_US, DEFAULT_TARGET, RULE_BROKEN, SPENT_NOT_GAINED,
                              STOPPED, SUCCESS)
from brain.sail_runner import ARRIVED, SailRunner, _same_place

UNDER_WAY = "under-way"
DONE = "done"
FAILED = "failed"

# One port that cannot be reached or invested in is a fact about that port. Two in a row, or a
# map that cannot be read twice, is a fact about this run.
_MAX_FAILURES = 2
_AT_SEA = ("sea", "sea_cinematic")
# Days of sailing a full load lasts, until this run has read it at sea: 13 on all nine voyages of
# 2026-12-13. Two are kept back.
_SUPPLY_DAYS = 13
_SPARE_DAYS = 2


@dataclass
class InvestmentRunner:
    """`max_ports` bounds what one start of the run may pay for (user, 2026-12-12); 0 is no limit,
    for when the user says to go on for as long as a low port can be found (2026-12-13)."""
    target: int = DEFAULT_TARGET
    max_ports: int = 5
    below: int = 1000                  # a port under this is low
    start: str = ""                    # go to this port first, and look round from there
    dry_run: bool = False              # say where it would go: no sailing, no paying

    status: str = UNDER_WAY
    reason: str = ""
    ports: list = field(default_factory=list)      # what came of each, for the report

    _pending: Any = None
    _voyage: Optional[SailRunner] = None
    _bound_for: Optional[str] = None
    _here: Optional[str] = None        # the port underfoot; dies at sea
    _failures: int = 0
    # Ports seen and not chosen, (dx, dy) in map px from the fleet, so they move when it does.
    _left: tuple = ()
    _hop: tuple = (0, 0)               # where the port it is bound for was, the same way
    _from: Optional[str] = None        # the port the voyage left
    _supplies: Optional[int] = None    # the most days of sailing seen aboard
    _too_long: int = 0                 # looks at sea in a row that the supplies would not last
    _going_back: bool = False
    _only_to: str = ""                 # this voyage is made to be there, not to invest there
    _asked_where: bool = False

    # ── the interface the dispatcher uses ────────────────────────────────────
    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        where = getattr(state, "state", None)
        if where in _AT_SEA:
            self._here = None
        elif getattr(state, "port", None):
            self._here = state.port

        if isinstance(self._pending, FindLowPort):
            self._absorb_the_map(result)
            result = None                          # spent; it says nothing about a voyage
        elif isinstance(self._pending, Invest):
            self._absorb_the_bureau(result)
        elif isinstance(self._pending, ArriveAshore) and (
                self._here or getattr(result, "status", None) in (FINISHED, BLOCKED)):
            self._pending, result = None, None

        if self._voyage is not None and self._cannot_last(result):
            return self._voyage.next_goal(None, state)
        if self._voyage is not None:
            goal = self._voyage.next_goal(result, state)
            if goal is not None:
                return goal
            self._voyage_over()

        if self.status != UNDER_WAY:
            return None
        if self._pending is None:
            if self.max_ports and len(self._visited()) >= self.max_ports:
                return self._end(DONE, f"the limit of {self.max_ports} ports is reached")
            if not self._here and not self._asked_where:
                # Started with the map open, so no screen has named the port yet, and the distance
                # by sea is measured from it. Asked once; at sea there may be no answer.
                self._asked_where = True
                self._pending = ArriveAshore("finding out which port this is")
                return self._pending
            start, self.start = self.start, ""
            if start and not (self._here and _same_place(self._here, start)):
                logger.info(f"[investment] going to {start} first")
                self._only_to, self._from, self._too_long = start, self._here, 0
                self._voyage = SailRunner(start)
                return self._voyage.next_goal(None, state)
            self._pending = FindLowPort(below=self.below,
                                        skip=CLOSED_TO_US + tuple(p["port"] for p in self.ports),
                                        left=self._left, origin=self._here or "",
                                        reach=(self._supplies or _SUPPLY_DAYS) - _SPARE_DAYS)
        return self._pending

    # ── updating task status ─────────────────────────────────────────────────
    def _absorb_the_map(self, result) -> None:
        status = getattr(result, "status", None)
        seen = getattr(result, "observed", None) or {}
        if status == BLOCKED:
            self._pending = None
            self._failed(f"the map could not be searched: {getattr(result, 'detail', '')}")
            return
        if status != FINISHED:
            return                                 # still looking, or on the way to the map
        self._pending = None
        port = seen.get("port")
        if port is None:
            unread, beyond = seen.get("unread") or 0, seen.get("beyond") or 0
            self._end(DONE, f"no port in sight is below {self.below:,}"
                      + (f", but {unread} could not be read" if unread else "")
                      + (f"; {beyond} more are further than the supplies last" if beyond else ""))
            return
        if self.dry_run:
            self._record(port, "would sail here and invest", before=seen.get("points"))
            return
        self._left, self._hop = tuple(seen.get("left") or ()), seen.get("at") or (0, 0)
        self._bound_for = port
        if self._here and _same_place(self._here, port):
            self._invest()
            return
        logger.info(f"[investment] next port: {port}")
        self._voyage, self._from, self._too_long = SailRunner(port), self._here, 0

    def _cannot_last(self, result) -> bool:
        """At sea with more days to go than supplies for them: turn back to the port just left.

        THE GAME SAYS BOTH NUMBERS half a minute after leaving (`supply=13d eta=42d` on the way to
        Beirut, live 2026-12-13) and nobody compared them. Twice in a row, since one may be a
        misread. The chart keeps such a port from being chosen; this is for when the chart is wrong.
        """
        seen = getattr(result, "observed", None) or {}
        eta, supply = seen.get("eta_days"), seen.get("supply_days")
        if supply is not None:
            self._supplies = max(self._supplies or 0, supply)
        if self._going_back or eta is None or supply is None:
            return False
        self._too_long = self._too_long + 1 if eta > supply else 0
        if self._too_long < 2 or not self._from:
            return False
        why = f"{eta} days away with supplies for {supply}; going back to {self._from}"
        self._record(self._only_to or self._bound_for, f"not reached: {why}")
        self._left, self._going_back, self._only_to = (), True, ""
        self._voyage = SailRunner(self._from)
        return True

    def _voyage_over(self) -> None:
        voyage, self._voyage = self._voyage, None
        if self._going_back:
            self._going_back = False
            if voyage.status != ARRIVED:
                self._end(FAILED, f"could not get back to {self._from}: {voyage.reason}")
            return
        if self._only_to:
            port, self._only_to = self._only_to, ""
            if voyage.status != ARRIVED:
                self._end(FAILED, f"could not get to {port}: {voyage.reason}")
            return
        # Measured from a place the fleet is no longer at. Arrived, they are this much nearer or
        # further; anywhere else, nobody knows.
        left, self._left = self._left, ()
        landed = voyage.port or self._here
        if voyage.status != ARRIVED:
            self._record(self._bound_for, f"not reached: {voyage.reason or 'the leg ended'}")
            self._failed(voyage.reason)
        elif landed and not _same_place(landed, self._bound_for):
            # NOT THE PORT THE MAP JUDGED. Paying here would be paying for a port nobody chose.
            self._record(self._bound_for, f"not reached: the fleet is at {landed}")
            self._failed(f"sailed for {self._bound_for}, arrived at {landed}")
        else:
            self._left = tuple((x - self._hop[0], y - self._hop[1]) for x, y in left)
            self._invest()

    def _invest(self) -> None:
        self._pending = Invest(self.target, port=self._bound_for or "")

    def _absorb_the_bureau(self, result) -> None:
        status = getattr(result, "status", None)
        if status not in (FINISHED, BLOCKED):
            return
        self._pending = None
        seen = getattr(result, "observed", None) or {}
        verdict, why = seen.get("verdict"), getattr(result, "detail", "") or ""
        self._record(self._bound_for, verdict or why or status, before=seen.get("before"),
                     after=seen.get("points"), ducats=seen.get("ducats_spent"), paid=True)
        if verdict in (RULE_BROKEN, SPENT_NOT_GAINED):
            self._end(FAILED, f"{self._bound_for}: money went out against the rules ({verdict})")
        elif verdict == STOPPED:
            self._end(DONE, "no deeds left and ducats at the floor")
        elif status == FINISHED and verdict == SUCCESS:
            self._failures = 0
        else:
            self._failed(f"{self._bound_for}: {why or verdict}")

    def _record(self, port, outcome, *, before=None, after=None, ducats=None,
                paid=False) -> None:
        self.ports.append({"port": port, "outcome": outcome, "before": before, "after": after,
                           "ducats": ducats, "bureau": paid})
        logger.info(f"[investment] {self.line(self.ports[-1])}")

    def _visited(self) -> list:
        return [p for p in self.ports if p["bureau"] or self.dry_run]

    def _failed(self, why: str) -> None:
        self._failures += 1
        logger.warning(f"[investment] {why} ({self._failures}/{_MAX_FAILURES} in a row)")
        if self._failures >= _MAX_FAILURES:
            self._end(FAILED, why)

    def _end(self, status: str, reason: str) -> None:
        self.status, self.reason, self._pending = status, reason, None
        logger.info(f"[investment] {status}: {reason}")

    # ── the report ───────────────────────────────────────────────────────────
    @staticmethod
    def line(p: dict) -> str:
        num = lambda n: "?" if n is None else f"{n:,}"
        points = (f"{num(p['before'])} -> {num(p['after'])} points" if p["bureau"] else
                  f"holds {num(p['before'])}" if p["before"] is not None else "")
        spent = f", {p['ducats']:,} ducats" if p["ducats"] else ""
        return f"{p['port']}: {points}{spent}{' — ' if points else ''}{p['outcome']}"
