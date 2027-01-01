# How to run the bot — usage guide

One page per thing the bot can do: what it does, where the fleet must be when you start it, the
command, its options, and what can stop it. Design notes are linked at the end of each section; you
do not need them to run anything.

Current as of 2026-12-17 (branch `smart_sailing`).

| I want to… | Command |
|---|---|
| Build a barter mission and save it | `python run_barter.py --save=<name> "barter <good> at <village>, and sail to <port>"` |
| Run a saved barter mission | `python run_barter.py --task=<name>` |
| Invest at every low port nearby | `python run_investment.py` |
| Invest at the port I am in | `python run_invest.py` |
| Sail a long voyage with resupply stops | `python run_route.py <port> --leg-days 7` |
| Sell cargo into a trade-event bazaar | `python run_event_sell.py` |
| Look for a boom (looks only, never trades) | `python run_boom.py` (`--list` for what was seen) |
| Say whether a boom is worth sailing for (trades nothing) | `python run_boom.py --plan` |
| Catch a boom if it is worth it (buys, sails and sells) | `python run_boom.py --catch` |
| Explore a coast or river by hugging the shore | `python -m tools.run_ai_nav_live --tactical loop --side port --max-ticks 800` |
| Record myself playing a use case | `python run_learn.py <usecase>` |
| Look at what a run did | `python -m tools.trace_viewer data/sessions/trace_<name>_<ts>/` |

---

## Before any run

- The phone is connected (`adb devices` lists it) and the game is open. scrcpy is only for you to
  watch; the bot does not need it.
- **One bot at a time.** Two scripts tapping at once confuse each other, and a test run also
  reaches the phone. `run_barter.py` refuses to start while another bot or `pytest` is running;
  the others do not check, so stop the old one first (`pkill -f run_` / `pkill -f pytest`).
- **To stop a run**, press Ctrl-C in its terminal. The game is left wherever it was.
- **Money rules hold in every run.** Red gems (real money) are never spent. Blue gems are spent
  only on a market refresh for a material that is genuinely sold out. Investment runs pay ducats;
  see their section.
- **Every run writes a trace** to `data/sessions/trace_<name>_<ts>/` (frames and every action).
  See *After a run* at the end.

---

## 1. Barter — build a mission, then run it

A barter mission is one sentence. The bot checks the village from the port (which materials,
how many, how many rounds are left today), plans how many rounds the hold can carry, buys the
materials at the ports that sell them, sails to the village, barters, and then sells or sails on.

### Build (save) a mission

```bash
python run_barter.py --save=svear_birch "barter Birch Tree at Svear Village, and sail to Lisboa"
```

This only writes the sentence to `tasks/barter/svear_birch.txt`; nothing runs. The sentence is

    barter <good> at <village>[, and sail to <port> | , then take the route <route name>]

- `and sail to <port>` — after bartering, sail to that port and sell there.
- `then take the route <name>` — after bartering, sail a route **already saved in the game's
  Route tab** under that name (e.g. `Sans to London`) and sell at its end.
- Neither — the mission ends at the village.
- `... and sail to <port> and sell at the bazaar` — wait in the port (3 hours at most) for the bazaar
  of the goods' category, and sell only at bazaar prices. With no bazaar to use, the goods stay
  aboard and the run says why (`docs/trade_system.md`)
- `barter <good> at <village> over two days, ...` — play today's rounds, wait in the village for the
  daily reset (Korean midnight, 09:00 US Central in winter), enter it again and play the new day's.
  Start it so that the fleet arrives 20 minutes to 3 hours before the reset: earlier than that it stops
  and says when to start, later it does an ordinary run. With `sell at the bazaar` it leaves in time
  for it. Details: `docs/barter_command_flow.md`. Not run live yet
- **A good made from other barter goods** (Pipe) needs nothing extra in the sentence: the bot plans the
  earlier barters itself, at the villages that make the materials, and prints every stop with `--dry-run`.
  It stops before buying anything when a good is locked for a reason it does not know, the route home has a red leg, or the fleet would
  miss the reset or the bazaar. End the sentence with `without selling` for a voyage that is only timed: it
  waits for nothing and keeps the goods aboard. Details: `docs/multi_stage_barter.md`. Not run live yet
