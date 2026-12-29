"""When to look for a boom, what was seen, and whether the fleet could have caught it.

Booms start at fixed Korean hours, not every time, and up to about 15 minutes late (user,
2026-12-27). The 22 booms in the logs before that day all fit starts at 04, 12 and 20 o'clock.

A port buys a set amount. Its hourly refresh takes 5, 10, 20, 30, then 35% of it, and other players
sell into it all the while: Jeju on 2026-12-27 was down to 53% after 1 hour 40. So a boom is worth
sailing for only if the fleet can be there soon after it starts. Nothing here touches the phone.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

KST = timezone(timedelta(hours=9))
SLOTS = (4, 12, 20)                             # Korean hours
WINDOW = timedelta(minutes=40)                  # after the hour, a check still belongs to its slot
# From the start, by its Korean hour: later than this, others sold it out. The 4 o'clock one is slow,
# and noon is the most competitive (user, 2026-12-28).
IN_TIME = {4: timedelta(minutes=150), 12: timedelta(minutes=90), 20: timedelta(minutes=90)}
# `days` here are the CHART's (`sea_distance`), which run high on purpose, for the supplies: over 41
# route legs the game's own days were 0.77 of them. The time is fitted to the chart's days, over 81
# voyages in the logs of December 2026; a leg is the course, the harbour and the market.
GAME_DAYS = 0.77
A_DAY_AT_SEA = timedelta(seconds=56)
A_LEG = timedelta(minutes=7)
REFRESHES = (5, 10, 20, 30, 35)                 # percent, on each hour after the start (the game)

RECORD = Path("memory/knowledge/booms.jsonl")


def slot_of(now: datetime) -> Optional[datetime]:
    """The start of the slot `now` falls in, or None outside them all."""
    start = now.astimezone(KST).replace(minute=0, second=0, microsecond=0)
    return start if start.hour in SLOTS and now - start < WINDOW else None


def start_of(now: datetime) -> Optional[datetime]:
    """When a boom that is on at `now` started: the last slot before it, a boom lasting 5 hours."""
    for h in range(6):
        start = (now.astimezone(KST) - timedelta(hours=h)).replace(minute=0, second=0, microsecond=0)
        if start.hour in SLOTS:
            return start if now - start <= timedelta(hours=5) else None
    return None


def sailing_time(days: float, legs: int = 1) -> timedelta:
    return days * A_DAY_AT_SEA + legs * A_LEG


def leave_by(started: datetime, days: float, legs: int) -> datetime:
    """The last moment to set off on a voyage and still be in time."""
    return started + IN_TIME[started.astimezone(KST).hour] - sailing_time(days, legs)


def left_on_arrival(started: datetime, now: datetime, left: int, arrive: datetime) -> float:
    """What the port will still buy when the fleet gets there, in percent: less the refreshes on the
    way, and less what others sell at the pace they have sold so far."""
    marks = [(started + timedelta(hours=n), r) for n, r in enumerate(REFRESHES, 1)]
    others = max(0, 100 - left - sum(r for at, r in marks if at <= now))
    pace = others / max((now - started).total_seconds() / 3600, 0.25)
    ahead = sum(r for at, r in marks if now < at <= arrive)
    return left - ahead - pace * (arrive - now).total_seconds() / 3600


def too_late(started: datetime, now: datetime, left: Optional[int], days: float,
             legs: int = 1) -> Optional[str]:
    """Why the fleet cannot be there in time, or None. A barter takes about as long as a leg."""
    arrive = now + sailing_time(days, legs)
    minutes = round((arrive - started).total_seconds() / 60)
    in_time = IN_TIME[started.astimezone(KST).hour]
    if arrive - started > in_time:
        return (f"{days * GAME_DAYS:.0f} days at sea in {legs} leg(s) make it {minutes} min after the "
                f"start, past the {in_time.total_seconds() / 60:.0f}")
    if left is not None:
        then = left_on_arrival(started, now, left, arrive)
        # The port takes the whole cargo while ANY is left (user, 2026-12-28).
        if then <= 0:
            return f"{left}% is left, and none when the fleet arrives"
    return None


def record(entry: dict, path: Path = RECORD) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
