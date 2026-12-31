# One goal: the most profit per hour, and never out of supply (DESIGN, 2026-12-31)

The user's principle (2026-12-31): the many rules for negotiating, discarding, buying and supplies are
cases of one goal, so the bot should calculate the choice from the situation instead of keeping a fixed
number for each. Agreed measure: **the most profit per hour of play, with the fleet never out of supplies.**
Time is part of it: "direct or a route?" and "buy exact or in bulk?" become comparisons in ducats.

## What stays absolute

- Red gems are never spent. The anti-cheat limits are never traded for speed.
- **5 days of supply is the floor** for a voyage. Nothing is planned under it, and supplies are never
  discarded below it, whatever the goods are worth (user, 2026-12-31).
- A number that decides something expensive is checked before it is used. A calculation fed 158 for 1,158
  makes the same mistake a rule does (Turk Village, 2026-12-31).

## The three prices

| Price | How it is known |
|---|---|
| **A minute** | the run's expected profit over its expected minutes. Maya Blue, 2026-12-20: 345M in 3.5 h, 1.6M a minute. Mastic, 2026-12-31: 69M in 3 h 10 min, 0.36M |
| **A slot in the hold** | the sale price of the good that would fill it; **nothing while the hold is not full** |
| **A unit aboard** | a material: its share of the rounds it will still make, nothing beyond those. Supplies: nothing above the days still needed, not for sale below them. The good itself: its sale price |

Measured already: a chart day takes 56 s and a leg 7 min more (81 voyages, `brain/boom_watch.py`); a day
of supply is 64 slots.

## The decisions

**1. Supplies.** `days = max(5, days of the longest stretch + the way back to a harbour if it ends at a
village + 1)`. The game's days are taken as 0.8 of the chart's, the most seen on the voyages of
2026-12-30. Replaces 12 (missions), 7 (villages) and 6 (routes).

| Stretch | Chart | Carry | Today's rule |
|---|---|---|---|
| Naples to London | 9.1 | 9 | 12 |
| Dover to Las Palmas | 6.6 | 7 | 12 |
| Las Palmas to Cape Town | 13.9 | 13 | 12, so by a route |
| Cape Town to Hangzhou | 24.4 | 21 | 12, so by a route |
| Turk Village, kept on a full hold | 4 to Naples by the HUD | 5 | 7 |

**2. Direct or a route.** Direct costs `extra days x 64 slots x the price of a slot`. A route costs `the
minutes to plan it and to call at its ports x the price of a minute`. The cheaper one is taken.
- On the way OUT the hold has room, so a slot costs nothing: direct, with the supply configuration that covers it.
- On the way HOME with a full hold it depends on the good. One extra day is 1.0M in Mastic (15,903 each)
  and about 6M in Maya Blue (95,000 each): direct for the first, a stop or a route for the second.

**3. Discarding.** Discard what is worth least a unit first, while what comes in is worth more. Test cases:
- 972 Silverware for 129 Mastic (Turk Village, 00:03): refused, it was five more rounds.
- 265 Coffee and Wine no round could use, against 333 Mastic waiting (09:04 the same day): discarded. The
  rules took 41 supplies instead and 292 Mastic were lost, 4.6M.

**4. Buying.** The last batch is bought whole when `the extra units x their price` is less than `the minute
an exact amount takes`, and the hold has room. Naples, 08:00: 72 Silverware, 70,000 ducats, against 60 s.

**5. Which mission.** Expected profit over expected time, said before the run starts. This would have shown
Mastic at about a quarter of Maya Blue.

**6. Negotiating**, last: `chance x extra goods`, less what the amity lost costs in later rounds. That cost
is not known well enough yet.

## Order of work

1. The days left at sea are read in orange and red too. DONE: the text reader said 43 with 3 days left.
2. The fleet's real capacity is read at the start of a run, since the ships change.
3. Supplies, then direct or a route.
4. Discarding, then buying.
5. The price of a mission, then negotiating.

Each calculation is run beside the rule it replaces, on recorded runs, and where the two differ the user
sees it before the rule goes.
