"""Two days' rounds at one village: play today's, wait for the reset, play the new day's.

A village's rounds start again at Korean midnight, and one day of them does not fill the hold (user,
2026-12-29). So the fleet arrives before the reset, plays what is left, waits INSIDE the village, where
supplies do not go down, and plays again after it.

IT HAS TO LEAVE AND ENTER AGAIN. A fleet that stays inside finds the Barter item still disabled. So
which day the village is showing is one comparison, not a flag: was the last entry before the reset,
and is it after it now? That also answers a restart, a late arrival, and a day one that ran past
midnight.

This module holds the two halves: `check_the_times`, asked before anything is bought, and
`TwoDayBarter`, the passive runner of the barter leg.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from loguru import logger

from brain.activities.sea import ClearOfTheVillage, EnterFromTheList
from brain.activities.village import (NEGOTIATED_ROUND_S, Barter, VillageActivity,
                                      WaitInVillage)
from brain.bazaar_runner import MAX_WAIT, _fold
from brain.boom_watch import KST
from brain.dispatcher import BLOCKED, FINISHED

RUNNING, DONE, FAILED = "running", "done", "failed"

# A round can give less than the panel promised at planning time: 400 where 501 was read (user,
# 2026-12-29). Bought for that; what is left over goes on the last round.
LOW_YIELD = 0.8
AFTER_THE_RESET = timedelta(minutes=1)       # the phone's clock and the game's need not agree
ARRIVE_BEFORE = timedelta(minutes=20)        # room for day one's rounds, and for a slow voyage
RE_ENTRY = timedelta(minutes=3)              # by the map alone, 2 min 32 s on 2026-12-29
SELLING = timedelta(minutes=6)               # arrival to sold: 5 min 46 s at Edinburgh, 2026-12-29
MARGIN = timedelta(minutes=5)
A_ROUND = timedelta(seconds=NEGOTIATED_ROUND_S)
FEW_ROUNDS = 3                               # a day two smaller than this is not worth the wait

GO, NORMAL, STOP = "go", "normal", "stop"


def next_reset(now: datetime) -> datetime:
    """The coming Korean midnight, when a village's rounds start again."""
    day = now.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)
    return day + timedelta(days=1)


def leave_by(bazaar_ends: datetime, sail: timedelta) -> datetime:
    """The last moment to leave the village and still sell at the bazaar."""
    return bazaar_ends - sail - SELLING - MARGIN


@dataclass(frozen=True)
class Times:
    verdict: str                             # GO, NORMAL (a one-day run) or STOP (too early)
    why: str
    reset: Optional[datetime] = None
    bazaar_ends: Optional[datetime] = None


def check_arrival(now: datetime, trip: Optional[timedelta]) -> Times:
    """Does the fleet reach the village in time before the reset, and not hours too soon?

    `trip` is None when it cannot be measured, and zero when the fleet is there already."""
    reset = next_reset(now)
    if trip is None:
        return Times(NORMAL, "the way to the village cannot be measured, so nobody can say whether "
                             "the fleet is there before the reset (pass --from=<port>)")
    arrive = now + trip
    latest = reset - (ARRIVE_BEFORE if trip else timedelta(0))
    if arrive > latest:
        return Times(NORMAL, f"the fleet would arrive about {_at(arrive)}, and the rounds start "
                             f"again at {_at(reset)}")
    if reset - arrive > MAX_WAIT:
        return Times(STOP, f"too early: the fleet would arrive about {_at(arrive)} and wait "
                           f"{(reset - arrive).total_seconds() / 3600:.1f} h for the reset. Start "
                           f"between {_at(reset - MAX_WAIT - trip)} and {_at(latest - trip)}")
    return Times(GO, f"arriving about {_at(arrive)}, the reset is at {_at(reset)}", reset)