- `, spending up to <N> blue gems on gifts` (at the very end, optional, only for a good made from other
  barter goods): Pipe and Guinea Pig are locked until the village's amity is Friendly and Trusting, and the
  bot raises it with gifts. It pays with Friendship Tokens. Blue gems are spent only with this clause, up to
  N for the whole mission, and red gems never. Without tokens and without the clause the mission stops at
  the first such village, with the materials aboard
- `, carrying <N> days of supply` (after the rest, optional): fixes the days of water and food the fleet
  carries, never under 5. Leave it out and they are calculated for each voyage
  (`docs/profit_per_hour.md`), which is the usual case. 64 units of the hold go for each day.
  **What the game loads is its own setting** (Harbor → Supply: Custom holds 13 days, Trade 25, Adventure
  48 with an empty hold, on 2026-12-30). The bot picks the tab and never changes its percentages; what
  Custom loads beyond the days kept is discarded at the village when the goods need the room. A leg
  beyond the days aboard is sailed direct when a configuration covers it, on the way home too
  (`docs/smart_sailing.md`), and otherwise by a route in the game's route planner, which resupplies at
  every stop. The first run plans each such route and keeps it, under the name the game gave it, for that
  leg; later runs sail it again if the supplies last for its longest leg. A village cannot resupply, so
  the fleet supplies at the village's nearest port first when the way to the village and on to that port
  is beyond what any configuration loads. Routes use
  the Route tab's slots (see section 3): the bot deletes only routes it saved or that you listed in
  `memory/knowledge/world_map/bot_routes.json`.

Saved missions: `python run_barter.py --list`. Today: `berber_argan`, `hutu_groundnut`,
`qashqai_balas_ruby`, `san_groundnut`, `svear_birch`, `svear_holiday_cookie`, `svear_cookie_kokkola`, `svear_cookie_bergen`,
`qashqai_ruby_edinburgh_bazaar`, `qashqai_ruby_two_days`, `dene_pipe_bazaar`, `dene_pipe_test`.

### Run it

```bash
python run_barter.py --task=svear_birch
```

or type the sentence directly instead of `--task`:

```bash
python run_barter.py "barter Birch Tree at Svear Village, and sail to Lisboa"
```

**Start in a port.** The village check is read from the world map, and the gather legs start from
where the fleet is.

| Option | What it does |
|---|---|
| `--dry-run` | Plans and prints the plan, then stops. It still opens the world map to check the village, but buys, sails and barters nothing. **Use this first for a new mission.** |
| `--clear-surplus` | Before planning, sells every good in the hold that is not a material or supply, at the current port, to make room. It ignores profit. |
| `--ignore-low-stock` | Sails even when every known source of a material is marked scarce this season (by default it refuses). |
| `--from=<port>` | Tells the planner where the fleet is, when the port name cannot be read. Only the order of the gather legs depends on it. |
| `--capacity=N --cargo=N` | Hold size and what is in it, when the fleet panel cannot be read. |
| `--cushion=0.15` | Extra margin for the village quantities changing during the mission (default 0.15; 0 at Friendly amity). |
| `--no-trace` | Do not record frames. |

**What can stop it:** a village with no rounds left today, materials not on sale this season, a
hold too full to carry a round, a port that refuses our nation. A mission ends successfully in two
ways: the materials run out, or the village's rounds for the day run out.

Design: [barter_command_flow.md](barter_command_flow.md).

---

**Finding a place on the world map.** Every command that sails swipes and zooms the map to the port
or village and taps its name. If that fails from My Location too, it types the name into the list.
See [map_steering.md](map_steering.md).

---

## 2. Investment

### Every low port in sight — `run_investment.py`

Opens the world map, sails to the nearest port (by sea) below 1,000 investment points, invests
until it holds 2,000, then looks again. With no low port in view it searches from five points round
the fleet, zoomed out one step.

```bash
python run_investment.py --dry-run        # where it would go; no sailing, no paying
python run_investment.py                  # sails and PAYS, at up to 5 ports
```

**Start anywhere** — a port, a building or at sea.

| Option | What it does |
|---|---|
| `--dry-run` | Says which ports it would go to. Pays nothing, sails nowhere. |
| `--max-ports N` | Stop after paying at N ports (default 5; `0` means no limit). |
| `--below 2000` | Top up every port under 2,000, not only those under 1,000 (only 1000 or 2000). |
| `--target N` | Points to invest a port up to (default 2,000). |
| `--start <port>` | Sail to that port first (paying nothing there) and search from it. |

