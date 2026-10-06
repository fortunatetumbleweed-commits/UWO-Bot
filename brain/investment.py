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

## Why the target is 2,000 and not 500

500 is the floor for receiving ANY weekly reward, so a port below it pays nothing. But
points DECAY, and the rate escalates with neglect (5/5/7/10/15/20% by weeks since the last
investment) — a port left at 500 is red again the next week, while 2,000 survives about seven
weeks of the worst band.

That trade is decided by what a revisit COSTS, and the fleet must SAIL to each port and walk
into its Bureau (user, 2026-10-06). Voyages are the expensive part of this task by a wide
margin, so the right target is the one that minimises revisits — which is what 2,000 is.
"""
from __future__ import annotations

from dataclasses import dataclass, field

DUCATS_PER_POINT = 50_000

# Certificate denominations, in points. Ordered large to small for the greedy fill.
CERTIFICATES = (("gold", 20_000), ("silver", 2_000), ("bronze", 20))

REWARD_FLOOR = 500          # below this a port pays nothing at the weekly clearing
DEFAULT_TARGET = 2_000      # ~7 weeks of worst-case decay before it falls back under 500

# Kept for running the fleet — cargo, repairs, crew (user). Investment never eats into it.
DUCAT_RESERVE = 1_000_000_000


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
