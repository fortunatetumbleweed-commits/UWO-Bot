"""Selling at a bazaar: arrive, find out when it opens, wait in port, sell while it is on.

A bazaar lifts one CATEGORY of goods in one city for an hour (user, 2026-12-27: "the bot will do a
run and arrive before the bazaar time, and sell during the bazaar"). This runner takes over once
the fleet is ashore at the selling port, and asks for one thing at a time:

    LookAtGood          what category is the cargo? The Sell page says; nothing else does.
    ReadEventSchedule   when is that category's bazaar here? Korean times, read timezone-aware.
    WaitAshore          stand in port until it opens.
    SellHold(min_index) sell that good, and only at bazaar prices.

IT NEVER SELLS AT THE ORDINARY PRICE. The command asked for the bazaar, and a sale cannot be
undone: with no bazaar listed, one too far off, or one that closes first, the goods stay aboard and
`reason` says why. The clock says the window should be open; the price index says that it is. Both
are needed.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from loguru import logger

from brain import strategy_advice, strategy_questions
from brain.activities.market import LookAtGood, SellHold
from brain.activities.port import WaitAshore
from brain.activities.world_map import ReadEventSchedule
from brain.dispatcher import BLOCKED, FINISHED

RUNNING = "running"
DONE = "done"
FAILED = "failed"

# An ordinary market sits near 100%; a bazaar tile measured 211% (Bremen, 2026-08-24).
MIN_INDEX = 150
MAX_WAIT = timedelta(hours=3)            # user, 2026-12-27: further off than this is not waited for
_AFTER_OPENING = timedelta(seconds=30)   # the phone's clock and the game's need not agree
_LOOK_AGAIN = timedelta(seconds=75)      # the window is open and the price is not up yet


def _fold(name: Any) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(name or ""))
                   if unicodedata.category(c) != "Mn").strip().casefold()


@dataclass
class BazaarSale:
    port: str
    good: str
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    listed_until: Optional[float] = None     # the bazaar the run was planned for closes then

    status: str = RUNNING
    reason: str = ""

    _pending: Any = None
    _category: str = ""
    _event: Any = None
    _asked: list = field(default_factory=list)

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        if self.status != RUNNING:
            return None
        if self._pending is None:
            self._advice("event or market", strategy_questions.event_or_market)
            return self._ask(LookAtGood(self.good))
        status = getattr(result, "status", None)
        observed = getattr(result, "observed", None) or {}
        if status == BLOCKED:
            return self._keep(getattr(result, "detail", "") or f"{self._pending} was refused")
        if status != FINISHED:
            return self._pending

        if isinstance(self._pending, LookAtGood):
            self._category = str(observed.get("category") or "")
            if not self._category:
                return self._keep(f"no {self.good} with a readable category on the Sell page")
            if observed.get("index"):
                self._advice("sell or schedule", strategy_questions.sell_or_schedule,
                             index=observed["index"], least=MIN_INDEX)
            return self._ask(ReadEventSchedule())
        if isinstance(self._pending, ReadEventSchedule):
            return self._plan(observed.get("events") or ())
        if isinstance(self._pending, SellHold):
            if observed.get("sold"):
                self.status = DONE
                self.reason = f"sold at the {self._category} bazaar in {self.port}"
                logger.info(f"[bazaar] {self.reason}")
                self._came_of()
                return None
            return self._wait_until(self.clock() + _LOOK_AGAIN)
        return self._sell()                                      # the wait is over

    def _advice(self, kind: str, question: Callable[..., dict], **known) -> None:
        """Claude's view of it, asked and written down; what is done next does not depend on it."""
        now = self.clock()
        until = (datetime.fromtimestamp(self.listed_until, timezone.utc)
                 if self.listed_until else None)
        self._asked.append(strategy_advice.ask(kind, lambda: question(
            good=self.good, port=self.port, now=now, listed_until=until, **known)))

    def _came_of(self) -> None:
        for ident in self._asked:
            strategy_advice.came_of(ident, self.reason)

    # ── the decisions ────────────────────────────────────────────────────────
    def _plan(self, events) -> Optional[Any]:
        now = self.clock()
        here = [e for e in events if _fold(e.city) == _fold(self.port)
                and _fold(e.goods) == _fold(self._category)
                and _fold(e.kind) in ("bazaar", "event")         # "event": the badge was not read
                and e.start and e.end and e.end > now]
        if not here:
            return self._keep(f"no {self._category} bazaar is listed for {self.port}")
        self._event = min(here, key=lambda e: e.start)
        opens_in = self._event.start - now
        logger.info(f"[bazaar] {self._category} at {self.port}: "
                    f"{self._event.start.astimezone():%m-%d %H:%M}-"
                    f"{self._event.end.astimezone():%H:%M} local time, "
                    + (f"opens in {opens_in.total_seconds() / 60:.0f} min"
                       if opens_in > timedelta(0) else "open now"))
        if opens_in > MAX_WAIT:
            return self._keep(f"the {self._category} bazaar at {self.port} opens in "
                              f"{opens_in.total_seconds() / 3600:.1f} h, past the "
                              f"{MAX_WAIT.total_seconds() / 3600:g} h the fleet waits")
        if opens_in > timedelta(0):
            return self._wait_until(self._event.start + _AFTER_OPENING)
        return self._sell()

    def _wait_until(self, when: datetime) -> Optional[Any]:
        if when >= self._event.end:
            return self._keep(f"the {self._category} bazaar at {self.port} closed before the "
                              f"price reached {MIN_INDEX}%")
        return self._ask(WaitAshore(until=when.timestamp(),
                                    why=f"the {self._category} bazaar at {self.port}"))

    def _sell(self) -> Optional[Any]:
        if self.clock() >= self._event.end:
            return self._keep(f"the {self._category} bazaar at {self.port} is over")
        return self._ask(SellHold(only=(self.good,), min_index=MIN_INDEX))

    def _ask(self, goal: Any) -> Any:
        self._pending = goal
        return goal

    def _keep(self, why: str) -> None:
        self.status, self.reason = FAILED, f"{why} — the {self.good} stays aboard, unsold"
        logger.warning(f"[bazaar] {self.reason}")
        self._came_of()
        return None
