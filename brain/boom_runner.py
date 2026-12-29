"""The end of a voyage to a boom: is it still on, and then sell, and only at the boom's price.

A boom ends when the port has bought its amount, and many fleets sail for it (user, 2026-12-27). So
it is looked at again with the goods aboard, before the last voyage, and the sale itself asks for the
price index on the tile. When it is over the goods stay aboard.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from loguru import logger

from brain import boom_watch
from brain.activities.market import SellHold
from brain.activities.world_map import CheckForBoom
from brain.dispatcher import BLOCKED, FINISHED
from memory.places import fold_name

RUNNING, DONE, FAILED = "running", "done", "failed"

# A boom sells at 1,450% to 1,900%; the best bazaar so far was 211%.
MIN_INDEX = 500


@dataclass
class BoomStillOn:
    """DONE when the boom is on and worth the voyage left. Else FAILED, but never at sea: `harbour`
    is the voyage to a port, for a fleet that is at a village, where there is no supply."""
    port: str
    good: str
    days: Optional[float] = None
    legs: int = 1               # two when the voyage goes through a canal
    harbour: Any = None
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    status: str = RUNNING
    reason: str = ""
    _asked: bool = False
    _over: str = ""

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        if self.status != RUNNING:
            return None
        if self._over:
            return self._to_the_harbour(result, state)
        if not self._asked:
            self._asked = True
            return CheckForBoom()
        status = getattr(result, "status", None)
        if status not in (FINISHED, BLOCKED):
            return CheckForBoom()
        if status == BLOCKED:
            # NOBODY COULD READ IT, which is not "it is over". The tile's index still guards the sale.
            logger.warning("[boom] the notice could not be read — sailing on")
            self.status = DONE
            return None
        why = self._why_not((getattr(result, "observed", None) or {}).get("boom"))
        if why is None:
            self.status = DONE
            return None
        self._over = f"{why} — the {self.good} stays aboard, unsold"
        logger.warning(f"[boom] {self._over}")
        return self._to_the_harbour(None, state)

    def _why_not(self, boom: Optional[dict]) -> Optional[str]:
        if not boom or fold_name(boom["port"]) != fold_name(self.port) \
                or fold_name(boom["good"]) != fold_name(self.good):
            return f"the {self.good} boom in {self.port} is over"
        now, left = self.clock(), boom.get("left")
        started = boom_watch.start_of(now)
        if left is None or started is None or self.days is None:
            return None
        arrive = now + boom_watch.sailing_time(self.days, self.legs)
        then = boom_watch.left_on_arrival(started, now, left, arrive)
        logger.info(f"[boom] {left}% is left in {self.port}, about {max(0, then):.0f}% on arrival")
        return None if then > 0 else \
            f"{self.port} has {left}% left and will have bought its fill before the fleet arrives"

    def _to_the_harbour(self, result, state) -> Optional[Any]:
        goal = self.harbour.next_goal(result, state) if self.harbour is not None else None
        if goal is None:
            self.status, self.reason = FAILED, self._over
        return goal


@dataclass
class BoomSale:
    port: str
    good: str
    status: str = RUNNING
    reason: str = ""
    _asked: bool = False

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        if self.status != RUNNING:
            return None
        goal = SellHold(only=(self.good,), min_index=MIN_INDEX)
        status = getattr(result, "status", None)
        if not self._asked or status not in (FINISHED, BLOCKED):
            self._asked = True
            return goal
        if (getattr(result, "observed", None) or {}).get("sold"):
            self.status, self.reason = DONE, f"sold at the boom in {self.port}"
            logger.info(f"[boom] {self.reason}")
            return None
        self.status = FAILED
        self.reason = (f"{self.port} does not pay a boom's price for {self.good} "
                       f"({getattr(result, 'detail', '') or 'it is over'}) — it stays aboard, unsold")
        logger.warning(f"[boom] {self.reason}")
        return None
