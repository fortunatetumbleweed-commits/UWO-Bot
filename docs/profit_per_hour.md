# One goal: the most profit per hour, and never out of supply (DESIGN, 2026-12-31)

The user's principle (2026-12-31): the many rules for negotiating, discarding, buying and supplies are
cases of one goal, so the bot should calculate the choice from the situation instead of keeping a fixed
number for each. Agreed measure: **the most profit per hour of play, with the fleet never out of supplies.**
Time is part of it: "direct or a route?" and "buy exact or in bulk?" become comparisons in ducats.

## What stays absolute

- Red gems are never spent. The anti-cheat limits are never traded for speed.
- **5 days of supply is the floor** when discarding: supplies are never thrown out below it, whatever
  the goods are worth (user, 2026-12-31). It is not a reserve to ARRIVE with: a leg is sailed when the supplies
  last it, and 17 days are enough for a port 14 to 16 away. In a planned route no leg but the first and the
  last is shorter than 5 days (user, 2027-01-01).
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

**1. Supplies.** BUILT 2026-12-31, not sailed yet. Two questions, because room is free on the way out and
dear on the way home.
- *Is a leg covered?* Its days by the chart, plus the way back to a harbour if it ends at a village, against
  what is aboard. The chart's days are used whole: 27 voyages of December took at most 0.83 of them (at 90 s
  a day) and the game's own estimates run up to 0.99.
- Making room before a village keeps the days there and on to a harbour (Hangzhou, 2027-01-01: Custom was
  picked for the room, 14 days for a voyage of 14; the fleet was sent to Aceh for supplies).
- *How much does a full hold leave room for at the village?* `route_stops.days_kept_at`: the most of 5, the
  way back to a harbour, and the longest leg the way home cannot avoid. The whole way home if that is at
  most 3 days more. Bergen from Svear keeps 5.8 and goes direct; Narvik, 8.8, stops once.

It replaces 12 days when planning the hold and 7 at the village: 5 for most villages, 6 for Mura and
Tucano. A village too far inland for the chart (Hutu) keeps 7. `carrying N days of supply` still fixes it.

**2. Direct or a route.** BUILT with it. The harbour answers, since it shows the goods aboard: direct when one
of its supply configurations covers the leg, now on the way home too. Else a route with no leg longer than
what is really aboard. A saved route is sailed only if the supplies last for its longest leg; before, it was
sailed whatever was aboard.

THE PRICE OF THE GOOD DROPS OUT. A day of supply takes 64 of about 4,900 slots, 1.3% of the run's profit, and
so do 2.7 minutes of 3.5 hours. A dearer good raises both alike. A stop of 8 minutes is worth 3 days.

The port near a village is called at only when the supplies do not cover the way there and back to a harbour,
and no configuration does either (user, 2026-12-31). Before, it was called at whenever it was on the way.

**Supplies not carried at all are the best ones** (user, 2026-12-31). Tainan to Dene was 24 days by the
chart, and with the way to a harbour 28, so the fleet changed from Trade (25 days) to Adventure (35). The
game said 12. The chart is a Mercator map, stretched towards the poles. A mission now counts
`days_by_latitude` and 2 days more, never above the chart's count; over 38 voyages of these logs the game's
days were never more than 1.3 above `days_by_latitude`. Dene comes to 20, which Trade covers, and its
1,621 of supplies would have left room for all 2,750 Pipe.

**3. Discarding.** Built 2026-12-31, the user's rule: take as much of the output as possible, and make the
room in this order (`actions/overflow_dialog.py`):

1. Water and food, down to what the longest leg needs and a day more, all of it at once, so no later round
   has to do it again. The larger of the two goes first; the other only when that does not make the room.
2. Goods no barter here uses.
3. Materials beyond what the rounds left can use.

Under 100 units waiting, and none to come, the card is just received. The unit-price view it started from:
Discard what is worth least a unit first, while what comes in is worth more. Test cases:
- 972 Silverware for 129 Mastic (Turk Village, 00:03): refused, it was five more rounds.
- 265 Coffee and Wine no round could use, against 333 Mastic waiting (09:04 the same day): discarded. The
  rules took 41 supplies instead and 292 Mastic were lost, 4.6M. FIXED 2026-12-31: spare materials go
  first, and supply above the days kept covers the rest.

**4. Buying.** The last batch is bought whole when `the extra units x their price` is less than `the minute
an exact amount takes`, and the hold has room. Naples, 08:00: 72 Silverware, 70,000 ducats, against 60 s.

**5. Which mission.** Expected profit over expected time, said before the run starts. This would have shown
Mastic at about a quarter of Maya Blue.

**6. Negotiating**, last: `chance x extra goods`, less what the amity lost costs in later rounds. That cost
is not known well enough yet.

## Order of work

1. The days left at sea are read in orange and red too. DONE: the text reader said 43 with 3 days left.
2. The fleet's real capacity is read at the start of a run, since the ships change.
3. Supplies, then direct or a route. DONE.
4. Discarding, then buying.
5. The price of a mission, then negotiating.

Each calculation is run beside the rule it replaces, on recorded runs, and where the two differ the user
sees it before the rule goes.
