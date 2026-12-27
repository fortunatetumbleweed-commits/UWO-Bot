# The investment run: bring every low port in sight up to target

**Status:** BUILT, 2026-12-12, and run live that night. One port, then a full run that ended
by itself: Lopburi 5 -> 2,005, Pegu 5 -> 2,005, Kochi 669 -> 2,009, Ceylon 669 -> 2,009, all with
deeds and no ducats. With the wider look (2026-12-13): Diu 288 -> 2,008, Dhofar and Socotra
539 -> 2,019, Aden 5 -> 2,005, Massawa 537 -> 3,537, again without ducats.

On the afternoon of 2026-12-13, past the weekly drop: Natal 4 -> 2,004 and Quelimane 4 -> 2,004 on
the last silver deeds, then in ducats Mozambique, Kilwa, Zanzibar, Mombasa, Mogadishu, Malindi and
Toamasina, each to exactly 2,000. Sofala went to 4,000 by mistake (*Money*). The search then found
nothing low in sight, and the recorded maps agree.

The request (user): *open the world map, look for the nearest port below 1,000, sail to it and
invest, and repeat until no port in sight is below 1,000.*

    python run_investment.py --dry-run       # says where it would go; no sailing, no paying
    python run_investment.py                 # sails and PAYS, at up to 5 ports
    python run_investment.py --max-ports 1   # 0 is no limit
    python run_investment.py --below 2000    # every port under 2,000, not only under 1,000
    python run_investment.py --start Karibib # sail there first, pay nothing for it, look round there

`run_invest.py` is the other command: it invests where the fleet is standing and goes nowhere.

## Decided (user, 2026-12-12)

- A port **below 1,000** is picked, and brought **up to 2,000**.
- "In sight" is the map as it opens, centred on the fleet. **With nothing low there, the map is
  dragged to show one inch more on each side**, and a low port found that way is sailed to like any
  other (2026-12-13).
- **A low port that drops out of view is gone back for** (2026-12-13).
- **Starting a run approves paying at every port it visits, up to 5 ports.** `--max-ports` changes
  the limit.
