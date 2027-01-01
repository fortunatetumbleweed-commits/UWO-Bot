"""Which port to try as the next stop of a route. Pure: it reads the chart, never the screen.

THE FEWEST STOPS IS THE BEST ROUTE (user, 2026-12-17): the 20 under "Remaining Supply Count" is how
many times the fleet may be resupplied in a DAY, not a limit of one route. So each leg goes as far
as the supplies allow, and the port that leaves the least still to sail is tried first.

THE GAME HAS THE LAST WORD. The chart's days are an upper bound, and a different one on every leg:
Port Royal to Pernambuco was 9.6 on the chart and 9 in the game, Pernambuco to Ushuaia 12.0 and 8,
Lima to Ohlone 12.4 and 9. So a port is OFFERED when the chart says it might be in reach, and the
planner's own "⚑ Nd" says whether it is; the activity takes it back when it is not.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Iterable, List, Optional, Tuple

from brain import sea_distance as sd

# Game days for each day of the chart, over the legs planned on 2026-12-17: the most generous of them.
# A port further than the leg's days over this cannot be in reach, so it is not offered at all.
GAME_PER_CHART = 0.67
# A stop must leave at least this much less to sail than the one before, or it is no step at all.
_PROGRESS = 1.0


def position(name: str) -> Optional[Tuple[int, int]]:
    return sd.port_position(name) or sd.village_position(name)


def is_village(name: str) -> bool:
    return sd.port_position(name) is None and sd.village_position(name) is not None


def on_the_chart(name: str) -> bool:
    """Whether the chart can measure from `name`: a village deep inland it cannot."""
    at = position(name)
    return at is not None and sd.sailing_days(at, at) is not None


def days_to_a_harbour(village: str) -> float:
    """The chart's days from the village to the port nearest it by sea: what the fleet must still
    have aboard when it gets there, a village having no harbour to supply at."""
    at = sd.village_position(village)
    near = sorted(sd.all_ports().values(), key=lambda p: (p[0] - at[0]) ** 2 + (p[1] - at[1]) ** 2)[:8]
    return min((d for d in (sd.sailing_days(at, p) for p in near) if d is not None), default=0.0)


def longest_stretch(here: str, to: str) -> Optional[float]:
    """The chart's days of the longest leg a voyage cannot avoid, with every port on the way to supply
    at, and never under the 5 the fleet keeps: how much must be aboard for a route to exist at all.
    None when the chart finds no way."""
    from brain.supply_planner import MIN_SUPPLY_DAYS
    whole = sd.sailing_days(position(to), position(here))
    if whole is None:
        return None
    leg = MIN_SUPPLY_DAYS
    while leg < whole:
        at, passed = here, set()
        while at != to:
            passed.add(at)
            at = next(iter(next_stops(at, to, leg, passed, reach=leg)), None)
            if at is None:
                break
        else:
            return leg
        leg += 1
    return max(MIN_SUPPLY_DAYS, whole)


# A stop on the way home costs the course, the harbour and maybe a route to plan: some 8 minutes. A day
# of supply takes 64 of the 4,900 slots a full hold sells from, and a run of 3.5 hours loses 1.3% of
# itself with them: 2.7 minutes. Both are parts of the same profit, so the price of the good drops out.
A_STOP_IN_DAYS = 3.0


@lru_cache(maxsize=64)
def days_kept_at(village: str, sell_port: Optional[str]) -> float:
    """The days of supply a full hold leaves room for at the village (docs/profit_per_hour.md).

    At least the way back to a harbour, the longest leg the way home cannot avoid, and 5. The whole way
    home when that is so little more that a stop would cost more than the goods left behind."""
    from brain.canals import crossing
    from brain.supply_planner import MIN_SUPPLY_DAYS, VILLAGE_LEG_RESERVE_DAYS
    at, there = sd.village_position(village), sd.port_position(sell_port)
    if not on_the_chart(village):
        return VILLAGE_LEG_RESERVE_DAYS             # the chart cannot place it
    least = max(MIN_SUPPLY_DAYS, days_to_a_harbour(village))
    if there is None:
        return least
    way, home = crossing(at, there), sd.sailing_days(there, at)
    parts = [(village, way.enter), (way.leave, sell_port)] if way else [(village, sell_port)]
    least = max([least, *(longest_stretch(a, b) or 0.0 for a, b in parts)])
    if way is None and home is not None and least < home <= least + A_STOP_IN_DAYS:
        return home
    return least


def next_stops(here: str, to: str, leg_days: float, refused: Iterable[str] = (),
               reach: Optional[float] = None) -> List[str]:
    """The ports worth trying after `here` on the way to `to`, best first: `to` itself when the
    chart allows it, then the one that leaves the least to sail. Empty when none brings it nearer.

    `reach` is how far, in the chart's days, a leg of `leg_days` goes from here, once the game has
    said so; until then the most generous ratio the game has shown, `GAME_PER_CHART`."""
    from memory.places import fold_name
    a, b = position(here), position(to)
    if a is None or b is None:
        return []
    left = sd.sailing_days(b, a)
    if left is None:
        return []
    reach = leg_days / GAME_PER_CHART if reach is None else reach
    skip = {fold_name(n) for n in refused} | {fold_name(here)}
    found = []
    for name, at in sd.all_ports().items():
        if fold_name(name) in skip or sd.is_closed(name):
            continue
        going = sd.sailing_days(a, at)
        if going is None or going > reach:
            continue
        still = 0.0 if fold_name(name) == fold_name(to) else sd.sailing_days(b, at)
        if still is None or still > left - _PROGRESS:
            continue
        found.append((still, going, name))
    if fold_name(to) not in skip and not sd.is_closed(to) and sd.sailing_days(a, b) is not None \
            and sd.sailing_days(a, b) <= reach and not any(n == to for _, _, n in found):
        found.append((0.0, sd.sailing_days(a, b), to))          # a village is not in the port list
    return [name for _, _, name in sorted(found)]


def one_stop(start, there, lasts: float, back: float = 0.0,
             detour: float = A_STOP_IN_DAYS, among: Iterable[str] = (),
             first: Optional[float] = None) -> Optional[str]:
    """The port that makes two legs of a voyage the supplies do not last (user, 2026-12-31): Buenos Aires
    to Jakarta by Cape Town. None when no port
    does within `detour` days of the straight way. `lasts` is what a harbour loads, and `back` the way
    from a village to one. `among`: only these ports, for a leg whose stops the user has given.
    `first`: what is aboard for the leg to the port, when that is not what a harbour loads."""
    whole = sd.sailing_days(start, there)
    if whole is None:
        return None
    found = []
    for name, at in sd.all_ports().items():
        if sd.is_closed(name) or (among and name not in among):
            continue
        going = sd.sailing_days(start, at)
        if going is None or sd.days_to_carry(start, at, going) > (lasts if first is None else first):
            continue
        on = sd.sailing_days(there, at)
        if on is not None and sd.days_to_carry(there, at, on) + back <= lasts and going + on <= whole + detour:
            found.append((going + on, name))
    return min(found)[1] if found else None


def ports_on_the_way(start, there, detour: float) -> list:
    """[(days from the port to the end, name)], the last one of the way first: the ports a voyage can call at
    for no more than `detour` days."""
    whole = sd.sailing_days(start, there)
    if whole is None:
        return []
    found = []
    for name, at in sd.all_ports().items():
        going, on = sd.sailing_days(start, at), sd.sailing_days(there, at)
        if going is not None and on is not None and going + on <= whole + detour and not sd.is_closed(name):
            found.append((on, name))
    return sorted(found)


def nearest_port(at: Tuple[float, float], within: float) -> Optional[str]:
    """The catalogue port nearest `at` (catalogue units), when one is within `within` of it."""
    best = None
    for name, (x, y) in sd.all_ports().items():
        d = ((x - at[0]) ** 2 + (y - at[1]) ** 2) ** 0.5
        if d <= within and (best is None or d < best[0]):
            best = (d, name)
    return best[1] if best else None


def reach_from(here: str, port: str, days: float, leg_days: float) -> Optional[float]:
    """The game made `port` `days` days from `here`: how far a leg of `leg_days` goes from here, in
    the chart's days. The ratio is the leg's own and not the world's: north up the Atlantic it ran
    0.88-0.99 of the chart, down the Pacific 0.67-0.74 (2026-12-17)."""
    a, b = position(here), position(port)
    chart = sd.sailing_days(a, b) if a and b else None
    if not chart or not days:
        return None
    return chart * leg_days / days