def check_bazaar(times: Times, events, port: str, sail: Optional[timedelta],
                 rounds: int = 7) -> Times:
    """Can a bazaar at `port` still be reached after a few of day two's rounds?

    Any category counts: what the good's is, only the Sell page says, and there is none aboard yet."""
    if sail is None:
        return Times(NORMAL, f"the way from the village to {port} cannot be measured")
    ready = times.reset + AFTER_THE_RESET + RE_ENTRY
    fits = [e for e in events or ()
            if _fold(e.city) == _fold(port) and _fold(e.kind) in ("bazaar", "event")
            and e.start and e.end
            and ready + FEW_ROUNDS * A_ROUND <= leave_by(e.end, sail)
            and e.start - (ready + rounds * A_ROUND + sail) <= MAX_WAIT]
    if not fits:
        return Times(NORMAL, f"no bazaar listed for {port} can be reached after "
                             f"{FEW_ROUNDS} rounds of the new day")
    e = min(fits, key=lambda e: e.start)
    return Times(GO, f"{times.why}; the {e.goods} bazaar at {port} is {_at(e.start)}-{_at(e.end)}, so "
                     f"the fleet leaves the village by {_at(leave_by(e.end, sail))}",
                 times.reset, e.end)


def _at(when: datetime) -> str:
    return f"{when.astimezone():%m-%d %H:%M}"


# Screens that say the fleet is NOT in the village. Anything else (a lock, a notice, a page of the
# village's menu) says nothing about that.
_OUTSIDE = ("sea", "sea_cinematic", "world_map", "port_overworld", "port_map")
_NOT_BESIDE_IT = ("world_map", "port_overworld", "port_map")     # no list of places on these


@dataclass
class _BackIn:
    """Into the village the fleet has just left: by its row in the panel's list, and by a course on
    the world map when the list does not get it in."""

    village: str
    left_at: float

    status: str = RUNNING
    reason: str = ""
    _by_map: Any = None

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        where = getattr(state, "state", None) or getattr(state, "location", None)
        if self._by_map is None:
            if where in VillageActivity.SERVES:
                self.status = DONE
                return None
            refused = getattr(result, "status", None) == BLOCKED
            if not refused and where not in _NOT_BESIDE_IT:
                return EnterFromTheList(self.village, self.left_at)
            logger.warning(f"[two_days] the list did not get the fleet into {self.village} "
                           f"({getattr(result, 'detail', '') if refused else where}) — by the map")
            self._by_map, result = _by_the_map(self.village), None
        goal = self._by_map.next_goal(result, state)
        self.status, self.reason = self._by_map.status, self._by_map.reason
        return goal


def _by_the_map(village: str):
    """No supply floor, unlike the first leg: beside the village that one is behind the fleet."""
    from brain.mission_runner import _VoyageStep
    return _VoyageStep(village, kind="village")