**Starting a run approves paying at every port it visits, up to `--max-ports`.** It pays with
deeds first (never gold ones), ducats only for what deeds cannot cover and never below 10
billion, and only when the dialog's total equals the holding plus the plan.

**When it ends:** no low port is in sight, the port limit is reached, or deeds and ducats run out;
it fails after two ports in a row it could not reach or invest in. It ends with one line per port.
**Investing is closed from 23:30 Sunday, Korean time**, for the weekly calculation. Ports that
refuse our nation (Groningen, Amsterdam, London) may still be chosen.

### Only the port I am in — `run_invest.py`

```bash
python run_invest.py --dry-run     # everything except the payment
python run_invest.py               # pays
```

Start anywhere **in that port**, any building included. `--target N` as above.

Design: [investment_run.md](investment_run.md), [goals_and_where_they_are_achieved.md](goals_and_where_they_are_achieved.md).

---

## 3. Long voyages — plan a route in the game and sail it

`run_route.py` uses the game's own route planner (World Map → Route), so the game resupplies the
fleet **at sea** as it passes each stop. Each stop uses one of the game's 20 automatic resupplies a
day, so the bot plans the **fewest stops** whose legs are each no longer than `--leg-days`.

```bash
python run_route.py Nagasaki --leg-days 7              # plan, save and sail
python run_route.py Nagasaki --leg-days 7 --plan-only  # plan and save, do not sail
python run_route.py Kochi --no-canal                   # by sea all the way
```

**It goes through a canal where one saves days** (Suez to Port Said, Panama to Portobelo), and so
does a barter mission. It pays the fee in tickets, ducats or a blue gem and **never in red gems**:
then it cancels and sails round. `--plan-only` plans by sea.

**Start in a port.** Planning from sea is not built; started at sea, it waits to come ashore first.

How it plans, one step at a time:

1. Takes the Route tab's **Empty Slot**. If there is none, it deletes a route **the bot saved**
   (listed in `memory/knowledge/world_map/bot_routes.json`). Your own routes are never deleted, and
   the **"+" rows are never tapped — they buy a slot for 1,400 red gems.** If every slot holds one
   of your routes, it stops and says so: delete one yourself.
2. Zooms out one level and taps My Location.
3. For each stop, the chart offers ports within the leg limit that bring the destination nearer,
   the destination itself first. The bot taps the port and reads the game's days for that leg. A
   leg drawn **red** (ice or seaworthiness the fleet lacks) or longer than the limit is undone and
   the next port is tried.
   For a leg planned before, the stops of its last route are placed first, with no search
   (`stops` in `bot_routes.json`; they are kept when the route itself is deleted).
4. At the destination: Save. Then Go to City → Harbor → depart, and the game sails it.

| Option | What it does |
|---|---|
| `--leg-days N` | Longest leg in game days (default 12). Smaller means more stops; too small and no port may be in reach across an ocean, and it stops saying so. |
| `--plan-only` | Saves the route and stops in the route list. |

Planning takes about 1–2 minutes a stop.

### Supply on ordinary voyages (automatic)

Any voyage the bot sails **not** on a planned route — a barter leg, an investment hop — watches the
supply: below 5 days of supply with more than 5 days still to sail, it puts in at the port along
the way that adds the least, resupplies, and carries on. Nothing to switch on.

**Not done yet:** the bot's own departure on a route it planned has not run live (the first fleet
left by another path); ports that refuse our nation can be chosen as stops; a run started at sea on
a route asks for the course again.

Design: [smart_sailing.md](smart_sailing.md).

---

## 4. Selling into a trade-event bazaar — `run_event_sell.py`

Reads the Trade Event Schedule; if a Bazaar for a category the fleet is carrying opens within 12
hours, it waits, sails there with the event's location pin, checks the market really is at bazaar
prices (150%+), and sells.

```bash
python run_event_sell.py            # the category comes from what the hold carries
python run_event_sell.py Spices     # name the category yourself
```

**Start at London**, the hub it was built around; every bazaar city is about two days from there.
Event times are Korean time (UTC+9). An older script, written before the dispatcher; it was run
live once (Bremen, 2026-08-24).

Design: "Selling into a Bazaar" in [trade_system.md](trade_system.md).

---

## 5. Shoreline and river exploration — `tools/run_ai_nav_live.py`

