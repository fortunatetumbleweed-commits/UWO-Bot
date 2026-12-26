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


def days_to_a_harbour(village: str) -> float:
    """The chart's days from the village to the port nearest it by sea: what the fleet must still
    have aboard when it gets there, a village having no harbour to supply at."""
    at = sd.village_position(village)
    near = sorted(sd.all_ports().values(), key=lambda p: (p[0] - at[0]) ** 2 + (p[1] - at[1]) ** 2)[:8]
    return min((d for d in (sd.sailing_days(at, p) for p in near) if d is not None), default=0.0)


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