@dataclass
class TwoDayBarter:
    """The barter leg. Consulted, like every runner: it asks for one thing at a time."""

    good: str
    village: str
    reset: float                             # `time.time()` stamps, all three
    entered: float = 0.0                     # when the fleet last entered the village; 0: unknown
    leave_by: Optional[float] = None
    bazaar_ends: Optional[float] = None      # for the sale at the end, see `BazaarSale.listed_until`
    rounds_a_day: int = 7
    supply_days: Optional[float] = None      # what the mission carries, see `Barter`
    clock: Callable[[], float] = time.time
    note: Optional[Callable] = None          # where the entry is kept, for a restart
    needs_grade: Optional[str] = None        # see `Barter`

    status: str = RUNNING
    reason: str = ""

    _pending: Any = None
    _voyage: Any = None
    _today_is_played: bool = False
    _tried_the_new_day: bool = False

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        if self.status != RUNNING:
            return None
        where = getattr(state, "state", None) or getattr(state, "location", None)

        if self._voyage is None and where in _OUTSIDE:
            if self._after_the_reset and self.entered and self._no_time_for_a_round():
                return self._over(DONE, "no time left for another round")
            self._voyage, self._pending, result = self._way_in(), None, None
        if self._voyage is not None:
            goal = self._voyage.next_goal(result, state)
            if goal is not None:
                return goal
            if self._voyage.status != DONE:
                # Day one's goods are aboard after a first visit, and they still sell.
                return self._over(DONE if self.entered else FAILED,
                                  f"could not enter {self.village}: {self._voyage.reason}")
            self._voyage, result, self.entered = None, None, self.clock()
            if self.note is not None:
                self.note(entered_at=self.entered)

        if self._pending is not None and self._absorb(result):
            return None
        if self._pending is None:
            self._pending = self._decide()
        return self._pending

    # ── the decisions ────────────────────────────────────────────────────────
    @property
    def _turn(self) -> float:
        return self.reset + AFTER_THE_RESET.total_seconds()

    @property
    def _after_the_reset(self) -> bool:
        return self.clock() >= self._turn

    def _decide(self) -> Optional[Any]:
        if not self._after_the_reset:
            if not self._today_is_played:
                return Barter(self.good, self.village, rounds_later=self.rounds_a_day,
                              supply_days=self.supply_days, needs_grade=self.needs_grade)
            logger.info(f"[two_days] today's rounds are played; waiting in {self.village} for "
                        f"{(self._turn - self.clock()) / 60:.0f} min")
            return WaitInVillage(until=self._turn, why="the new day's rounds")
        if self.entered >= self._turn:
            return Barter(self.good, self.village, leave_by=self.leave_by,
                          supply_days=self.supply_days, needs_grade=self.needs_grade)
        if self._no_time_for_a_round(RE_ENTRY.total_seconds()):
            return self._over(DONE, "no time left for the new day's rounds")
        logger.info("[two_days] a new day: leaving the village to enter it again")
        return ClearOfTheVillage()

    def _absorb(self, result: Any) -> bool:
        """Read what came of the order. True when the leg is over."""
        status = getattr(result, "status", None)
        observed = getattr(result, "observed", None) or {}
        if status not in (FINISHED, BLOCKED):
            return False
        pending, self._pending = self._pending, None
        if not isinstance(pending, Barter):
            return False                     # the wait, or a cleared screen: decide afresh
        why = observed.get("stopped_because") or getattr(result, "detail", "")
        if status == BLOCKED:
            if pending.rounds_later:
                self._over(FAILED, why or "the barter was blocked")
            else:                            # day one's goods are aboard, and they still sell
                self._over(DONE, f"the new day's barter was refused ({why})")
            return True
        if not pending.rounds_later:
            # NOT ONE ROUND, WITH A NEW DAY BEGUN: the fleet never really left (one screen misread as
            # the sea is enough to think so), or the game's midnight is later than the phone's.
            if (not observed.get("rounds_committed") and observed.get("rounds_funded") != 0
                    and not self._tried_the_new_day):
                self._tried_the_new_day, self.entered = True, 0.0
                logger.info(f"[two_days] no round played of the new day ({why}); entering once more")
                return False
            self._over(DONE, why)
            return True
        self._today_is_played = True
        # Unknown is not none: only a count that WAS read says there is nothing to wait for.
        if observed.get("rounds_funded") == 0:
            self._over(DONE, "the materials aboard fund no round of the new day")
            return True
        if self.leave_by is not None and self._turn + RE_ENTRY.total_seconds() \
                + A_ROUND.total_seconds() > self.leave_by:
            self._over(DONE, "the new day begins too late to reach the bazaar")
            return True
        return False

    def _no_time_for_a_round(self, first: float = 0.0) -> bool:
        return (self.leave_by is not None
                and self.clock() + first + A_ROUND.total_seconds() > self.leave_by)

    def _way_in(self):
        """THE ONE PLACE THAT SAYS HOW THE VILLAGE IS ENTERED. The list only right after leaving it:
        a restart at sea may be anywhere."""
        if isinstance(self._pending, ClearOfTheVillage):
            return _BackIn(self.village, left_at=self.clock())
        return _by_the_map(self.village)

    def _over(self, status: str, why: str) -> None:
        self.status, self.reason = status, why
        (logger.info if status == DONE else logger.warning)(f"[two_days] {why}")
        return None