Sails with no destination port: it reads the mini-map each tick, estimates the ship's heading,
traces the bank on the side you choose, and steers along it — up a river, round a coastline, into a
dead end and back out. This is how the bot went down the Nile from Cairo to Lake Victoria and back.

```bash
python -m tools.run_ai_nav_live --tactical loop --side port --max-ticks 800 \
    --start-lat 30.17 --start-lon 30.54
```

**Start at sea, in manual sailing, with the shore you want to follow in sight.** At startup it
calibrates the mini-map and speed gauge, then taps the rudder toggle to get under way; when it ends
it stops the ship. **It watches nothing but the steering, the speed and the mini-map** — no popups,
no ports, no supply — so a notice, a port arrival or a storm is not handled. Stay with it, and keep
enough supply aboard for the voyage.

| Option | What it does |
|---|---|
| `--tactical loop` | The current steering substrate (one traced bank). **Always pass it** — without it (default `noop`) only the older hug-path planner steers. `loop_starboard` is the same hugging the starboard bank. |
| `--side port\|starboard` | The planner's side (default port, the left bank going forward). The bank the loop traces is set by `loop` / `loop_starboard`, so to hug the starboard bank pass both: `--tactical loop_starboard --side starboard`. |
| `--max-ticks N` | How long to run; a tick is under 3 seconds (default 500). The voyage ends here. |
| `--start-lat / --start-lon` | Where the ship is now, from the sea HUD. Position after that is dead-reckoned; without it `--mission go` and loop closure cannot work. |
| `--mission go --dest-lat --dest-lon` | Head for a point instead of only following the bank; `--return-to-lat/--return-to-lon` turns round on arrival and comes back. |
| `--exit-on-loop` | Stop once the track closes a loop (e.g. round an island). |
| `--no-pid` | Turn off closed-loop rudder control (on by default). |
| `--action noop` | Log the steering without tapping — a dry run. |
| `--source file:<session>` | Replay a recorded session instead of the phone (with `--action noop --no-sail-start`). |

Each voyage writes `data/sessions/ai_nav_<ts>/` (mini-map frames and `trace.jsonl`). To review it:

```bash
python -m tools.tick_viewer data/sessions/ai_nav_<ts>/
```

Step through ticks; press `g` and a tick number to jump. For the Cairo → Nile reference voyage only,
`python -m tools.evaluate_voyage <session>/` gives PASS / WARN / FAIL against the standard path.

Design: [loop_navigation_design.md](loop_navigation_design.md),
[navigation_is_not_a_business_run.md](navigation_is_not_a_business_run.md),
[navigation_models_status.md](navigation_models_status.md).

---

## 6. Learn mode — record yourself playing — `run_learn.py`

Watches only; it never taps. Every touch you make is saved with the frame before and after it.

```bash
python run_learn.py investment
python run_learn.py investment --branch payment=ducats
```

While it records: `b` marks a choice the bot will have to make, `n` adds a note, `x` marks the last
touch as a mistake, `q` ends. Options: `--session`, `--goal`, `--branch POINT=OPTION`.
Captures go to `data/learn/<usecase>/`. Design: [learn_mode.md](learn_mode.md).

---

## After a run

```bash
python -m tools.trace_viewer data/sessions/trace_<name>_<ts>/
open -a Safari "file://$PWD/data/sessions/trace_<name>_<ts>/viewer.html"
```

The report shows every step: the frame, what the bot saw, what it did. Add `--qwen` for a model's
reading of each frame (slow).

```bash
python -m tools.analyze_run                 # today's log
python -m tools.analyze_run --since 10:30   # one run
grep '\[strategy\]' data/sessions/trace_<name>_<ts>/run.log   # where Claude would have chosen otherwise
```

Counts what failed and how often; read the SUSPECT lines first.

---

## Older entry points

Still in the tree, but from before the dispatcher; prefer the commands above.

- `python run.py` — interactive commands (`go to <building>`, `exit`, `routine <name>`).
- `python run_task.py tasks/<file>.yaml [--dry-run]` — YAML trade/explore tasks in `tasks/`.
- `python run_step.py sell|buy|sail <port>` — one step at the current port.

Simulation, training and calibration tools for navigation: see *Running it* in the
[README](../README.md); and [tools_and_bot_guide.md](tools_and_bot_guide.md) for capture and
labelling.
