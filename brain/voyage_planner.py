"""Which voyage is worth the most per hour: more rounds at the villages on the way, and where the extra goods
are sold. Pure: no screen, no game.

User, 2027-01-01: a fleet should carry a full load as long as the voyage permits. Guinea Pig and Reeves's muntjac
are made for the Pipe, and are worth selling themselves; Barrow is on the way to Dene and can be the stop to
sell at before it. A PLANNING MODULE decides, and may ask an AI model later.

    ways()     every voyage there is: the rounds at each village, where each good is sold, a stop more or not
    choose()   the one worth the most, of those the supplies permit

THE TWO ARE KEPT APART for that model: it would choose among the ways this lists, which all fit the hold and
never sell what a later village takes (docs/voyage_planner.md).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Callable, Iterable, Mapping, Optional

from loguru import logger

from brain.barter_chain import ChainPlan, Stage, Stop, _supplies, _with_margin
from brain.supply_planner import MIN_SUPPLY_DAYS

A_MINUTE = 1_600_000         # ducats, when the last good's price was never seen: Maya Blue, 2026-12-20
_A_UNIT_BOUGHT = 1 / 90      # minutes: a shelf of some 200 took 2.2, the middle of 102 in December 2026
_A_SALE = 2.0                # minutes


@dataclass
class Way:
    plan: ChainPlan
    sold: dict = field(default_factory=dict)       # {(good, port): units}
    ducats: float = 0.0
    minutes: float = 0.0                           # beyond those of the plan it was made from
    more: dict = field(default_factory=dict)       # {good: rounds beyond the plan's}
    hop: Optional[str] = None
    guessed: tuple = ()                            # (good, port) whose price was never seen there


def sized(plan: ChainPlan, more: Mapping[str, int], sell_at: Mapping[str, str], kept_days: float,
          hop: Optional[str] = None) -> Optional[tuple]:
    """(the plan with these rounds more, what is sold where, {good: units left over at the end}), or None when
    a village does not allow them or the goods do not fit."""
    stages = [Stage(s.offer, s.rounds + more.get(s.good, 0)) for s in plan.stages]
    made = {s.good: i for i, s in enumerate(stages[:-1])}
    needs: dict = {}
    for i, s in enumerate(stages):
        if more.get(s.good) and sum(t.rounds for t in stages if t.village == s.village) > s.offer.rounds:
            return None
        for m, q in s.takes.items():
            needs[m] = needs.get(m, 0) + q
    if any(needs.get(g, 0) > stages[i].gives for g, i in made.items()):
        return None
    new = ChainPlan(stages, [], {m: q for m, q in needs.items() if m not in made}, {}, 0, plan.capacity)
    new.buys = {m: _with_margin(q, new._a_round(m)) for m, q in new.needs.items()}

    places = [Stop(s.place, {m: new.buys[m] for m in s.buys}, s.stage) for s in plan.stops]
    if hop:
        places.insert(len(places) - 1, Stop(hop))
    aboard, sold, most, after = {}, {}, plan.capacity - _supplies(MIN_SUPPLY_DAYS), 0
    for stop in places[:-1]:
        if stop.stage is None:
            aboard.update(stop.buys)
            if sum(aboard.values()) > most:                    # bought first, then the rest is sold
                return None
            for g, where in sell_at.items():
                keep = new.kept_of(g, after)
                if where == stop.place and aboard.get(g, 0) > keep:
                    stop.sells[g] = sold[g, where] = aboard[g] - keep
                    aboard[g] = keep
        else:
            s, after = stages[stop.stage], stop.stage + 1
            aboard = {m: q - s.takes.get(m, 0) for m, q in aboard.items() if q > s.takes.get(m, 0)}
            aboard[s.good] = aboard.get(s.good, 0) + s.gives
            if sum(aboard.values()) > most:
                return None
        stop.aboard = {m: q for m, q in aboard.items() if q}

    last, room = stages[-1], plan.capacity - _supplies(kept_days)
    spare = {g: max(0, aboard.get(g, 0) - last.takes.get(g, 0)) for g in made}
    got, free = 0, room
    for n in range(1, last.rounds + 1):
        later = (last.rounds - n) * sum(last.offer.materials.values())
        got += max(0, min(last.offer.obtain, room - later - got))
        free = min(free, room - later - got)
    left = {}
    for g, q in spare.items():                                 # only what there is room for beside the last good
        left[g] = min(q, max(0, free))
        free -= left[g]
    places[-1].aboard, new.stops, new.output = {last.good: got}, places, got
    return new, sold, {g: q for g, q in left.items() if q}


def ways(plan: ChainPlan, kept_days: float, price: Callable, end: str, *, known: Callable = lambda g, p: True,
         hops: Iterable[str] = (), a_round: float = 1.0, a_stop: float = 8.0) -> list:
    """Every `Way`. `price(good, port)`: what a unit brings, None when nobody knows. `end`: where the voyage
    ends. `hops`: ports to call at before the last village. `a_round`, `a_stop`: minutes."""
    made = [s for s in plan.stages[:-1]]
    bought, out = sum(plan.buys.values()), []
    for hop in (None, *hops):
        # The last port of each stretch between two villages: everything for the next one is aboard there.
        ports = [(len(plan.stages[:i]), seg[-1].place) for i in range(1, len(plan.stages))
                 if (seg := plan.segment(i))] + ([(len(plan.stages) - 1, hop)] if hop else [])
        markets = [[None] + [p for i, p in ports if i > n] for n in range(len(made))]
        for more in product(*(range(s.offer.rounds - s.rounds + 1) for s in made)):
            for at in product(*markets):
                if hop and hop not in at:
                    continue
                extra = {s.good: n for s, n in zip(made, more) if n}
                got = sized(plan, extra, {s.good: p for s, p in zip(made, at) if p}, kept_days, hop)
                if got is None:
                    continue
                new, sold, left = got
                last = plan.stages[-1].good
                sales = {**sold, **{(g, end): q for g, q in left.items()}}
                out.append(Way(
                    new, sold, sum(q * (price(g, p) or 0) for (g, p), q in sales.items())
                    + new.output * (price(last, end) or 0),
                    sum(extra.values()) * a_round + len(extra) * a_stop
                    + (sum(new.buys.values()) - bought) * _A_UNIT_BOUGHT
                    + len({p for _g, p in sold}) * _A_SALE + (a_stop if hop else 0),
                    extra, hop, tuple(k for k in sales if not known(*k))))
    return out


def choose(found: list, minutes: Optional[float], can_sail: Callable[[ChainPlan], bool]) -> Optional[Way]:
    """The way worth the most, a minute of play counted at what the plan as it was brings for one: a round more
    has to earn better than the time it takes. `minutes`: how long that plan takes."""
    plain = next((w for w in found if not w.more and not w.sold), None)
    if plain is None:
        return None
    a_minute = max(A_MINUTE, plain.ducats / minutes) if minutes else A_MINUTE
    for way in sorted(found, key=lambda w: w.minutes * a_minute - w.ducats):
        if way is plain or can_sail(way.plan):
            logger.info(f"[planner] {len(found)} ways, a minute counted at {a_minute / 1e6:.1f}M. Chosen: "
                        f"{says(way)}; the plan without it: {says(plain)}")
            return way
    return plain


def says(way: Way) -> str:
    parts = [f"{n} round(s) more of {g}" for g, n in way.more.items()] or ["no round more"]
    parts += [f"{q:,} {g} sold at {p}" for (g, p), q in way.sold.items()]
    return (", ".join(parts) + f", {way.ducats / 1e6:,.0f}M in sales, {way.minutes:.0f} min more"
            + (" (never seen on sale: " + ", ".join(f"{g} at {p}" for g, p in way.guessed) + ")"
               if way.guessed else ""))