- **For West Africa: every port below 2,000, and no limit on how many** (2026-12-13): *"keep invest
  until all the ports in sight is above 2000, and do not limit to 5"*. Asked for with `--below 2000
  --max-ports 0`; the defaults stay as they were.
- By default, a port at 1,000 or more is left alone, even if it falls by more than 5% a week. The map does not
  show the drop.

## The run, as goals

Principle #10: each part is a goal with a place.

| Goal | Achieved on | Served by |
|---|---|---|
| `FindLowPort`: the nearest low port is known | the world map | `WorldMapActivity` |
| Be at that port | map, harbour, sea | `SailRunner(port)` |
| `Invest(2000, port=…)` | the Bureau | `BureauActivity` |

`brain/investment_runner.py` is the task. It is passive (#7): asked what comes next, it answers
with a goal. **The list of low ports is never kept** (#2): the map is read again after every port.
What it keeps is which ports this run has dealt with, so one it could not fix is passed over.

## Finding the port

One action per step, and any of them can be interrupted:

1. The map is in `Invest` mode, or is put in it.
2. `My Location` is tapped, so the middle of the screen is the fleet. Opening a port's City Info
   moves the map to that port, so this is done again after each one.
3. The plates are read (below), and the nearest low one is tapped.
4. City Info's `Invest` tab names the port and shows our own row. Below 1,000: that is the port.
   Otherwise the panel is closed and the next plate is tried.

**The plate is read, not the number** (`vision/region_detectors/investment_plates.py`). The parser
returns nothing for a lone red `5`, which is exactly the port that needs investing.

| Plate | Meaning |
|---|---|
| red digits | below 500 |
| dark, 77 px wide | 500-999 |
| 105 px or wider | 1,000 or more: room for the comma |

**Below 2,000 the width cannot say**, since `1,904` is as wide as `2,000`. There the first digit
decides: a `1` is 13 or 14 px wide with an unbroken upright, any other digit 15 to 18. Over 400
recorded plates none was judged wrong; what is partly covered is unsure, and City Info decides.

Over 1,007 numbers in 350 recorded maps the width separated three digits from four without an error.
City Info's row is judged the same way, by counting digits and looking for a comma
(`vision/region_detectors/city_info.py`).

## Ports that overlap (2026-12-17)

At the normal size Seville's name, number and icon lie under Ceuta's. What shows of its `102,902` is
66 px wide and reads as three digits, so a port that is fine looked low, and a tap there opens
whatever lies on top. One step closer everything stands clear.

**The sign is the number's own plate:** is its colour unbroken just inside all four sides? If not,
something lies over it (`Plate.whole`). Checked against 128 recorded taps whose City Info told the
truth, leaving out the port the fleet was in and 4 that read as no plate any more:

| The plate | read low, and was | read low, and was not | unsure, and was not low |
|---|---|---|---|
| whole | 87 | 4: three taps that opened nothing, and Jeddah, whose City Info said 1,000 | 2 |
| covered | 7 | 12 | 12 |

A cut plate can have clean sides as well: Marseille's `2,801` behind a map button read as `801`. So
its number has to stand in the middle too (`_is_centred`).

**When a covered number is nearer by sea than the port about to be opened** (Hamburg's `930` under
Bremen's, with Lübeck's `800` in full view further on), **or when every stop is done and nothing was
low**, the search takes the number that no stop has shown whole and

1. drags it towards the middle, unless it is near enough already;
2. zooms in one step (3.07 times; the numbers stand 29 px lower there, under a castle);
3. reads again only what is within overlapping distance of it, and opens a low one from there;
4. finding none, zooms back and goes on from there.

It costs about as much as one wrong tap (a minute), so a number in full view never gets one. A place
is looked at once per search. **Every zoom has to show that it changed the map**: nothing on the
screen names the level, and one swallowed zoom would have every distance read 3 times too long.

Two other signs were tried and dropped. Where the port chart puts each name is off by 30 px or more,
too coarse for this. A green icon with no number over it is not a hidden number: all 19 found in 25
maps were ports that take no investment from us (Lisboa, Athens, Amsterdam).

**Not covered:** a port whose number AND icon are both hidden completely. None was seen.

## Looking further

The search looks from where the fleet is, and from five stops round it (user, 2026-12-17): **north,
then east or west as it falls out, and on round a rectangle in that direction**, so for example
north 1, east 1, south 2, west 2, north 2. Every stop is off by up to 10%, so no two rectangles
agree. **It never goes back to a stop**, and where a swipe ends is the stop. At each one it

1. reads the numbers at the normal size, and opens the nearest low one if there is one;
2. **zooms out one step**, reads the whole region, and taps the nearest low one right there;
3. finding none, zooms back in and swipes on.

The first low port ends the search. So does the last stop, after a closer look at numbers no stop
showed whole: no port found, no more looking.

**One step out** every port is a castle with its number under it and no name, 2.84 times smaller: one
look from the middle of the Mediterranean shows Ireland, St Petersburg, the Red Sea and the Gulf. A
tap on the number opens that port's City Info as usual. The plates are 30 px high instead of 43, so
the picture is enlarged before it is read (`read_plates_from_afar`), and only a whole, low number
counts: clouds and coasts make plates of their own there.

- **The swipes** move the map 700 px across and 300 px up for "1", twice that for "2". An inch of
  finger north leaves no room on the screen for two inches south.
- **The finger's line is bent**, unsteady and slow at both ends (`adb_actions.swipe_like_a_finger`).
  It moves the map as far as a straight one did, and the map does not slide on after it.
- **A covered number found fine close up is remembered for the run**, by its place on the port chart,
  and not zoomed in on again. A whole number that reads low is opened all the same.

**A drag is measured where it can be** (`vision/region_detectors/map_shift.py`). The map moves about
2.1 px for each px of finger, and a drag can be dropped or stop at the edge of the world. Patches of
the old picture are looked for in the new one. When they cannot be matched, over the open sea, the
drag is taken to have done what it was asked to.

**A port nobody could judge is reported, never called fine.** The run's last line says how many.

**The port under the ship is always checked.** The icon hides a one-digit plate completely, but
the plate's edges show around it: 384 or more plate pixels on a port, 20 or fewer at sea.

## How far is it, by sea

The nearest port on the screen can be a continent away by water, so ports are ranked by **days of
sailing**, and one further than the supplies last is not offered (`brain/sea_distance.py`).

- `memory/knowledge/world_map/sea.png` is the chart: white is water. It was made from the game's own
  map, zoomed out one step, and joins up east to west. The narrow straits were opened by hand.
- A distance is the shortest way over the white cells. Against the game: Baghdad to Beirut 41.9 days
  (the game said 42), Basrah to Baghdad 1.2 (1), Massawa to Doha 6.9 (4). It errs on the long side.
- **The canals are closed on it on purpose.** The game has them, Suez to Port Said and Panama to
  Portobelo (user, 2026-12-13), but auto-sail goes round. Missions and `run_route.py` go through
  them (`docs/smart_sailing.md`); this run does not yet.
- **The reach is 37 days:** 39 of supplies, less 2 to spare, until the run has read its own figure
  at sea. It was 13 until the fleet changed (2026-12-16). At sea the game's own ETA is checked
  against the supplies left, and when it is longer on two looks running the fleet goes back to the
  port it left.
- A port that is too far is counted in the last line, so "nothing low" is never said of one.

**The zoom decides the scale, so it is set at the start of every run.** The map keeps its last zoom
through closing and sailing. The mouse wheel works where a pinch is refused
(`adb shell input mouse scroll X Y --axis VSCROLL,-1` is one step out, whatever the number). There
are four steps; three in and one out gives the one the plates are read at.

## Money

Enforced in `brain/investment.py`, as for a single port: deeds first, never gold; ducats only for
what deeds cannot cover, and never below 10 billion; never red gems. Each payment is judged from
the Bureau's own numbers before and after. If money went out against the rules, the run ends there.

**The dialog opens with 50,000 ducats filled in, and they stay** (user, 2026-12-17): one point, and
taking them out cost a step of about 22 seconds at every port. That holds at any balance as long as
deeds pay. Below 10 billion the bot never invests with ducats alone.

**Once the bronze deeds are gone, a port costs a silver one** (2,000 points), and once those are
gone, ducats down to the floor. At Massawa the last 50 bronze were paid alongside a silver that
would have done the whole job; a deed the bigger one makes needless is now kept.

**One port was paid for twice** (Sofala, 2026-12-13): 4 -> 4,000 points, a silver deed and 99.8M
ducats where the deed alone was enough. Once staged, the silver row turns green, and the parse gave
back its field as a box with no text. Not read was taken for none left. Now the field is read from
an enlarged crop; ducats wait until the bronze and silver rows have both been read; and the dialog's
total must equal the holding plus the plan, or it is not paid. Each of the three stops it alone
(`tests/functional/test_a_port_is_not_paid_for_twice.py`).

## When it ends

- **Done:** no port in sight is below 1,000, the limit is reached, or deeds are gone and ducats are
  at the floor.
- **Failed:** two ports in a row could not be reached or invested in, or a rule was broken.

It always ends with one line per port. **Investing closes at 23:30 on Sunday, Korean time,** for the
weekly calculation; the Bureau shows the time left.

## What the first evening found

None of these was about investing. Each stopped a run, and each had been waiting in shared code.

| What stopped it | Cause | Fix |
|---|---|---|
| The map would not open from port | a remembered point, with the phone in its other landscape | the globe is found (`port_globe.py`) |
| An event window stayed over the sea | its X is white and sits in its tab bar; only a black disc lower down was looked for | found by its row and shape |
| A ship on course was "not moving" | `ETA 3 d` read as 23, the ship icon taken for a digit | the parse is used, as for supply |
| Beirut was chosen from Baghdad, 42 days away with 13 days of supplies | nearest was measured straight across the land | distance by sea, and a limit (below) |
| Distances came out 2.8 times too short | the map had been left zoomed out, and it stays that way | the run sets the zoom itself |
| The fleet left Karibib with no course | `Go to City` was dropped, and "no notice" passed for "nothing to confirm" | the button still being there means nothing was set |
| The map would not open at sea | a dropped tap, and at sea it was never repeated | repeated once, as in port |
| The open port list read as closed | its X is 118 px further right in the other landscape | the margin is measured from `My Location` |
| No way off the map | a port's plate behind Home spoiled the template | Home and `<` are also matched by white shape |
| City Info taken for the bare map | its title was read as `Info` | known by its layout |
| Doha was skipped, and Port Said opened in its place | the map label `Port Said` was taken for the `Port` tab | tabs share one row |
| Toamasina's `4` was in view and "nothing is low" was the answer | the place of `Go to City` was always ignored, and the bare map has no such button | ignored only when it is there |
| A refused tap was waited for | the dispatcher counted it as on its way | asked for again on the next look |

## West Africa and the Caribbean (2026-12-13)

31 ports brought to 2,000 for 2,219M ducats in under six hours, with `--below 2000 --max-ports 0`:
from Benguela up to Las Palmas and Cape Verde, across to Cayenne, and round the Caribbean. Each was
paid once. Four readings failed on the way, and none cost money:

| Where | What was misread | Now |
|---|---|---|
| Elmina | the ducats missing from the top bar, the blue gems taken for them | the first of four numbers, or the bar is read again |
| Sierra Leone | no box for silver's field, and no other field read yet to find it by | the close-up reads come first |
| Willemstad | the ducats field, unreadable at the one crop size tried | three sizes, and a figure cut short is refused |
| Cape Verde | its name, with an icon's box read as a word | boxes without text are left out |

It ended at Portobelo with Brazil still low and 9.8 days away, inside the reach: the search looks no
further than an inch past the screen. `--start` is the way on.

## Known limits

- The edge of a cloud can pass for a plate that could not be read. It costs a tap on open sea and a
  minute, and is reported as unread, never as fine.
- The run stops at the end of what it can see. Luanda (800) and Benguela (4) were low and 12 to 14
  days away: it does not sail to a port that needs nothing in order to get nearer to one that does.
  `--start` is how to tell it to.
- Arviat is under cloud on the chart, so it has no distance and is never chosen.
- One step further out the map shows every port in the world with its number. Reading that view
  would replace the looks around the edge; it is not built.
- A low port further out than an inch past the screen, and never seen on the way, is not found.

## Later: smart sailing

**A task of its own, set aside by the user on 2026-12-13.** The run always takes the nearest low
port, which is not the shortest way round them all. That day Timbuktu, up the river behind Benin,
was never the nearest, so it was left until Arguin: 9 days back down the coast and 9 out again.
User: *"Timbuktu is better to be the one right after Sao Tome, that is the shortest path"*.

By the chart, from São Tomé up the coast to Las Palmas (Cape Verde included):

| Timbuktu visited | Days of sailing |
|---|---|
| after Arguin, as it went | 29.7 |
| right after São Tomé | 18.2 |
| after Douala | 17.6 |

So the saving is in ordering the ports already seen, not in better distances. Two things it needs:
the low ports seen so far as a list to plan over (today only their places on the map are kept), and
a new plan after every port, since each map shows ports the last one did not.

### Waters the fleet is not fit for (user, 2026-12-14)

Some waters need the fleet to reach a figure for **Seaworthiness**, **Momentum** or **Ice
Breaking**. When it does not, choosing the port brings this card:

> Notice: There is an area that requires **80 or above Ice Breaking** within the Sailing Route.
> Proceed to move to location?   `Cancel` `OK`

**It means the fleet cannot sail there** without better ships or better parts, whatever its OK
says. Seen for Narvik, which needed Ice Breaking 80; the same fleet could go once the user had
changed its parts at Bergen. The card names the stat and the figure in red, so it is also how the
bot can learn what each route needs.

*Built:* the departure taps Cancel and the mission stops with the reason
(`actions.sail_actions.confirm_departure_notice`, `cannot_sail`).

*For smart sailing:*
1. Read the fleet's three figures from the ☰ panel and compare before choosing a port.
2. Remember, per port or sea, the stat and figure the card gave. The map's own filter
   (lower left: `Seaworthiness`, `Momentum`, `Ice Breaking`) shows these waters before any course
   is set; see "The world map has a FILTER" in `docs/architecture_DRAFT.md`.
3. When a source port is out of reach, gather from another one that sells the same material
   (Mutton: Antalya instead of Narvik), and say so.
4. Say which stat is short and by how much, so the user can refit.
