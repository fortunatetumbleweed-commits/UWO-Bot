"""The two canals, and when a voyage is shorter through one.

User, 2026-12-26: Suez and Port Said are joined, and Panama and Portobelo. The fleet crosses from
the Immigration Office of either end: no sea in between, about half a minute. `Go to City` and the
route planner never use them, so `sea_distance` keeps them closed, and a crossing is a stop of its
own: sail to one end, cross, sail on from the other.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

from brain.sea_distance import port_position, sailing_days

CANALS = (("Suez", "Port Said"), ("Panama", "Portobelo"))
# Days a crossing has to save. It puts the fleet in at two ports and may cost a ticket, and the
# chart's days are an upper bound, so a saving of a day or two is not one.
_WORTH = 4


@dataclass(frozen=True)
class Crossing:
    enter: str              # the port the fleet sails to and crosses from
    leave: str              # the port it comes out at
    days: float             # under sail, both sides together
    by_sea: Optional[float]     # the same voyage without the canal; None when there is no way


@lru_cache(maxsize=4096)
def crossing(origin, to) -> Optional[Crossing]:
    """The canal worth taking between two catalogue positions, or None to sail all the way."""
    by_sea, best = sailing_days(origin, to), None
    for one, other in CANALS:
        for enter, leave in ((one, other), (other, one)):
            # Measured FROM the canal both times: the sea is as far one way as the other, and
            # the chart then keeps four distance maps for every voyage asked about.
            there = sailing_days(port_position(enter), origin)
            on = sailing_days(port_position(leave), to)
            if there is not None and on is not None and (best is None or there + on < best.days):
                best = Crossing(enter, leave, there + on, by_sea)
    if best is None or (by_sea is not None and best.days + _WORTH > by_sea):
        return None
    return best


def voyage_days(origin, to) -> Optional[float]:
    """Days under sail the way the bot would go: through a canal where one is worth taking."""
    way = crossing(origin, to)
    return way.days if way else sailing_days(origin, to)
