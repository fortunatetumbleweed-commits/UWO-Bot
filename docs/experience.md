# Experience: what earlier runs met, for situations like them

User, 2027-01-01: an Experience module "that use past experiences to learn so it can better to handle it for new
situations". `brain/experience.py`, one file of rows per kind in `memory/knowledge/experience/`.

Two rules:

- **A row is what was seen, never the lesson.** The lesson is worked out each time it is asked for.
- **A new situation goes by the ones most like it.** With none alike, the bot does what it did before.

## Voyages

The chart knows the distance and not the wind. What the user told about the days shown:

- before sailing the game seems to count with a speed of 27, the most a ship has outside the arctic (31 there);
- the fleet usually does over 28, by its parts and appellations, so it arrives sooner; heavy rain or snow slow it;
- the ETA at sea is for the speed of that moment, so it moves with the weather.

So a voyage is kept as **ETA × speed**, which is the way itself and the same in rain. `SailRunner` keeps one row a
voyage, from the second reading at sea on; not on a planned route, whose ETA is the whole route's.

`sea_distance.days_expected` takes the three voyages most like the new one (beginnings and ends near each other, for
its length) and goes by the slowest. `days_to_carry` adds 2 days, and that is what decides whether a leg is sailed
straight. Checked on 45 voyages of December 2026, each told from the others:

| | average error | most days short |
|---|---|---|
| the chart's clock alone | 2.3 days | 0.8 |
| with the voyages like it | 0.85 days | 1.1 |

## Another kind

Name what a situation is and how unlike two of them are, `Experience("kind", apart)`; `record` what was seen, and ask
`like` before deciding. Check it on the rows kept, each told from the others, before it decides anything.
Candidates with rows already in the logs: price and index by port and season, amity spent on a negotiation, which
step an unread screen needed.
