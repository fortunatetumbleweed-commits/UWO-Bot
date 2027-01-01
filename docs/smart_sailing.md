# Smart sailing — voyages longer than one load of supplies

Sailing management that investment, trade and barter all use (user, 2026-12-17). Two parts:

1. **Route planning (BUILT, 2026-12-17).** A voyage longer than the supplies is planned in the
   game's own route planner and sailed as one voyage. The game resupplies the fleet as it passes
   each stop: it does not put in, and the fleet stays at sea (Pernambuco, 2026-12-17: the days of
   supply went back to 38, the ETA kept counting down).
2. **Supply management at sea (NOT BUILT).** When the fleet is *not* on a planned route, has less
   than 5 days of supply and more than 5 days still to sail, it puts in at the nearest port, ideally
   one along the way, to resupply. This belongs to the sea activity's reading of the HUD
   (`days of sailing left`, `ETA`) and the sea runner's decision; `brain.sea_distance` already
   answers "nearest by sea".

## Before a route is planned (user, 2026-12-31)

A mission plans a route only when nothing quicker does. In this order, with what the supplies really last:

1. **Straight**, when what is aboard lasts.
2. **Straight to one port on the way, and straight on**, when that port is no more than a day out of the
   way and each leg leaves the 5 days the fleet keeps. Buenos Aires → Cape Town → Jakarta on Trade's 25
   days. No route and no other supply setting. A stop took 2.5 minutes, a route 6.
3. **Straight on another supply setting**, when the harbour has one that lasts.
4. One port on the way, up to 3 days round.
5. **A route**, its legs as long as the supplies allow with 5 days kept. 12 is only what is assumed when
   the supplies were never read.

Where the user gave the stops (`planned_routes.json`), only those are offered: the chart alone would go
from Tainan to Dene by Barrow. The code is `_DirectIfSupplied` in `brain/mission_runner.py` and `one_stop`
in `brain/route_stops.py`.

## The route planner, as the game draws it

World Map → Route tab → **Empty Slot** opens it. The tabs go; **Cancel / Undo / Save** come up.

| What | How it is read (`vision/region_detectors/route_planner.py`) |
|---|---|
| planner open | Undo and Save among the bottom buttons |
| the stop added last | a YELLOW disc, 28-38 px, with a dark chip to its right; earlier discs turn white |
| the leg's days | the chip's `⚑ Nd`, read at full size with the flag cut off: the whole chip reads `9d` as `hgd` |
| can the fleet sail it | the leg into the disc is bright GREEN, or CRIMSON when the fleet lacks ice breaking or seaworthiness; the planner routes through red legs all the same |
| resupplies | `Remaining Supply Count: 20(-k) / 20`, k = stops − 1, of the **20 a DAY** |
| save card | `Can enter up to 20 characters`, the name the game filled in (`Sailing Route 1`), and a gold OK that OmniParser does not always see |
| the slot | one `Empty Slot` row. **The `+` rows buy a slot for 1,400 RED GEMS** — never tapped; `game_rules` cancels their card |

The fleet's own port is not a stop: the first disc is the first place sailed to. Save turns gold at
two stops, so a destination one leg away needs no route (`PlanRoute` cancels and says so).

## How a route is planned (`brain/activities/route_planner.py`)

`PlanRoute(to, origin, leg_days)` is a `WorldMapActivity` goal; the planner hides the tabs, so it is
handled before the tab is checked. One action a step:

1. the Route tab, `Empty Slot` — or, with no empty slot, the bin of a route **this bot saved**
   (`memory/knowledge/world_map/bot_routes.json`); with only the user's routes, BLOCKED;
2. the map to its normal level, then one level out (a two-week leg fits on the screen), then
   **My Location**: the fleet's port is now the middle of the screen, which anchors the chart;
