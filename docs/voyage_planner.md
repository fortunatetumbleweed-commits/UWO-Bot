# The voyage planner: the most profit per hour, rounds and sales together

User, 2027-01-01: a fleet should carry a full load as long as the voyage permits. Guinea Pig and Reeves's muntjac are
made for the Pipe and are worth selling themselves. This is decided by a **planning module**, "which may use AI models
down the road to optimize the plan as the bot learns where the goods can be sold with good price".

| Part | What it does |
|---|---|
| `brain/barter_chain.py` | the plan as it has to be: the rounds of the last good, and what the villages before must make |
| `brain/voyage_planner.py` | every way to do more on the same voyage (`ways`), and the one worth the most (`choose`) |
| `brain/prices.py` | what goods sell for at each port, kept from every Sell page the bot has open anyway |
| `brain/experience.py` | keeps the rows ([experience.md](experience.md)) |

## What it weighs

A way is: more rounds at each early village, the port where each good's rest is sold, and perhaps one stop more before
the last village. It is only listed when the village allows the rounds, the goods fit at every stop beside 5 days of
supplies, and nothing a later village takes is sold. It is only chosen when the supplies that still fit beside the goods
reach the next stop, or a port on the way.

A minute of play costs what the plan brings for a minute without it, so a round has to earn better than that. Minutes: a
negotiated round, 8 for a stop, 2 for a sale, a purchase of some 200 units 2.2 (the middle of 102 in December 2026).

**Barrow** is the stop before Dene (user): 18.7 and 5.0 days by the chart where the straight way is 23.7. It is offered
because it is the last port that is on the way, not by name.

**What is left of the materials** makes one smaller round after the planned ones, which the game offers by itself (user,
2027-01-01: at Amis 11, 22 and 22 would have made 124 muntjac more, and the bot sailed without them). Not where a later
stage takes one of the materials, or barters at the same village: its rounds are one budget for the day.

## Prices

One unit aboard shows the price at every market the bot opens, so the goods in the hold are the samples (user). Kept: the
price and its index as read; worked out when asked: the middle of the last five at an index of 100%. A port where the good
was never seen counts as the worst port where it was, so a guess never beats a known price. **A good never seen on sale
counts for nothing**: no round more is played for it.

**Without landing** (`ReadCargoPrice`): World map → Trade tab → Trade Info → "Owned Trade Goods Recommendation" names one
good aboard, the one port the game would sell it at, its index and price. Read once before the voyage to each village after
the first, in port or at sea (user: "both in port or sailing"); it opens a map that is opened to sail anyway. Kept only when
the price less the gain beside it is the cost. Near Edo on 2027-01-01: Guinea Pig at Chang'an, 105%, 79,305.
**Nothing in the panel is tapped: the arrow beside the port sets sail for it at once.** Other ports need a landing.

Seen on 2027-01-01: Guinea Pig 53,692 at Jakarta and 56,060 at Banjarmasin. With these the Pipe voyage plays 6 rounds at
Bororó and not 1, and sells 3,613 Guinea Pig at Banjarmasin, some 200M for about 30 minutes.

## Not built

- An AI model that chooses among the ways: `choose` is the only thing it would replace.
- Keeping a unit of the last good (Pipe) aboard as a sample after the final sale.
- What a large sale does to a port's price; the tax, 7% at Jakarta, is not taken off.
- Two-day barters: there the clock decides, and the planner is not asked.
