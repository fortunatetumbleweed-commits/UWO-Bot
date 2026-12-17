"""What to SPEND to bring a port's investment up to target.

The arithmetic half of the investment task, kept away from the taps on purpose: deciding an
amount is reasoning, committing it is an irreversible action, and Guiding Principle #8's
corollary says those stay apart. This module proposes; the Bureau activity disposes.

## Every currency buys points at the SAME rate

    50,000 ducats        1 point
    bronze certificate   20 points          (= 1,000,000 ducats of value)
    silver certificate   2,000 points       (= 100,000,000)
    gold certificate     20,000 points      (= 1,000,000,000 — the user's own figure)

Confirmed live 2026-10-06: 2 bronze + 100,000 ducats raised the total by 42 points while
ducats fell by exactly 100,000 — so certificates SUBSTITUTE for ducats, they do not bundle
with them.

**So a certificate is not free, it is merely UNSPENDABLE ELSEWHERE.** That is the whole
reason to prefer it: a silver buys 2,000 investment points and nothing else in the game,
while the same 100M ducats also buys cargo, ships and crew. Spending the narrow currency
first is not a discount, it is keeping the wide one.

## The rule (user, 2026-12-10; goal revised 2026-12-12)

    the goal       this port holds >= 2,000 of OUR investment points
                   (the right panel's `Investment Point Goal`, the same figure as our own
                   row in the ranking)
                   AND the message at the foot of the Invest page says they will fall by
                   no more than 5% at the weekly calculation
    deeds first    as long as there are deeds, invest with deeds — at ANY ducat balance
    then ducats    only for what the deeds cannot cover, and never below 10 billion
    left alone     the 50,000 ducats the dialog opens with, whenever deeds pay, at ANY
                   balance: one point, and zeroing it cost a step (user, 2026-12-17).
                   Below 10 billion nothing is paid with ducats and no deeds
    stop           no deeds left and the balance at the floor: the goal may stay unmet

The target was 2,000, then 1,000 from 2026-12-10, and 2,000 again from 2026-12-12.

THE DROP IS A SECOND CONDITION, NOT A BIGGER FIRST ONE. A port invested in within the past two
weeks loses 5% a week; one that was not loses 7%, then 10%, 15%, 20% (user). So a port can hold
plenty and still be falling faster every week, and any investment resets it: on the 2026-12-09
recording the message read `70 points(7%)` before one silver letter and `150 points(5%)` after.
A port at target but past 5% therefore needs ONE more point — the cheapest payment the rules
allow, which `points_to_aim_for` expresses as a target so nothing else has to know.

`judge` below is how a run is told it SUCCEEDED: the before/after readings, the goal, and
whether the rules were kept — never "the last step reported success" (Principle #8).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

DUCATS_PER_POINT = 50_000

# What the invest dialog opens with in its Regular row: one point. Left there when the deeds pay,
# because taking it out costs a step at every port (user, 2026-12-17).
REGULAR_MINIMUM = 50_000

# Certificate denominations, in points. Ordered large to small for the greedy fill.
CERTIFICATES = (("gold", 20_000), ("silver", 2_000), ("bronze", 20))

REWARD_FLOOR = 500          # below this a port pays nothing at the weekly clearing
DEFAULT_TARGET = 2_000      # user, 2026-12-12 (was 1,000)
MAX_WEEKLY_DROP = 5         # percent; more means no investment in the past two weeks

# TERRITORY PORTS: only players of the nation that owns them may invest, and we sail for Spain, so
# every Invest button there is grey (user, 2026-12-15, after Groningen). These are the ones known.
CLOSED_TO_US = ("Groningen", "Amsterdam", "London")

# Ducats are never spent below this (user, 2026-12-10; was 1 billion). Deeds are not bound
# by it: they buy nothing else, so a fleet under the floor still invests with deeds.
DUCAT_RESERVE = 10_000_000_000


@dataclass(frozen=True)
class Payment:
    """What to put into one port's invest dialog."""
    certificates: dict = field(default_factory=dict)   # {"silver": 1, ...}
    ducats: int = 0
    points: int = 0            # what this payment actually buys
    shortfall: int = 0         # points still missing — 0 when the target is reachable

    @property
    def is_empty(self) -> bool:
        return not self.certificates and self.ducats == 0

    @property
    def reaches_target(self) -> bool:
        return self.shortfall == 0


