"""The barter of a good that takes an amity grade: gifts whenever the grade is not there. PASSIVE.

Round the barter, over one day or two (`brain.two_day_barter`). The barter reads the grade on its own
panel before every round and hands back when it is too low: on arrival, after rounds that lowered it,
and on entering again after the daily reset. Then this asks for gifts, and for the barter again.

Gifts refused, or the blue gems spent: at the last village the bartering is over and the goods made so
far are sailed home. Anywhere else the mission stops, since the later stages cannot be made.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from loguru import logger

from brain.activities.gifting import AmityAtLeast
from brain.dispatcher import BLOCKED, FINISHED
from brain.two_day_barter import DONE, FAILED, RUNNING

_IN_VAIN = 2          # times the grade was reached and the panel still did not have it


@dataclass
class BarterAtAGrade:
    barter: Any                              # the runner of the barter itself
    good: str
    village: str
    grade: str
    last: bool = False                       # no stage after this one
    blue_gems: int = 0                       # the mission's limit for gifts, in all
    spent: int = 0                           # of it, so far
    made_some: bool = False                  # a round was played here, before a restart too
    note: Optional[Callable] = None          # where the two above are kept, for a restart

    status: str = RUNNING
    reason: str = ""
    _gifts: Any = None
    _spent_before: int = 0
    _rounds: int = 0
    _in_vain: int = 0

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        if self.status != RUNNING:
            return None
        status = getattr(result, "status", None)
        seen = getattr(result, "observed", None) or {}
        if self._gifts is not None:
            spent = self._spent_before + (seen.get("blue_gems_spent") or 0)
            if "blue_gems_spent" in seen and spent != self.spent:
                self.spent = spent
                self._keep(gift_gems=spent)
            if status == BLOCKED:
                return self._refused(getattr(result, "detail", "") or "the gifts were refused")
            if status != FINISHED:
                return self._gifts
            self._gifts, result, seen = None, None, {}

        rounds = seen.get("rounds_committed") or 0
        if rounds and rounds != self._rounds:
            self._in_vain = 0
            if not self.made_some:
                self.made_some = True
                self._keep(made_some=True)
        self._rounds = rounds or self._rounds
        if status == FINISHED and seen.get("grade_lost"):
            self._in_vain += 1
            if self._in_vain > _IN_VAIN:
                return self._refused(f"the panel still says {seen['grade_lost']} after the gifts")
            self._spent_before = self.spent
            self._gifts = AmityAtLeast(self.grade, self.village, max(0, self.blue_gems - self.spent))
            logger.info(f"[grade] {self.good} takes {self.grade} and {self.village} is at "
                        f"{seen['grade_lost']}: gifts, for up to {self._gifts.blue_gems:,} blue gems")
            return self._gifts
        goal = self.barter.next_goal(result, state)
        self.status, self.reason = self.barter.status, self.barter.reason
        return goal

    def _refused(self, why: str) -> None:
        why = f"{self.good} takes {self.grade} amity at {self.village}, and {why}"
        if self.last and self.made_some:
            self.status, self.reason = DONE, f"{why}; sailing with what was made"
        else:
            self.status, self.reason = FAILED, f"{why}. The materials are still aboard"
        logger.warning(f"[grade] {self.reason}")
        return None

    def _keep(self, **what) -> None:
        if self.note is not None:
            self.note(**what)
