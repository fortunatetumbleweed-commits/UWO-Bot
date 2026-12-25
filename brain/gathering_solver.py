"""Material-gathering solver (#20) — which source ports to visit, in what order.

Barter recipes need several materials, each sold at several ports, and some ports
carry more than one needed material. The job: cover all needed materials with a
SHORT sailing route from the current position. This is set-cover (which ports) +
routing (what order) together — the deterministic solver that beat an LLM by ~20%
on this exact task (the LLM ignored the exit-direction gradient, e.g. picking
Carrot@Kerch over the far-closer Montpellier — see
project_llm_vs_solver_routing_2026-08-14).

The whole trip is compared, from where the fleet is to where the materials are wanted, not
one hop at a time: see `_shortest_trip`. Capacity is checked (total units vs hold) and
flagged; multi-trip splitting is left to the caller. Pure + testable.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional, Sequence


@dataclass
class GatheringPlan:
    route: list = field(default_factory=list)      # ordered ports to visit
    covered: set = field(default_factory=set)      # materials sourced by the route
    unsourced: set = field(default_factory=set)    # materials with no known source port
    total_distance: float = 0.0
    over_capacity: bool = False                    # total units needed exceed the hold
    # Materials whose EVERY known source port is scarce this season. Not a failure to plan —
    # a fact about the world, and the one case where giving up early is the right answer
    # (user: "if all ports have low stock, then just abandon the task as non-profitable for
    # the season"). The caller decides; the solver only reports.
    low_everywhere: set = field(default_factory=set)


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


# What a material is worth at a port where it is SCARCE this season, against 1.0 for an
# ordinary shelf. Measured, not chosen: Faro returned ~457 Pig per blue-gem refresh and
# Madeira ~110 Raisin on 2026-09-06, and 110/457 is 0.24.
_LOW_SEASON_WEIGHT = 0.24


def _season(season_fn, port: str, material: str) -> Optional[str]:
    """What the KB remembers about this good's season here. Unknown on any trouble —
    a planner must not fail because a record could not be read."""
    if season_fn is None:
        return None
    try:
        return season_fn(port, material)
    except Exception:                         # noqa: BLE001 — no season is not an error
        return None


# A scarce port is left for another only when its shelf holds less than a FIFTH of the need (user,
# 2026-12-24; it was a seventh). A refresh returns the same shelf again, so a fifth is at most
# five purchases. The one number for the planner, the market visit and the reroute.
_WORTH_WORKING_FRACTION = 5


def shelf_is_worth_working(shelf, needed) -> bool:
    """Does a shelf of `shelf` cover at least a fifth of `needed`? Nothing needed is not worth it."""
    return needed > 0 and (shelf or 0) * _WORTH_WORKING_FRACTION >= needed


def _shelf(shelf_fn, port: str, material: str) -> int:
    """How much `port` holds of `material`, or 0 when nobody has looked."""
    if shelf_fn is None:
        return 0
    try:
        return int(shelf_fn(port, material) or 0)
    except Exception:                         # noqa: BLE001 — unknown is not a crash
        return 0


# A day of sailing for each stop: putting in, buying and setting out again. It also decides between
# two ports that each sell one material and one port that sells both.
_STOP_DAYS = 1.0
# The catalogue's units in days, in a straight line. Only for a caller that has no chart.
_DAYS_PER_UNIT = 0.006
# A port the chart cannot place is not near. Further than any voyage, so it is used last.
_NO_WAY_KNOWN = 60.0


def _shortest_trip(needed, material_sources, port_coords, start, end, days_fn, season_fn,
                   shelf_fn=None, quantities=None) -> tuple:
    """The ports that cover `needed` in the fewest days, from `start` THROUGH to `end`.

    This took the nearest port, then the one nearest to that. Live 2026-12-14 for Argan Oil it
    chose Narvik for Mutton, a short hop north, with everything else in the Mediterranean (user:
    *"Narvik is nearest, but the bot needs to buy Myrrh, that is close to Antalya, so go to Antalya
    for mutton will save the overall sailing time"*). By the chart 34 days against 30.

    Best trip for every (materials aboard, port we are in), each built from a smaller one. A stop
    buys everything there that is still needed, as `assign_purchases` does.
    """
    def days(a, b) -> float:
        if a is None or b is None:
            return 0.0                       # no origin, or no end: nothing to measure
        if a == b:
            return 0.0
        straight = _dist(a, b) * _DAYS_PER_UNIT
        if days_fn is None:
            return straight
        d = days_fn(a, b)
        return d if d is not None else _NO_WAY_KNOWN + straight

    sells = {}
    for m in sorted(needed):
        for p in material_sources.get(m, ()):
            if p in port_coords:
                sells.setdefault(p, set()).add(m)

    legs = {(a, b): days(port_coords[a], port_coords[b]) for a in sells for b in sells}
    first = {p: days(start, port_coords[p]) for p in sells}

    def thin(port, m) -> bool:
        """Scarce here, and not known to hold a fifth of the need."""
        return (_season(season_fn, port, m) == "low" and not shelf_is_worth_working(
            _shelf(shelf_fn, port, m), int((quantities or {}).get(m, 0) or 0)))

    best = {(frozenset(), None): (0.0, 0.0, ())}        # -> (cost, days sailed, ports)
    for size in range(len(needed)):
        for (have, at), (cost, sailed, ports) in [x for x in best.items() if len(x[0][0]) == size]:
            for port, goods in sells.items():
                new = goods - have
                if not new:
                    continue
                leg = legs[at, port] if at else first[port]
                # A THIN SHELF IS A LONGER STOP, about four times, by the measured ratio (110 Raisin
                # against 457 Pig for the same gems, 2026-09-06). Scarce alone is not thin: live
                # 2026-12-24 Bremen, marked scarce with 486 Flour against 1,295, was left for
                # Lübeck, which held 486 too.
                worth = sum(_LOW_SEASON_WEIGHT if thin(port, m) else 1.0 for m in new) / len(new)
                key = (frozenset(have | new), port)
                trip = (cost + leg + _STOP_DAYS / worth, sailed + leg, ports + (port,))
                if key not in best or trip[0] < best[key][0]:
                    best[key] = trip

    whole = [(cost + days(port_coords[at] if at else None, end), sailed, ports)
             for (have, at), (cost, sailed, ports) in best.items() if have == frozenset(needed)]
    _cost, sailed, ports = min(whole, key=lambda t: t[0], default=(0.0, 0.0, ()))
    return list(ports), sailed


def plan_gathering(needed: Sequence[str],
                   material_sources: Mapping[str, Sequence[str]],
                   port_coords: Mapping[str, tuple],
                   start: tuple,
                   quantities: Optional[Mapping[str, int]] = None,
                   cargo_capacity: Optional[int] = None,
                   season_fn: Optional[Callable[[str, str], Optional[str]]] = None,
                   shelf_fn: Optional[Callable[[str, str], Optional[int]]] = None,
                   end: Optional[tuple] = None,
                   days_fn: Optional[Callable[[tuple, tuple], Optional[float]]] = None
                   ) -> GatheringPlan:
    """Plan a gathering route covering `needed` materials from their source ports.

    needed:            materials to gather.
    material_sources:  {material: [ports that sell it]}.
    port_coords:       {port: (x, y)} for the sourceable ports.
    start:             (x, y) current position, or None when it cannot be read: the trip is
                       then measured from its first port rather than the plan failing.
    end:               (x, y) where the materials are wanted (the village), when known.
    days_fn:           days BY SEA between two positions, or None when nobody can say. Without
                       it the trip is measured in straight lines.
    """
    needed = set(needed)
    # TWO SPELLINGS OF ONE PORT MUST NOT BE TWO PORTS. `port_coords` arrives keyed
    # accent-STRIPPED (`Gijon`, from `catalogue_coords`, so an accent-free map read matches)
    # while a recipe holds the canonical accented name (`Gijón`). Every `in` and `==` below
    # compared the two directly.
    #
    # Live 2026-09-09: Gijón fell out of the coordinate map, so Pig's sources shrank to Faro
    # alone — Faro is recorded scarce, `all()` over one port is trivially true, and the
    # mission refused to sail for "every known source is scarce". Gijón had no season record
    # at all; it was UNREAD, not scarce, and it was the leg the fleet was on its way to.
    #
    # Folded for matching, and the RECIPE's name is kept as the identity: it is the game's
    # own spelling, and what the search box has to be given (see `_keyable_query`).
    from memory.places import fold_name
    _by_fold = {fold_name(k): v for k, v in port_coords.items()}
    _known = {}                              # canonical source name -> (x, y)
    for _ports in material_sources.values():
        for _p in _ports:
            hit = _by_fold.get(fold_name(_p))
            if hit is not None:
                _known[_p] = hit
    for _k, _v in port_coords.items():       # ports nobody sources from, still routable
        _known.setdefault(_k, _v)
    port_coords = _known

    # Materials with no known/reachable source can't be covered.
    unsourced = {m for m in needed
                 if not any(p in port_coords for p in material_sources.get(m, ()))}
    uncovered = needed - unsourced

    route, total = _shortest_trip(uncovered, material_sources, port_coords, start, end, days_fn,
                                  season_fn, shelf_fn, quantities)
    covered = {m for m in uncovered if any(p in material_sources.get(m, ()) for p in route)}
    uncovered = uncovered - covered

    # EVERY SOURCE SCARCE IS A DIFFERENT ANSWER FROM "NO SOURCE". Both leave the mission
    # unable to gather, but one is worth waiting out and the other never will be.
    # SCARCE IS NOT THE SAME AS USELESS. A port stocks the same amount all season and a
    # refresh returns it again, so a shelf covering a fifth of the need is at most five
    # gems from covering it entirely — worth sailing to, however the ribbon reads (user,
    # 2026-09-09). The same test `market_buy` applies at the shelf, applied before setting
    # out, so the two layers cannot disagree.
    #
    # Live 2026-09-10: Faro and Gijón both read `low` for Pig, and the mission refused
    # before sailing — though Gijón had supplied three barter rounds' worth the night
    # before. Without a quantity the planner knew only "scarce", which is not enough to
    # decide anything.
    low_everywhere = set()
    for m in needed - unsourced:
        ports = [p for p in material_sources.get(m, ()) if p in port_coords]
        if not ports or not all(_season(season_fn, p, m) == "low" for p in ports):
            continue
        want = int((quantities or {}).get(m, 0) or 0)
        if any(shelf_is_worth_working(_shelf(shelf_fn, p, m), want) for p in ports):
            continue                          # one of them still covers a fifth
        low_everywhere.add(m)

    over_cap = False
    if cargo_capacity is not None and quantities is not None:
        over_cap = sum(quantities.get(m, 0) for m in covered) > cargo_capacity

    return GatheringPlan(route=route, covered=covered,
                         unsourced=unsourced | uncovered,
                         total_distance=total, over_capacity=over_cap, low_everywhere=low_everywhere)


def assign_purchases(route: Sequence[str],
                     material_sources: Mapping[str, Sequence[str]],
                     quantities: Mapping[str, int]) -> dict:
    """Assign each needed material to the FIRST route port that sources it →
    {port: {material: qty}}. Feeds the buy-materials executor (#23)."""
    assignment: dict = {}
    covered: set = set()
    for port in route:
        for material, qty in quantities.items():
            if material in covered or qty <= 0:
                continue
            if port in material_sources.get(material, ()):
                assignment.setdefault(port, {})[material] = qty
                covered.add(material)
    return assignment
