"""When a voyage must put in for supplies, and where. Pure: it reads the chart, never the screen.

THE RULE (user, 2026-12-17): if the fleet is NOT sailing a route planned in the game, has under 5
days of supply, and still has more than 5 days to sail, it puts in at the nearest port, along the
way where one is. A planned route needs none of this: the game resupplies it at sea as it passes
each stop (`docs/smart_sailing.md`).

"Along the way" is the port that adds the least to the voyage: the days to it and on from it to
the destination, less the days the voyage has left. Among the ports the supplies can reach, that
one; where none is in reach, the nearest, which is still better than running dry, since the game
turns a fleet with no supplies back on its own.
"""
from __future__ import annotations

from typing import Optional, Tuple

from brain import sea_distance as sd

LOW_SUPPLY_DAYS = 5.0          # under this, the fleet does not simply sail on
LONG_WAY_DAYS = 5.0            # unless the destination is no further than this
# The game's days run 0.67-0.99 of the chart's (2026-12-17); the least generous decides whether a
# port is in reach, since running short is the thing being avoided.
_GAME_PER_CHART = 0.99


def needs_resupply(supply_days: Optional[float], eta_days: Optional[float],
                   on_a_planned_route: bool) -> bool:
    """The rule. Unread supply or ETA is no reason to turn aside."""
    if on_a_planned_route or supply_days is None or eta_days is None:
        return False
    return float(supply_days) < LOW_SUPPLY_DAYS and float(eta_days) > LONG_WAY_DAYS


def resupply_port(at: Tuple[float, float], destination: Optional[str],
                  supply_days: float) -> Optional[str]:
    """The port to put in at from catalogue position `at`, or None when the chart knows none."""
    from memory.places import fold_name
    goal = sd.port_position(destination) or sd.village_position(destination)
    left = sd.sailing_days(at, goal) if goal is not None else None
    reach = float(supply_days) / _GAME_PER_CHART
    skip = fold_name(destination) if destination else None
    in_reach, nearest = [], []
    for name, where in sd.all_ports().items():
        if fold_name(name) == skip or sd.is_closed(name):
            continue
        going = sd.sailing_days(at, where)
        if going is None:
            continue
        nearest.append((going, name))
        if going > reach:
            continue
        on = sd.sailing_days(goal, where) if goal is not None else None   # one field, from the goal
        detour = going + on - left if on is not None and left is not None else going
        in_reach.append((round(detour, 1), going, name))
    if in_reach:
        return min(in_reach)[2]
    return min(nearest)[1] if nearest else None
