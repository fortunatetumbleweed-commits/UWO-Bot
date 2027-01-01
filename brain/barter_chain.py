"""A barter in stages, planned backwards from the last good. Pure: no screen, no game.

    Pipe, at Dene Village  <-  Ebony, Guinea Pig, Reeves's muntjac
    Guinea Pig             <-  a barter of its own, at Bororó Village
    Reeves's muntjac       <-  a barter of its own, at Amis Village

ONLY THE LAST STAGE FILLS THE HOLD (docs/multi_stage_barter.md). Its rounds are bounded by the space
and by the village's rounds; every stage before it makes what the last one takes, rounded up to whole
rounds. Which village makes a material comes from the KB, and a village this account has never entered
is not asked: its trades cannot be read.

ONE VOYAGE. The stops are ordered by the whole of the sailing, a stage's materials before its village,
and the hold is checked at every one of them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional, Sequence

from loguru import logger

from brain.barter_quantity import AMITY_CUSHION
from brain.supply_planner import MIN_SUPPLY_DAYS, PER_DAY_EACH

_A_STOP = 1.0                # a day for each stop, as `gathering_solver` counts them
_NO_WAY = 60.0               # further than any voyage: a leg the chart cannot measure is used last


class CannotPlan(Exception):
    """Why there is no plan. Said to the user as it is."""


@dataclass(frozen=True)
class Offer:
    """What a village gives for a round of a good, as it was read."""
    good: str
    village: str
    obtain: int
    materials: Mapping[str, int]
    rounds: int                              # it still allows


@dataclass
class Stage:
    offer: Offer
    rounds: int

    @property
    def good(self) -> str:
        return self.offer.good

    @property
    def village(self) -> str:
        return self.offer.village

    @property
    def gives(self) -> int:
        return self.rounds * self.offer.obtain

    @property
    def takes(self) -> dict:
        return {m: self.rounds * q for m, q in self.offer.materials.items()}


@dataclass
class Stop:
    place: str
    buys: dict = field(default_factory=dict)     # at a port: what to have aboard when leaving it
    stage: Optional[int] = None                  # at a village: which stage is played
    days: Optional[float] = None                 # by sea from the stop before; None: not measured
    aboard: dict = field(default_factory=dict)   # leaving it
    sells: dict = field(default_factory=dict)    # at a port: what no later stage takes (`brain.voyage_planner`)

    @property
    def goods(self) -> int:
        return sum(self.aboard.values())


@dataclass
class ChainPlan:
    stages: list                                 # in the order they are played
    stops: list
    needs: dict                                  # {bought material: what the rounds take of it}
    buys: dict                                   # and what is bought, the margin included
    output: int
    capacity: int

    def segment(self, i: int) -> list:
        """The ports between the stage before and this one."""
        at = [k for k, s in enumerate(self.stops) if s.stage is not None]
        return self.stops[at[i - 1] + 1 if i else 0:at[i]]

    def keep_from(self, i: int) -> dict:
        """{material: units} that the stages from `i` on take of what is bought at ports, and of the goods
        whose rest is sold on the way to stage `i`."""
        out: dict = {}
        for st in self.stages[i:]:
            for m, q in st.takes.items():
                if m in self.buys:
                    out[m] = out.get(m, 0) + q
        keep = {m: min(self.buys[m], _with_margin(q, self._a_round(m))) for m, q in out.items()}
        return {**keep, **{g: self.kept_of(g, i) for s in self.segment(i) for g in s.sells}}

    def kept_of(self, good: str, i: int) -> int:
        """What has to stay aboard of a good an earlier stage made, for the stages from `i` on."""
        need = sum(s.takes.get(good, 0) for s in self.stages[i:])
        return _with_margin(need, self._a_round(good)) if need else 0

    def _a_round(self, material: str) -> int:
        return min(s.offer.materials[material] for s in self.stages if material in s.offer.materials)

    def goods_from(self, i: int) -> tuple:
        """Every good the stages from `i` on take or give: none of it may be sold or thrown away."""
        names = {m for s in self.stages[i:] for m in (s.good, *s.offer.materials)}
        return tuple(sorted(names))


# ── which goods are bartered, and where ──────────────────────────────────────

def made_at(good: str, recipes: Sequence, villages: Mapping, far: Callable,
            not_at: Sequence[str] = ()) -> Optional[str]:
    """The village to barter `good` at, the nearest of those this account has been in. None when no
    village makes it. `far(village)` ranks them; `villages` is {name: its KB record}."""
    recipe = next((r for r in recipes if r.good == good), None)
    if recipe is None or not recipe.villages:
        return None
    unentered = [v for v in recipe.villages if getattr(villages.get(v), "entered", None) is False]
    able = [v for v in recipe.villages if v not in unentered and v not in not_at]
    if not able:
        raise CannotPlan(f"{good} is only bartered at {', '.join(recipe.villages)}"
                         + (f", and this account has never entered {', '.join(unentered)}"
                            if unentered else ", where the rounds are spent on the last good"))
    return min(able, key=far)


# ── how much of each ─────────────────────────────────────────────────────────

def size_stages(offers: Mapping[str, Offer], final: str, rounds: int) -> list:
    """The stages for `rounds` of `final`, the last one last. An earlier one makes what the later ones
    take of it, in whole rounds."""
    order: list = []

    def visit(good: str, above: tuple = ()) -> None:
        if good in above:
            raise CannotPlan(f"{good} is made of itself: {' <- '.join((*above, good))}")
        for m in offers[good].materials:
            if m in offers:
                visit(m, (*above, good))
        if good not in order:
            order.append(good)

    visit(final)
    wanted, stages = {final: 0}, []
    for good in reversed(order):
        o = offers[good]
        n = rounds if good == final else math.ceil(wanted[good] / o.obtain)
        stages.insert(0, Stage(o, n))
        for m, q in o.materials.items():
            wanted[m] = wanted.get(m, 0) + n * q
    return stages


def _with_margin(need: int, a_round: int) -> int:
    """What to buy for `need`: the amounts are read again hours later and move by up to 15%, and a stage
    short of ONE of its materials makes nothing for the last one. Never a whole round more."""
    return need + min(math.ceil(need * AMITY_CUSHION), max(0, a_round - 1))


# ── in which order ───────────────────────────────────────────────────────────

def order_stops(stages: Sequence[Stage], sources: Mapping[str, Sequence[str]], start, where: Callable,
                days: Callable, slow: Callable = lambda port, material: 1.0) -> list:
    """[(place, stage or None, goods bought)] in the fewest days, from `start` to the last village.

    The best trip for every (goods aboard, place), each built from a shorter one, as
    `gathering_solver` does it. A village can only be next once its materials are aboard. `slow` is how
    many times as long a stop is where the shelf is thin."""
    made = {s.good: i for i, s in enumerate(stages)}
    bought = {m for s in stages for m in s.offer.materials if m not in made}
    none = sorted(m for m in bought if not any(where(p) for p in sources.get(m, ())))
    if none:
        raise CannotPlan(f"no known port sells {', '.join(none)}")
    sells: dict = {}
    for m in bought:
        for p in sources[m]:
            if where(p):
                sells.setdefault(p, set()).add(m)
    whole = frozenset(bought) | frozenset(made)
    last = stages[-1].good

    # Measured once for every two places, and one origin after the other: the chart keeps few maps.
    spots = [start, *(where(p) for p in sells), *(where(s.village) for s in stages)]
    legs: dict = {}
    for n, a in enumerate(spots):
        for b in spots[n:]:
            d = days(a, b) if a and b and a != b else 0.0
            legs[a, b] = legs[b, a] = _NO_WAY if d is None else d

    best = {frozenset(): {None: (0.0, ())}}
    for size in range(len(whole)):
        for have in [h for h in best if len(h) == size]:
            for at, (cost, path) in list(best[have].items()):
                here = where(at) if at else start
                nexts = [(p, None, goods - have) for p, goods in sells.items() if goods - have]
                nexts += [(s.village, i, {s.good}) for i, s in enumerate(stages)
                          if s.good not in have and set(s.offer.materials) <= have
                          and (s.good != last or len(have) == len(whole) - 1)]
                for place, stage, new in nexts:
                    stop = _A_STOP if stage is not None else _A_STOP * max(slow(place, m) for m in new)
                    total = cost + legs[here, where(place)] + stop
                    after = best.setdefault(frozenset(have | new), {})
                    if place not in after or total < after[place][0]:
                        after[place] = (total, (*path, (place, stage, tuple(sorted(new)))))
    return list(min(best[whole].values(), key=lambda t: t[0])[1])


# ── does it fit ──────────────────────────────────────────────────────────────

def _supplies(days: float) -> int:
    return math.ceil(2 * PER_DAY_EACH * days)


def _walk(stages: Sequence[Stage], order: Sequence, buys: Mapping[str, int], capacity: int,
          kept_days: float) -> Optional[tuple]:
    """([Stop], units of the last good carried away), or None when the goods do not fit somewhere."""
    aboard: dict = {}
    stops, got = [], 0
    most = capacity - _supplies(MIN_SUPPLY_DAYS)
    for place, i, goods in order:
        if i is None:
            aboard.update({m: buys[m] for m in goods})
            stops.append(Stop(place, buys={m: buys[m] for m in goods}, aboard=dict(aboard)))
        elif i < len(stages) - 1:
            s = stages[i]
            aboard = {m: q - s.takes.get(m, 0) for m, q in aboard.items()}
            aboard = {m: q for m, q in aboard.items() if q > 0}
            aboard[s.good] = aboard.get(s.good, 0) + s.gives
            stops.append(Stop(place, stage=i, aboard=dict(aboard)))
        else:
            s, room = stages[i], capacity - _supplies(kept_days)
            for n in range(1, s.rounds + 1):
                # What the rounds after this one take stays aboard; the rest goes overboard for what
                # this one gives (`overflow_dialog`).
                later = (s.rounds - n) * sum(s.offer.materials.values())
                got += max(0, min(s.offer.obtain, room - later - got))
            stops.append(Stop(place, stage=i, aboard={s.good: got}))
        if stops[-1].goods > (most if i != len(stages) - 1 else capacity):
            return None
    return stops, got


def plan_chain(offers: Mapping[str, Offer], final: str, most_rounds: int, *, capacity: int,
               kept_days: float, sources: Mapping[str, Sequence[str]], start, where: Callable,
               days: Callable, slow: Callable = lambda port, material: 1.0,
               low_yield: float = 1.0) -> ChainPlan:
    """The whole voyage for the rounds of `final` that bring the most away, the fewest that do.

    `where(name)` is a place's position, `days(a, b)` the days by sea between two. `kept_days` is the
    supply a full hold leaves room for at the last village. `low_yield` below 1 gathers for a round
    that gives less than was read. Raises `CannotPlan`."""
    order = order_stops(size_stages(offers, final, 1), sources, start, where, days, slow)
    order_of = [place for place, i, _g in order if i is not None]
    best, why = None, f"{offers[final].village} allows no more rounds today"
    for n in range(1, most_rounds + 1):
        stages = size_stages(offers, final, n)
        played = {v: sum(s.rounds for s in stages[:-1] if s.village == v) for v in order_of}
        short = next((s for s in stages[:-1] if played[s.village] > s.offer.rounds), None)
        if short is not None:
            why = (f"{n} rounds of {final} take {short.rounds} of {short.good} at {short.village}, "
                   f"which allows {short.offer.rounds}")
            break
        needs: dict = {}
        for s in stages:
            for m, q in s.takes.items():
                if m not in offers:
                    needs[m] = needs.get(m, 0) + q
        plan = ChainPlan(sorted(stages, key=lambda s: order_of.index(s.village)), [], needs,
                         {m: 0 for m in needs}, 0, capacity)
        by_good = {s.good: i for i, s in enumerate(plan.stages)}
        again = [(p, None if i is None else by_good[g[0]], g) for p, i, g in order]
        # The margin gives way before a round does.
        for buys in ({m: _with_margin(q, plan._a_round(m)) for m, q in needs.items()}, needs):
            walked = _walk(plan.stages, again, buys, capacity, kept_days)
            if walked is not None:
                break
        else:
            why = f"the goods for {n} rounds of {final} do not fit a hold of {capacity}"
            break
        plan.buys, plan.stops, plan.output = dict(buys), *walked
        low = walked[1] if low_yield == 1.0 else _walk(
            [*plan.stages[:-1], Stage(_lower(plan.stages[-1].offer, low_yield), n)], again, buys,
            capacity, kept_days)[1]
        if best is None or low > best[0]:
            best = (low, plan)
    if best is None:
        raise CannotPlan(why)
    plan, here = best[1], start
    for stop in plan.stops:
        stop.days = days(here, where(stop.place)) if here else None
        here = where(stop.place)
    logger.info(f"[chain] {plan.stages[-1].rounds} of {most_rounds} rounds of {final}: "
                + " -> ".join(s.place for s in plan.stops))
    return plan


def _lower(offer: Offer, by: float) -> Offer:
    return Offer(offer.good, offer.village, int(offer.obtain * by), offer.materials, offer.rounds)