def points_to_aim_for(held: int, target: int, drop: Optional[float]) -> Optional[int]:
    """The points a run has to reach: `target`, or one more than it holds when the port is
    there already but falling faster than `MAX_WEEKLY_DROP`.

    None when that cannot be said — at target with the drop unread. Below target the drop does
    not matter: the investment that closes the gap also resets it.
    """
    if held < target:
        return target
    if drop is None:
        return None
    return held + 1 if drop > MAX_WEEKLY_DROP else target


def plan_payment(current: int,
                 inventory: dict,
                 ducats: int,
                 *,
                 target: int = DEFAULT_TARGET,
                 reserve: int = DUCAT_RESERVE,
                 allow_gold: bool = False) -> Payment:
    """Cheapest way to reach `target` points at a port currently holding `current`.

    `inventory` is {"gold": n, "silver": n, "bronze": n} — missing keys count as zero.

    CERTIFICATES FIRST, largest that does not overshoot, then ducats for the remainder from
    whatever sits ABOVE the reserve. Gold is excluded by default: it is ten ports' worth of
    points, and spending it to clear one red port is the opposite of breadth. Pass
    `allow_gold=True` where a contested board makes the concentration right.
    """
    need = max(0, int(target) - int(current))
    if need == 0:
        return Payment()

    have = {k: int(inventory.get(k, 0) or 0) for k, _ in CERTIFICATES}
    spend: dict = {}

    for name, worth in CERTIFICATES:
        if name == "gold" and not allow_gold:
            continue
        n = min(have[name], need // worth)
        if n:
            spend[name] = n
            need -= n * worth
            have[name] -= n

    # THE REMAINDER IS WHERE THE WHOLE RULE LIVES, because the common case lands here: a port
    # holding 43 needs 1,957, which is LESS than a silver, so the no-overshoot pass above
    # takes nothing and would hand 97.85M ducats to a fleet with silvers in its pocket.
    # So top up with the SMALLEST certificate that covers what is left. Overshoot is bounded
    # by one denomination and the currency was unspendable elsewhere anyway.
    if need > 0:
        for name, worth in reversed(CERTIFICATES):
            if name == "gold" and not allow_gold:
                continue
            if have[name] > 0 and worth >= need:
                spend[name] = spend.get(name, 0) + 1
                have[name] -= 1
                # WHAT THE BIG ONE MADE NEEDLESS STAYS IN THE POCKET. 50 bronze were all there
                # were, a silver had to finish the job, and it would have done all of it (live
                # 2026-12-13 at Massawa: 3,000 points paid where 1,463 were needed).
                over = worth - need
                for small, each in reversed(CERTIFICATES):
                    spare = min(spend.get(small, 0), over // each)
                    if spare:
                        spend[small] -= spare
                        over -= spare * each
                spend = {k: n for k, n in spend.items() if n}
                need = 0
                break

    ducats_spent = 0
    if need > 0:
        spendable = max(0, int(ducats) - int(reserve))
        ducats_spent = min(need * DUCATS_PER_POINT, spendable)
        # Only whole points are worth buying; a part-point buys nothing.
        ducats_spent -= ducats_spent % DUCATS_PER_POINT
        need -= ducats_spent // DUCATS_PER_POINT

    points = (int(target) - int(current)) - need
    return Payment(certificates=spend, ducats=ducats_spent,
                   points=points, shortfall=need)


# ── Did the run SUCCEED? The before/after criterion (docs/learn_mode.md §6) ──────────────

SUCCESS = "success"                  # >= target, falling <= 5%, and every rule was kept
STOPPED = "stopped"                  # short of target, and the rules allow nothing more
SHORT = "short"                      # short of target, more could still be paid
NOTHING_SPENT = "nothing_spent"      # nothing moved — safe to try again another way
SPENT_NOT_GAINED = "spent_not_gained"  # ducats left that the points do not account for
RULE_BROKEN = "rule_broken"          # the goal may be met, but money was spent against the rule
UNREADABLE = "unreadable"            # a reading is missing — no verdict, never a guess

# Usable deeds, as `plan_payment` spends them by default: gold is never spent on one port.
_USABLE = {name: worth for name, worth in CERTIFICATES if name != "gold"}


@dataclass(frozen=True)
class Reading:
    """What the screen showed at one moment. Observations only (Principle #2).

    `points` is OUR investment in this port — `Investment Point Goal`, read with no dialog
    over it. `ducats` is the top bar. `deeds` is what the invest dialog OFFERED, the only
    place they are shown; None when it was not read. `drop` is the percent the foot of the
    Invest page says the points will fall by; None when it was not read.
    """
    points: Optional[int]
    ducats: Optional[int]
    deeds: Optional[dict] = None
    drop: Optional[float] = None


@dataclass(frozen=True)
class Judgement:
    verdict: str
    why: str
    broken: tuple = ()          # each rule the run broke, in words
    unchecked: tuple = ()       # each rule the readings could not check


def judge(before: Reading, after: Reading, *,
          target: int = DEFAULT_TARGET, reserve: int = DUCAT_RESERVE) -> Judgement:
    """Whether an investment run succeeded, from what the screen showed before and after.

    The arithmetic is the game's own, confirmed live: every currency buys at the same rate,
    so the points gained, less what the ducats bought, is what the deeds bought.
    """
    if None in (before.points, after.points, before.ducats, after.ducats):
        return Judgement(UNREADABLE, "a before or after reading of points or ducats is missing")

    gained = after.points - before.points
    ducats_spent = max(0, before.ducats - after.ducats)
    deed_points = gained - ducats_spent // DUCATS_PER_POINT
    aim = points_to_aim_for(before.points, target, before.drop) or target
    need = max(0, aim - before.points)
    broken, unchecked = [], []

    if deed_points < 0:
        return Judgement(SPENT_NOT_GAINED,
                         f"{ducats_spent:,} ducats left but only {gained:,} points came — "
                         f"something was paid for and not received")

    if before.deeds is not None and deed_points > sum(
            int(before.deeds.get(name, 0) or 0) * worth for name, worth in CERTIFICATES):
        # Every currency buys at one rate, so more points than the deeds and the ducats account
        # for means a reading is wrong, and this is not a result to believe.
        return Judgement(UNREADABLE, f"{deed_points:,} points came that neither the ducats nor "
                                     f"the deeds held account for")

    if ducats_spent:
        if after.ducats < reserve and not (deed_points and ducats_spent <= REGULAR_MINIMUM):
            broken.append(f"ducats were spent down to {after.ducats:,}, below the "
                          f"{reserve:,} floor")
        if before.deeds is None:
            unchecked.append("deeds first — the deeds held before were not read")
        else:
            usable = sum(int(before.deeds.get(k, 0) or 0) * w for k, w in _USABLE.items())
            if deed_points < min(usable, need):
                broken.append(f"ducats were spent while deeds worth {usable:,} points were "
                              f"held; the deeds bought only {deed_points:,}")
            elif deed_points >= need and (not need or ducats_spent > REGULAR_MINIMUM):
                # The deeds covered the need on their own, so no ducat was required beyond the
                # minimum the dialog opens with.
                broken.append(f"{ducats_spent:,} ducats were spent although the port "
                              f"already held {before.points:,} of {target:,}" if not need else
                              f"{ducats_spent:,} ducats were spent although the deeds "
                              f"covered the {need:,} points needed")
    if broken:
        return Judgement(RULE_BROKEN, "; ".join(broken), tuple(broken), tuple(unchecked))

    if after.points >= target and after.drop is None:
        return Judgement(UNREADABLE, f"the port holds {after.points:,} of {target:,}, but how "
                                     f"much it will fall by was not read", (), tuple(unchecked))

    if after.points >= target and after.drop <= MAX_WEEKLY_DROP:
        how = ("already held before the run" if not gained and not ducats_spent else
               f"{before.points:,} -> {after.points:,}: deeds bought {deed_points:,}, "
               f"ducats {ducats_spent // DUCATS_PER_POINT:,}")
        return Judgement(SUCCESS, f"the port holds {after.points:,} of {target:,} and falls "
                                  f"by {after.drop:g}% — {how}",
                         (), tuple(unchecked))

    # THE GOAL IS NOT MET. Whether that is the rules stopping it or the run giving up early
    # depends on whether anything was left to pay with.
    if before.deeds is None:
        deeds_left = None
    else:
        usable = sum(int(before.deeds.get(k, 0) or 0) * w for k, w in _USABLE.items())
        deeds_left = usable - deed_points > 0
    ducats_left = after.ducats - reserve >= DUCATS_PER_POINT
    where = f"the port holds {after.points:,} of {target:,}"
    if after.points >= target:
        where += f" but falls by {after.drop:g}%, over the {MAX_WEEKLY_DROP}% allowed"
    if deeds_left is False and not ducats_left:
        return Judgement(STOPPED, f"{where}; no deeds left and ducats at the "
                                  f"{reserve:,} floor — the rules allow no more",
                         (), tuple(unchecked))
    if not gained and not ducats_spent:
        return Judgement(NOTHING_SPENT, f"{where}; nothing was spent", (), tuple(unchecked))
    return Judgement(SHORT, f"{where}; more could still be paid", (), tuple(unchecked))