3. the next stop: `brain.route_stops.next_stops` offers the ports the chart puts within
   `leg_days / 0.67` that leave less to sail, the destination first, then the one that leaves the
   least — **the fewest stops** (user: the 20 is a day's allowance). The map is dragged until
   the port is in view (`map_shift` measures the drag), then zoomed in one level, where the ports
   stand apart, and **the port's name is tapped there** (user, 2026-12-26). Its castle is tapped
   from further out only when the name tap added nothing and no other port is close, or at the
   edge of the map, where the port cannot be brought to the middle;
4. the next step checks it: a new yellow disc **on that castle**, a leg not red and not over
   `leg_days`. Otherwise **Undo**, and the next port. A tap that adds nothing is tried once more.
   **A stop plainly good is taken while still zoomed in**, and a next port in view is tapped from
   there. Only a yes is believed at that level: of the 23 stops recorded by then every badge read
   there had its days right, but red flags made four green legs read as red. So a leg not clearly
   green, days unread or too long, or a resupply count that did not go up is judged zoomed out;
5. at the destination, **Save**, then the card's **OK**; done when the list shows the name.

The chart only offers; the game decides. Its days run 0.67–0.99 of the chart's, and the ratio
belongs to the LEG, not the world: down the Pacific 0.67–0.74, north up the Atlantic 0.88–0.99.
So a port refused for its days teaches how far a leg goes **from that stop** (`reach_from`), and
the next offers from there shrink to match — from Buenos Aires the Caribbean is not offered port
by port after Port Royal came back 16 days. Days far off the chart's (under half, over 1.3x) say
the stop went in on some other port, and teach nothing.

### What the live runs of 2026-12-17 taught

* **A drag is short and is measured.** A 700 px swipe flings: one took the map from Ohlone past
  Valparaíso into the cloud, where `map_shift` cannot match. Drags of at most (450, 250) move the
  map 2.2 px a finger px. `map_shift` is believed, **a move of nothing included**: at the edge of
  the world the map stops, and taking the asked move instead put the reckoning 430 px out.
* **The ports in view correct the reckoning, by a vote.** Each number drawn on the map is paired
  with every port the chart puts within 600 px; the correction most of them agree on to 20 px
  wins (`_reanchor`). On the recorded frames it lands within 6 px from 430 px out.
* **A drag begins where nothing is drawn** (`_quiet_start`). The planner takes a touch on a
  castle as a tap: a drag begun by Lima added Lima and moved nothing, and the drags after it took
  hold of that stop and pulled it along the coast. OmniParser misses most of the marks; white
  drawn sharply against dark finds them all and none of the cloud. A stop a drag puts in anyway is
  seen in the count and undone.
* **Save is pressed once.** After the card's OK the planner lingers a moment with Save still
  gold; a second press landed on the route list's **Go to City** and put the fleet to sea.
* **Undo is judged by the count**, never by the last good stop's disc, which the drags may have
  taken out of view: reading its absence as a failed Undo pressed Undo twice more and took back
  two good stops.
* **The days chip is white ink only**: the green ship after it read `9d` as `9dl`, and `11d`
  comes back `lld`. A leg is red by crimson with more blue than green; a low port's red number
  beside a stop is not.

## The chart, corrected (`brain/sea_distance.py`)

* **Cape Horn is open**: rows of sea are added under the picture, which ended at Ushuaia with
  Tierra del Fuego on its bottom edge (Ushuaia → Lima was 63 days; the game made it 8).
* **Closed waters** (`memory/knowledge/world_map/closed_waters.json`), each with what the game showed:
  the Northwest Passage (every leg through it red) and Tacoma (red from Ohlone, Acapulco and
  Unalaska; needs higher Ice Breaking). Better ships or parts may open them.

## The canals (2026-12-26)

Suez and Port Said are joined, and Panama and Portobelo. A canal is used from the **Immigration
Office**, which only those four ports have. The game's own sailing never takes one, so the chart keeps
them closed and a crossing is a stop of its own: sail to one end, cross, sail on from the other.

**What the game does.** The office has one page: from and to, `Remaining Usage Count (n/10)` (it
counts the uses MADE today, for both ends together), the `Add Trade Goods` tick, and `Use Canal`. That
asks `Use the canal?` with a bar for each fee. After OK there are two loading screens, **the first
naming the port being left**, then the far port, in about half a minute, with no sea in between.

**What it costs.** The first use of a day is free. The second asked one canal ticket and one trade
goods ticket; with no goods aboard, one canal ticket alone (the bot's own crossing to Suez, 20:25,
two minutes from button to port). Ducats, or blue then red gems, are asked only once the tickets are
gone (user): **RED GEMS, which the bot never pays**.

| Part | What it does |
|---|---|
| `brain/canals.py` | `crossing(a, b)`: the canal that saves at least 4 days, or None. `voyage_days`: the days that way |
| `brain/route_runner.py` | through a canal first where there is one, then straight or by a route from the far end |
| `brain/canal_runner.py` | sail to the near end, `UseCanal`, then read the port's name to know the fleet is through |
| `brain/activities/immigration.py` | the office, one action a step; refuses any fee it does not recognise |
| `vision/region_detectors/canal_office.py` | reads the page, and each fee by the colour of its picture |

* **Missions** plan their source ports by `voyage_days`, and give a leg a canal shortens to the route
  runner. On the chart, at most: Malaga to Kochi 30 days by sea, 16 by Suez; San Juan to Lima 30 and 7.
* **Refused, the rest goes by sea** from the near end, which can be long.
* **The tick stays on**: without it the cargo is left behind. With no goods aboard the box cannot be
  ticked and looks the same as unticked, so the bot works the cargo out: the load less the four supplies.
* **Nobody else presses OK**: `game_rules` answers that card Cancel, and the popup consult is kept off it.
* **Not seen yet**: a fee in ducats or gems (told by the same icons in the top bar), and Panama's office.
* **The investment run** does not use canals.

## Running it

```bash
python run_route.py Ohlone --plan-only     # plan and save, do not sail
python run_route.py Ohlone                 # plan, then sail it: Go to City, the harbour, the sea
python run_route.py Ohlone --leg-days 20
```

`brain/route_runner.py` (passive): where is the fleet → `PlanRoute` → `SailRunner(route, kind="route")`
(or the port itself when one leg will do) → ashore at `to`.

## Putting in for supplies, off a route (`brain/resupply.py`)

The rule (user): **not** on a route planned in the game, **under 5 days** of supply, **more than 5
days** still to sail -> put in at the nearest port, along the way where one is. On the way to a
**village**, which has no harbour, **more than 1 day** is enough (2026-12-31).

* `SeaActivity` reports what the HUD shows: supply, ETA, and now the fleet's **latitude and
  longitude** (under the mini-map). It decides nothing, as before.
* `SailRunner` weighs the rule on every report from the sea, because only it knows whether the leg
  is a planned route (`kind="route"`) and where the leg ends. Every voyage goes through it, so
  investment, barter, trade and routes all get it.
* **Where the fleet is**: `sea_distance.from_latlon`, east linear in the longitude and south
  linear in the Mercator latitude, fitted to thirteen ports from Bergen to Ushuaia and Ohlone to
  Nagasaki, all within 36 units. The older straight-line fit, made round the Mediterranean, put
  the fleet 275 units off at Ohlone.
* **Which port** (user, 2026-12-31): the game's own list at sea has the nearest on top, villages
  among them, which are skipped. The first port is tried and its days looked at. The list measures in
  a straight line, so days above twice what the distance takes (30 km a day for each point of speed,
  off 26 December frames) mean land in between, and the next is tried; three at most, then the
  shortest of them. Built 2026-12-31, not met live yet.
* **The list cannot be read** -> the chart: among the ports the supplies reach (chart days x 0.99, the
  least generous ratio seen), the one that adds the least to the voyage. None in reach -> the
  nearest. The destination and closed ports are never offered. The chart cannot place a fleet up a
  river (Hutu, 2026-12-31), which is why it no longer comes first.
* **The detour**: a course for that port, set from sea; ashore there is not arrival. The leg then
  sets its course for the destination and leaves **through the harbour**, where supplies load,
  even on a leg that first left straight off the map.

Not done here: ports that refuse our nation (Groningen, Amsterdam, London) can still be offered.

## A saved route is checked before it is sailed (2026-12-29)

`Sailing Route 4` was kept for Hangzhou → Qashqai Village, then changed in the game to end at Ohlone,
and the fleet crossed the Pacific on it. The panel of a chosen route names its end (`route_end`), so
that is compared with where the leg goes before "Go to City" is tapped. When it differs the route is
forgotten, so it is neither sailed nor deleted, and the way is planned again.

## A route ends at a village too (2026-12-25)

User: *"The route view has both ports and villages"*; the planner says so itself: "Sailing Routes can
be drawn using the Seas, Cities, and Villages". A village too far for one load of supplies is now the
route's last stop, where the bot used to plan to its nearest port and set a second course from there.

* **On the map** it is a house with no number, its name over it one level in. Found and checked like
  a port; the badge must cover a house (13-17% white) and not water (0%).
* **The last leg** is kept shorter by the days from the village back to the nearest port, because a
  village cannot resupply.
* **Arrival** is being on the village's screen, which reports no name.
* **Not on the map** (a game bug hides villages at times): the route ends a leg short and the village
  is found by the typed search.

Tested on recorded frames and a pretend planner; **not run live yet**. The way back still starts at
the village's port, where the fleet supplies.

## A long leg with room in the hold is sailed direct (2026-12-30)

User: *"if there is a long leg, the bot can switch to trade or adventure configuration, so the fleet
can sail direct ... Only after leaving the village and get to the nearest port, planning a route is
needed, because the ship is loaded with goods now"*. Harbor → Supply has four saved ratios, and every
departure loads what the picked one says:

| Tab | Water / food (hold 5,401) | Days, hold empty |
|---|---|---|
| Custom | 433 / 432 | 13 |
| Trade | 811 / 810 | 25 |
| Adventure | 3,834 / 1,566 | 48 |

* **Before a gather or village leg** beyond the mission's days, `LoadSupplies(days)`
  (`brain/activities/harbor.py`) stays on the tab already picked when that covers it with the goods
  aboard, and otherwise picks the least tab that does; a village
  leg adds the days back to a harbour. When none does, the leg is a planned route, or the village's port
  is called at first. The way home from the village's port asks it too, and a canal's longer side counts
  as the leg. "The mission's days" are what is aboard, unless the command names them
  (`docs/profit_per_hour.md`).
* **At the first port after the village, and before buying what would not fit** beside the supplies
  the picked tab loads, `LoadSupplies()` puts Custom back and presses `Sell Overload`. The whole hold
  counts and not the tab's share of it, because goods are bought with Apply Load Ratio off (a box left
  ticked is unticked first; only a boom ticks it). The overload is judged by the picked tab, so
  Custom comes first. The market's Purchase page has the same button; the harbour's is used because
  the tab is there. The bot goes by the tab it last picked (`supply_ratio` in the
  observed facts), so one picked by hand is not noticed.
