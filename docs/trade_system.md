# Trade System

The most bot-relevant subsystem.  Loaded from CLAUDE.md on demand.

Core rule: buy below 100% price index, sell above 100%.

## Price signals
- ≤ 90% → recommended buy (shows in Recommended Purchase List)
- ≥ 110% → recommended sell (shows in Recommended Sell List)
- 7-day price trend graph with Min/Max shown on each good

## Mate abilities that improve trading
- **Purchasing** — buy-price discount
- **Sales** — sell-price surcharge
- **Negotiation** — additional market negotiation options
- **Accounting Room assignment** — shows nearby city prices on map

## Price events
Temporary boosts / crashes on individual markets:

| Event | Effect |
|---|---|
| Soaring | Price spiking up |
| Plunging | Price crashing |
| Trending | Moderate rise |
| Overflowing | Oversupply crash |
| Booming | Demand surge |

## Major Trends
Server-wide events, visible on the World Map:

- Shared budget parameter — all players spend from the same pool; depletes
  when 0% or 1 hr passes.
- After budget depletes prices stay 100–125% (guaranteed floor — safe to
  sell even after the trend ends).
- Budget size depends on concurrent players, city location, and trend type.

| Type | Cycle | Affected goods |
|---|---|---|
| Festival | 2 hr | Foods, Seasonings, Luxuries |
| Plague | 3 hr | Sundries, Medicines, Textiles |
| Flood | 5 hr | Foods, Wares, Fabrics |
| War | 7 hr | Livestock, Weapons, Firearms |
| Sponsor | 11 hr | Dyes, Crafts, Artworks |
| Development | 13 hr | Wares, Ores, Liquors / Foods |
| Boom | 17 hr | Metals, Artworks, Jewelries |
| Extravagance | 19 hr | Crafts, Spices, Perfumes |

Example prices during trends: Foods 299–319% (Festival), Metals 151–171%
(Boom), Ginseng (Medicines specialty) 242–262% (Plague).

## Trade Points
- Accumulate per Trade Area when profits exceed threshold.
- 1 000 points → random reward based on Company Level.
- Rest Points provide multipliers for lower daily profits (applied after
  midnight).

## Sales Sets
Selling specific good combinations triggers a multiplier; changes weekly
per market.  Sales Set UI elements:

1. difficulty
2. multiplier amount
3. achieved (green)
4. required goods + qty
5. profit thresholds
6. total multiplier
7. Rest Points
8. total Trade Points
9. max multiplier limit (increases with Trade Strategy Expertise)

## Tax
Applied to foreign-nation markets after Beginner Benefits end.  Exemptions:
- Tax Permits (bought with Blue Gems at the nation capital Palace; have
  expiry dates)
- National Reputation
- Admiral titles
- City traits
- Expertise bonuses

## Market Events (mayor-controlled)
Set from Bureau → *Manage Market Event*, 1 hr duration, consume currency:

- **Urg. Buy** — selected goods sell higher
- **Urg. Sale** — selected goods purchase lower
- **Bazaar** — selected trade good *type* sells higher
- **Closeout** — selected trade good *type* purchases lower
- Consecutive mayoral terms unlock additional event types and more good
  designations.

### A barter run that sells at the bazaar (BUILT, 2026-12-27)

`barter <good> at <village>, and sail to <port> and sell at the bazaar`. The fleet does the run as
usual and arrives; then `brain/bazaar_runner.py` asks for one thing at a time:

1. `LookAtGood` — the good's category, off its tile on the Sell page;
2. `ReadEventSchedule` — World Map → *Trade Event Schedule*, for that category at that port;
3. `WaitAshore` — stand in port until it opens, looking at the screen every 10 minutes;
4. `SellHold(only, min_index=150)` — sell that good at a price index of 150% or more. Below it, wait
   75 s and look again, until the window closes.

First live sale, Gdansk 2026-12-27: ashore at 21:44 with Holiday Cookie at 92%, sold at 22:02 at 190%
for 1,855,462,616 ducats after one haggle.

**It never sells at the ordinary price.** No bazaar listed, one more than 3 hours off, or one that
closes first: the goods stay aboard and the run says why. Run the same command again to carry on
from there. A command without the words sells on arrival, as before. The schedule is sorted by time
and only its first page is read, which is far more than 3 hours.

### Booms (BUILT 2026-12-27; no boom caught live yet)

