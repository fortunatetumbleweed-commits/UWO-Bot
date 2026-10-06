# Exploration, Fishing, and Port Investment

Loaded from CLAUDE.md on demand.

## Exploration
- **Sea Exploration**: use spyglass from ship.
- **Land Exploration**: anchor near land; has regional traits, min days,
  tool selection.
- **Villages**: recruit crew or gather supplies via gifting (ducats) or
  looting.

## Fishing
Separate mini-game mode:
- Requires Fishing Mode on a sailing ship.
- Energy system: 1 energy per 5 attempts; auto-fishing available.
- Equipment: rod + paste, 5 tiers (Cheap → Legendary); paste lasts 90 sec.

## Port Investment System
Ports have a weekly investment leaderboard.  Players and guilds invest
ducats into a port to gain ranking rewards and influence.

**Investor rewards** (distributed weekly based on ranking):
- Blue gems — premium currency usable across many game systems
- Ducats — direct cash return
- Investment chests — contain blue gems, investment season tokens, and
  other items
- Investment season tokens — spent at the current season's shop for
  exclusive items

**Mayor** — the player holding the highest investment AT THE MOMENT OF THE
WEEKLY CLEARING (user, 2026-10-06), not an average or a cumulative total:
- Rotates every week, and can be taken by being overtaken right up to the
  deadline — which is what makes the top of a board contested rather than
  settled.  Observed 2026-10-06: `VillaBajo` holding one port for **7
  consecutive weeks**, and at Syracuse rank 1 sat at 2,739,318 against rank 2
  at 1,592,180 — a gap that only makes sense as a defence of the mayorship.
- Can raise or lower taxes for specific countries (affects all traders at
  that port)
- Can set market events (temporary price changes, special goods
  availability)
- Receives the largest share of weekly rewards

**Allied nation** — the port flies the flag of the NATION with the highest
total investment (user, 2026-10-06), shown on the Bureau's top screen as an
`Allied Port` badge with an occupied percentage (observed: Netherlands,
19.94%).  This is why the Invest sub-menu's leaderboard has `Nation` and
`Guild` scopes beside `Private`: three contests run over the same points.

**Investment points DECAY, and the rate escalates with neglect** (user,
2026-10-06).  The rate depends ONLY on how long since that port was last
invested in, and is the same everywhere — two ports differ only because they
were last invested in different weeks:

    weeks since last investment   1-2     3     4     5     6+
    weekly decay                   5%    7%   10%   15%    20%

Investing RESETS the clock to the first band.  Measured live 2026-09-27: a
port holding 302,238 was warned it would lose `45,336 points (15%)`, and one
holding 43 would lose `9 points (20%)` — both exact.

Two consequences:
- **Priority is points × rate, not points.** Syracuse at 302,238 × 15% bleeds
  45,336 a week; a larger holding freshly invested at 5% bleeds less.  Ranking
  by holdings alone gets this backwards.
- **The rate is DERIVABLE, not perceivable.** Record when each port was last
  invested in and recompute the band — the observation is the date, the rate
  is the conclusion (Guiding Principle #2).  The red `!` on Company Overview >
  Investment Progress marks two weeks or more and is a cross-check, not the
  source.

**The world map is the work list.**  In Invest mode each investable port
carries a pill under its name plate holding the PLAYER'S OWN points there
(confirmed 2026-10-06: a port showing `43` read `43 / 500` inside its Bureau):

    red glyphs     rgb(229, 27, 26)    below 500
    dark glyphs    rgb( 98, 99, 109)   at or above 500
    no pill at all                     not investable — another nation's territory

Read it by COLOUR, never by OCR: red-minus-blue is above 199 for every red pill
and below zero for every dark one, a two-hundred-point gap with nothing near the
boundary.  `Lisboa`, `Faro`, `Azores` and `Madeira` all show bare name plates.

**Why aim at 2000 rather than 500** (user, 2026-10-06): at the 20% worst-case
band, 2000 takes about seven weeks to fall back under 500, where 500 would go
red again the following week.

**Bot strategy implications:**
- Investing in ports the bot trades through regularly generates passive
  blue gem / ducat income.
- Mayor tax changes affect trade profitability — the KB should track
  current tax rates per port.
- When scouting a new port, the city overlay (`port_arrival_overlay`)
  shows current mayor and top investors — useful for assessing how
  competitive a port's investment scene is.
- Investment is done at the **Bureau** — present at every port, same as
  any other building.
- Long-term: owning mayoralty on key trade ports gives price-control
  advantage.