* **First mission: 2026-12-30**, Balas Ruby from London, 2 h 56 min. Trade for Las Palmas → Cape Town,
  Cape Town → Hangzhou and Hangzhou → Qashqai, each without a stop. The chart said 24 days to Hangzhou
  and the game 16 at full speed. It went back to Custom at every port to buy, which the 840 goods did
  not need; the rule above is the user's answer.
* **Second: 2026-12-30**, Holiday Cookie from Edinburgh. Bought on Trade at every port, no trip back to
  Custom. But the fleet came to Svear with Trade's 1,621 aboard and 307 cookies found no room, so
  **a village is now left for with room for what it gives** (the plan's output and a fifth more, for
  negotiated rounds): Custom and `Sell Overload` at the last harbour when it would not fit. Not when the
  leg itself needs the bigger tab. Not sailed yet.

**Days of supply cannot grow at sea**, except on a route. "5 Days of Sailing Left" was read as 45 on
2026-12-22, the ship before it taken for a 4, and a 45 hides that the fleet should put in. `SailRunner`
takes a leap up as that digit and drops it, or believes nothing.

## Not done

* Planning from **sea** or a village: the origin must be a port (My Location anchors on its number).
* **A runner started at sea on its own route asks for the course again**: SailRunner has no reading
  of the HUD's destination ("Sailing Route 1 ETA 59d"), so it cannot see the course is set.
* The bot's own departure on a route it planned has not run live: on 2026-12-17 the fleet left by
  the stray Save above, before the fix. `SailRunner(kind="route")` sailed a saved route before.
* A stop picked by the chart that the game draws on another port's castle is undone, not
  re-identified as that port.