One good sells at 10 to 19 times its price at one port. The world map says so at the top ("Valhomas
Boom occurred in Jeju."); tapping that opens the port's City Info, with the price range and what is
left of the amount the port will buy.

- **When**: fixed Korean hours, not every time, up to 15 minutes late (user). The 22 in the logs all
  fit 04, 12 and 20 o'clock.
- **How long**: the refresh on each hour takes 5, 10, 20, 30, then 35% of the amount, and other
  players sell into it all the while. Jeju: 53% left 1 hour 40 after noon, 44% ten minutes later.
- **The unit price, and where the good comes from** (`ReadBoomOffer`): Trade tab → *Booming Notice*
  → `>`; the pin beside the good opens its Source, which lists ports or villages.

`python run_boom.py` only looks, `--plan` also prices it and says whether it is worth it, `--catch`
goes. Every look is a line in `memory/knowledge/booms.jsonl`. `brain/boom_catch.py` stays home when:

- the village has never been entered. The Source names it all the same, but the map draws it as `???`
  and its barter cannot be read until the player goes in once (user, 2026-12-27). Any barter mission
  stops there, before buying;
- a barter mission is unfinished, or (for a village good) other goods are aboard, which it would sell;
- the fleet would arrive over 90 minutes after the start (150 for the 4 o'clock one, which sells
  slower; user, 2026-12-28), or once the port has bought its
  fill, at the pace others are selling: while any is left it takes the whole cargo (user, 2026-12-28). A chart day is
  56 s and a leg 7 min, fitted to 81 voyages of December 2026; the game's own days are about 0.77 of
  the chart's; a voyage through a canal is two legs;
- a unit sells for under 300,000 ducats, by the low end of the price range (user, 2026-12-29);
- the profit is under 300M. A port good fills the hold, at its ordinary price at the dearest;
  a barter's materials are put at 75M.

A port good is bought at the nearest source until the hold takes no more, with *Apply Load Ratio* on
(the game keeps the supplies' share free: 4,536 of 5,401 went in at Portobelo, 2026-12-28),
or until it is time to sail (`Hold(fill=True, until=…)`); a village good is an ordinary barter mission ending
"and sell at the boom". Before the last voyage the notice is read again (`BoomStillOn`), and the sale
wants an index of 500% or more on the tile. When it is over the goods stay aboard, in a harbour: a
fleet at a village sails to the nearest port first.

### Selling into a Bazaar — measured flow (Bremen, 2026-08-24)

First live event sale: **1,644 Box of Nutmeg at 211% → +595,535,712 ducats.**

**What to sell at a bazaar** (user, 2026-12-31). The scales icon on a row of the schedule opens *Event
Recommendations*: every bazaar to come, its expected price range, and the goods players sold most at
that port's past bazaars with each one's share (Dublin, Jewelry: Balas Ruby 96%, 150-160%). The list is
empty for a port with no such bazaar behind it. The pin on the row opens Location Info, whose Move
sails. Read by hand so far; the bot does not use it yet.

**Reading the schedule.** World map → *Trade Event Schedule* (bottom-left). The table is
`Market Event | Trade Goods | Fixed-term | Location`, read column-anchored by
`vision/trade_event_reader.py`. **Times are Korean (UTC+9)** — not local, not in-world — so
everything is handled timezone-aware. The list scrolls; a clipped row comes back with
`start=None` rather than an invented time.

**Getting there.** Each row has two right-edge buttons: scales (trade info) and the
**location pin**. The pin does *not* sail — it opens a **Location Info** dialog (city,
`Nearby` badge, mini-map) and its gold **Move** button commits the voyage. On arrival the
player walks to the market unaided, so no world-map search and no saved route are needed.

**Confirming departure.** Read the **speed**, which the game prints in knots in the tile-strip
left of the mini-map: `>0` is under way, `0.0` is the speed-0 bug. This is the direct answer
and confirms departure immediately, rather than waiting a game-day for the older test (falling
ETA / rising day-at-sea) — which cannot answer these hops at all, since a 1-day ETA has no
finer granularity to fall through and the trip is over in ~90 s.

Two caveats, both learned live: `read_speed` needs `locate=True`, because its fixed crop is an
offset from a `MINIMAP_CROP` constant the UI has drifted ~120px away from (the mini-map's real
left edge measured x≈1862 against a constant saying 1984, so the crop landed inside the disc
and returned None on every at-sea frame). And an unreadable speed is *unknown*, not stopped —
it falls through to the ETA test, with **arrival** as the final confirmation. A `0.0` read
immediately after the tap is not a verdict either; the ship may still be accelerating.

The band is located from the mini-map rather than hardcoded, and is deliberately generous:
**speed is the only decimal in that strip** (wind and current are integers), so the
`\d{1,2}\.\d{1,2}` pattern disambiguates it without needing precise geometry.

**Confirming the bazaar before selling.** Two cues on the Sell tile, both measured:
- a **green banner carrying the literal word `Bazaar`** — machine-readable, so no colour
  threshold needs calibrating;
- a **price index far above normal**: 211% against the 96-99% of the ordinary goods beside
  it. `BAZAAR_MIN_INDEX = 150` gates the sale.

Sell **only** that category. The rest of the hold is at ordinary pricing and is often barter
materials the mission still needs.

**Perception gotcha.** A tile wearing the banner is detected *clipped* — OmniParser returns
432x181 where its neighbours are 435x231. The width is dead-on; only the height is short, and
the index text falls *below* the clipped box. Both the grid's congruence filter and the
cell's text pickup allow for this (`vision/grid_detector.py`, `vision/market_reader.py`), and
the grid keeps one cell per slot so the clipped twin of a normal tile is not read twice.
