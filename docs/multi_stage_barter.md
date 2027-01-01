# Multi-stage barter — planning a chain (DESIGN 2026-09-10, BUILT 2026-12-31)

**Status: built for stages in different villages, tested offline only; nothing of it has run live.**
Section 0 is what exists. Two goods made at one village (Svear's Birch Tree and Näverslöjd) are refused,
and so is a chain whose recipe the KB does not have complete. The rest records the problem, what the KB can and cannot
answer today, and the shape of the planner. Measured against the live KB on 2026-09-10.

One command should run a whole chain — `barter Eagle Feather`, `barter Moccasin` — the way
`barter Bambara Groundnut at Hutu Village` runs a single stage today.

---


Since 2027-01-01 the early villages play more rounds than the last good takes, when selling the rest on the
way pays: [voyage_planner.md](voyage_planner.md).

## 0. The first chain: Pipe (planned with the user and built, 2026-12-31; first sold 2027-01-01)

**First run to the end, 2027-01-01**: plan 11:31, sold at Suez 15:18, with one restart at Jakarta (an arrival name misread,
fixed in `d7244e6`). One round at Bororó, one at Amis, seven at Dene: 2,730 Pipe at 406,122 (index 104%, no bazaar).
Everything sold in one sale for 1,144,594,837 ducats, 1,105,953,742 of it profit. Dene to ready to sell took 25.8 minutes:
23.8 on the route to Port Said, 2 through the canal (two tickets, the day's free crossing having been used). Not met yet:
gifts for amity, a bazaar at the end, a second day at Dene.

One voyage with the fullest load possible, both sides of the reset at Dene (user). Read from the game:

| a round of | gives | takes |
|---|---|---|
| Pipe, Dene | 339 | Ebony 52, Guinea Pig 42, Reeves's muntjac 42 |
| Guinea Pig, Bororó | 572 | Squash 63, Goat 126, Mate Tea 63 |
| Reeves's muntjac, Amis | 666 | Pig 73, Goose 146, Chicken 146 |

Den Helder (Goose) → Gijón (Pig) → Santa Island (Goat) → San Juan (Squash) → Porlamar (Mate Tea) →
Bororó → Jakarta (Ebony) → Banjarmasin (Chicken) → Amis → Dene → Suez. About 5 hours.

**Dene to Suez**: east through the Northwest Passage, planned with stops at Cambridge Bay, Nutak and
Lisboa, then the canal at Port Said: about 20 days, against 38 by the Pacific. The passage is closed to
the ordinary fleet (`closed_waters.json`), so the fleet is refitted first.

`sea_distance` says 35 for it, because it counts the map as flat and a Mercator map stretches the north:
Cambridge Bay to Nutak came out 12 days where the user sails it in under 5. Weighted by the latitude it
is 5. The chart also has no Hudson Bay.

**That route is planned and saved in London, before anything is bought** (user): a bazaar generally opens
at 9:00 Central, the reset, and lasts an hour, so there is no time to plan at Dene. It is kept as Dene's
route to Port Said (`reserve_route`). The planner is told the leg starts somewhere else, so it leaves the
first leg's length unjudged, since from London that one is long and from Dene short. A red leg shows then that the refit is not enough. The second day's rounds stop at a fixed time, whatever
is left, so that the sale starts before 10:00.

Dene had 5 rounds a day at Neutral; the rounds raise the amity, and a village at Friendly has 7. Materials for 14 rounds take
one round at Amis and two at Bororó. Not known: Pipe's price at Suez. The red locks on Pipe and
Guinea Pig are the amity: Pipe takes Friendly, Guinea Pig Trusting (read by tapping the lock, 2026-12-31).

### What runs

    python run_barter.py --dry-run --task=dene_pipe_bazaar     # the plan
    python run_barter.py --task=dene_pipe_test                 # timed, sells nothing, waits for nothing
    python run_barter.py --task=dene_pipe_bazaar

1. **Everything that can stop it is asked in the port, before anything is bought**
   (`brain/barter_chain_command.py`): each village's list, read over the world map; a good under a red
   lock, unless gifts open it (below); the hold; the time of arrival against the reset; the route home, planned and saved; the bazaar.
   Any of them ends the run with the reason. The bot does not tap the lock itself.
2. **The plan** (`brain/barter_chain.py`, no phone and no screen): backwards from the last good, whole
   rounds, the order with the least sailing time, and the hold checked at every stop with the supplies.
   Bought materials carry 15% extra as long as that costs no round.
3. **Each stage is an ordinary mission** (`MissionRunner` with `InAChain`). What later stages need is kept
   from every sale, trim and overflow; an early stage stops at the rounds the later ones take. A stage
   short of one round of a material stops before it sails on.
4. **The way home** (`WayHome`): the saved route, the canal, the sale. It logs when the fleet left the
   village, reached Port Said, came through the canal and was ready to sell (`[way home]`).
5. **A restart** goes on from the stage it was in (`mission_progress`, up to 6 hours after the last write).
   Restarted at sea on the way home it does not set the saved route again, which would sail it from its
   first stop: it waits until the fleet is ashore and plans on from there.

The villages come from the KB: the nearest one that makes the good and that the player has entered
(`entered` in `villages.json`; Sirionó is not). The way home comes from
`memory/knowledge/world_map/planned_routes.json`, which holds the user's stops; another chain gets one by
adding a line there. `"ice": true` in it opens the ice waters **for that mission only**
(`sea_distance.ice_open`), and its clock is measured with the latitude taken out. Elsewhere the distances
and `closed_waters.json` are as they were.

**Amis to Dene** is sailed direct from Tainan, the harbour beside Amis, when its supplies last. If the game
refuses the course ("There is an area that requires 80 or above ...", which the bot cancels) or it cannot be
set, and the fleet has not left, the leg goes by a route once instead of ending the mission
(`_DirectIfSupplied`). The user's stops are tried first, Edo and Korf (`planned_routes.json`). One whose leg
is red or too long is passed over for the next, then for the chart's own offers.

### Goods that take an amity grade: gifts (built 2026-12-31, not run live)

Which grade a good takes is kept in the KB (`preconditions.amity_min` in `recipes.json`). A locked good
whose grade is known, at a village read as below it, is planned with gifts. Any other lock, or a grade that
was not read, still ends the run in the port. The rounds are counted at the grade the gifts bring (Friendly
at Dene: 7 a day), and `--dry-run` says so.

- **The grade is read on the barter panel before every round** (`Barter.needs_grade`), so gifts are asked
  for on arrival, after rounds that lowered the amity, and on entering again after the reset
  (`brain/barter_at_a_grade.py`). No gift is given for a round that will not be played, and no round of such
  a good is negotiated, because that costs amity.
- **`AmityAtLeast(grade)` is achieved on the village's Gifting page** (`brain/activities/gifting.py`), and is
  done when the page shows the grade. Friendship Tokens pay when there are any. Without them blue gems do, up
  to the limit in the command: `..., spending up to <N> blue gems on gifts`. **Without that clause no blue
  gem is spent.** Of several gifts in blue gems it takes the dearest that fits, which is the one to maximum:
  what is above the grade is what the next rounds may take away.
- **A price is paid only when it is recognised**: the token by its picture, a blue gem by its blue. Red
  gems, ducats, tokens and gems together, and anything unread are refused. The question after it goes to
  `brain/work_dialogs.py`, where a red gem or an unrecognised price on the button is refused whatever Claude says.
- **The limit is for the whole mission.** What was spent is kept in `mission_progress` (`gift_gems`), counted
  before the gift is confirmed. A restart may name another limit and still goes on with the same mission.
- **No gift, or the limit reached**: at the last village the bartering ends, and what was made is sailed home
  and sold. At an earlier village, or when nothing was made yet, the mission stops with the goods aboard.

**Whether the player holds tokens shows only in the village**, after the materials were bought. Not seen yet: a
price in blue gems, what follows the "Yes.", and how much a round of Pipe changes the amity.

---

## 1. Why the current planner cannot

`brain/barter_quantity.plan_barter_rounds(output_per_round, needs, rounds_remaining,
free_space, ...)` sizes **one good at one village**. Every one of its inputs is a given:

- `rounds_remaining` is *handed to it* — the Base tab's `barters_total − barters_used`.
- `needs` is one recipe's per-round materials, all assumed **bought at ports**.
- the village is chosen by the command, not by the plan.

So the planner optimises against **hold space and materials**. In a chain neither is the
binding constraint — **rounds are** — and rounds are the one input it treats as fixed.

### The round budget belongs to the village, not the good

The daily allowance is per village and shared by everything it trades (`barter_rounds_total`:
7 at San, Hutu, Svear and Apache; 6 at Melanesian; 5 at Berber; these move, and Svear was 6
on 2026-12-14). Two barters at one village
compete for one pool. That single fact drives the whole design — see the memory
`a-villages-rounds-are-one-budget`.

A round spent on the final good is worth much more than one spent on its intermediate, so:

> **Spend a village's rounds on the best good it can make, and get the intermediate
> somewhere else** — even when that village could make both.

Live precedent (user, last season): both Hutu and San offered a seasonal good taking Bambara
Groundnut, and both could make Groundnut. The play was to barter Groundnut at **San**, sail to
**Hutu**, and spend all seven of Hutu's rounds on the seasonal good.

### Two topologies

- **Same village** — Svear trades Birch Tree *and* Näverslöjd (`Näverslöjd ← Birch Tree 252 +
  Iron 126`). The rounds must be split; there is nowhere else to go.
- **Across villages** — `Eagle Feather ← Pulque + Guarana`, neither made at Cheyenne.
  Routing is the lever, and geography matters: of the three villages trading American Bison,
  the one that trades NEITHER Moccasin nor Eagle Feather sits at the fork leading to the two
  that trade both.

---

## 2. The algorithm — plan backwards from the final good

The last stage is exactly today's barter: bounded by hold capacity, and to be maximised.
Everything upstream exists only to feed it.

```
plan(G, V):                       # final good G at village V
    rounds_G   = ceil(capacity / output_per_round(G, V, amity))
    materials  = rounds_G x per_round_inputs(G, V)
    budget     = barter_rounds_total(V) - barters_used(V)
    if rounds_G > budget: rounds_G = budget          # cannot fill the ship today
    spare      = budget - rounds_G

    for M in materials where M is itself a barter good:
        rounds_M = ceil(materials[M] / output_per_round(M, ?, amity))
        if V trades M and rounds_M <= spare:
            make M at V;  spare -= rounds_M          # same-village stage
        else:
            W = a village trading M, chosen for detour cost   # cross-village stage
            recurse plan(M, W) for the quantity needed
```

Two decisions fall out, and the bot makes neither today:

- **Assignment** — not *"where is this good made"* (several places may make it) but *"where is
  it cheapest **in rounds** to make it"*. A village with nothing better to do has cheap rounds.
- **Allocation** — how one village's budget splits when it must make more than one stage.

Note the intermediate stage is **not** capacity-bound: it needs exactly
`rounds_G x ratio` units, not a full hold. Overshooting it costs rounds that the final good
wanted.

### The Plains villages — the topology this design is aimed at

**Read from the game 2026-09-10** (`tools.learn_village_barter` on all three). The user's
account was right about the shape; the read adds the numbers and two corrections.

```
Cheyenne : American Bison, Moccasin, Eagle Feather, Goldenseal   5 rounds, Neutral
Sioux    : American Bison, Moccasin, Eagle Feather, Goldenseal   5 rounds, Neutral
Pawnee   : American Bison, Goldenseal                            5 rounds, Neutral
                                          ^^^ not Bison ALONE — but no Moccasin, no Eagle Feather
```

**Five rounds, not seven, and Neutral amity everywhere.** Moccasin yields 859/round, so
filling a 4,952 hold takes ~6 rounds — *no single village can fill a hold with Moccasin in a
day at current amity*. Amity-building is a precondition of this chain, not a refinement: a
grade adds a barter AND improves the ratio ([[amity-drives-rounds-and-ratio]]).

**The materials differ per village, and they invert the easy answer:**

| American Bison | Horse | Hand Cannon | Bullet | | Moccasin | Bison | Wool |
|---|---|---|---|---|---|---|---|
| Sioux | 126 | 126 | 126 | ← cheapest | Sioux | 251 | 251 |
| Cheyenne | 126 | 146 | 146 | | Cheyenne | 251 | 291 |
| Pawnee | 166 | 186 | 186 | ← ~30% dearer | | | |

So Pawnee has **cheap rounds and the worst ratios**, Sioux **the best ratios and the dearest
rounds** (its five are also wanted by Moccasin and Eagle Feather). Assignment is a real
trade-off, not the one-line answer this doc first gave it.

**And it cannot be settled yet**, which is the schema gap of §3 proved on fresh data:
`American Bison.output_per_round` is `{'Neutral': 923}` — one key for three villages.
Cheyenne's Bison read **859** (frame 00 of the 2026-09-10 sweep); the stored value is 923,
from whichever village was read last. If Pawnee's dearer materials buy a higher yield, routing
through it may win anyway — and the KB cannot represent the question.

Chains now fully sourced by the same read:

```
Moccasin      <- American Bison  [Sioux, Cheyenne, Pawnee] + Wool (ports)
Eagle Feather <- Pulque  [Apache, Chinook] + Guarana [Jívaro, Witoto]
```

Four things follow, and together they are the argument for this design:

1. **Pawnee is the low-CONTENTION village, not the cheap one.** It trades no Moccasin and no
   Eagle Feather, so its rounds compete with nothing the chain wants — but it also has the
   worst Bison ratios, and it does trade Goldenseal. "Cheap rounds" and "cheap goods" point
   at different villages, which is exactly why assignment has to be computed rather than
   looked up.
2. **The detour is nearly free**, because Pawnee lies at the fork leading to the other two.
   Geography turns a two-village chain into one route rather than a round trip.
3. **Cheyenne and Sioux each face the allocation problem in full** — four goods, one shared
   budget of five. This is where "which good does this village's allowance buy" cannot be
   dodged by routing. The user's rule of thumb: at a village trading both a good and its
   material, the amounts are usually abundant enough that one day's rounds serve both, and
   the other village is the fallback for when they are not.
4. **Eagle Feather is a three-village chain at minimum** — Pulque at Apache or Chinook,
   Guarana at Jívaro or Witoto, neither made where Eagle Feather is traded. Two upstream
   stages at two other villages, each with its own daily budget, so the deepest plan belongs
   to the highest-value good.

### Worked: Moccasin, on the measured numbers

Capacity 4,952. Moccasin yields **859/round** and takes **Bison 251 + Wool 251** at Sioux
(Wool 291 at Cheyenne). Bison yields ~859-923/round and every village has **5 rounds**.

| | |
|---|---|
| rounds to fill the hold with Moccasin | `ceil(4952 / 859)` = **6** |
| but a day allows | **5** — so one village cannot fill it at Neutral |
| Bison needed for 5 rounds | `5 x 251` = **1,255** |
| rounds to make that Bison | `ceil(1255 / ~900)` = **2** |
| 5 (Moccasin) + 2 (Bison) at one village | **7 > 5** — does not fit |

So the chain does NOT fit in one village, which is what sends Bison to Pawnee — and there the
5 rounds go entirely to Moccasin, yielding ~4,295 of a 4,952 hold. Whether Pawnee or Sioux
should make the Bison is the trade-off above, and it turns on the per-village yields the
schema cannot yet hold.

Amity changes this materially: a grade adds a barter and improves the ratio, so Friendly
could put 6 rounds within reach and fill the hold at one village.

---

## 3. What the KB can and cannot answer (measured 2026-09-10)

**Has:**

- `BarterRecipe.villages` — `Bambara Groundnut → [San Village, Hutu Village]`,
  `Moccasin / American Bison / Eagle Feather → [Cheyenne Village]`.
- `village_inputs` **per village**, and they differ: San needs Pig 218/round, Hutu 188.
  A chain plan must use the per-village figure, not the recipe's default.
- `output_per_round` keyed by amity grade — `Bambara Groundnut {Neutral: 829, Friendly: 988}`,
  `Birch Tree {Neutral: 448, Friendly: 495}`. Amity is an input to the plan, not a detail.
- `barter_rounds_total` per village.

### The same good is a different trade at each village

Not only the ratios — the **materials themselves** can differ by village (user, 2026-09-10).
`village_inputs` is keyed by village and can carry that. **`output_per_round` cannot**: it is a
flat `{amity_grade: qty}` map on the recipe, shared by every village that trades the good.

Box of Nutmeg is the case to test against:

```
villages:         ['Melanesian Village', 'Malay Village', 'Khmer Village']
village_inputs:   { melanesian_village: [...] }          <- one of the three
output_per_round: { 'Neutral': 591, 'Friendly': 679, 'Trusting': 616 }
```

Three villages, one yield map. Choosing among them means comparing yields, and the yields are
stored so that they cannot be told apart.

Bambara Groundnut is the case where both villages HAVE been read, and it shows assignment is a
real choice with a real answer: San and Hutu both yield 988, but San wants **Pig 218/round**
against Hutu's **188**. Same output, 16% less Pig — Hutu dominates San for this good outright,
and nothing in the bot notices. (Only two recipes in the KB name more than one village today:
these two.)

There is a symptom of that collapse already in the data: **Trusting 616 < Friendly 679**, where
a higher amity grade should improve the ratio (`amity-drives-rounds-and-ratio`). Two
explanations, not yet separated — the grades are not ordered as assumed, or those readings came
from *different villages* and were merged as interchangeable. The second would make the anomaly
a direct consequence of the flat key. **Read the grade order off a village panel before
believing either.**

So `output_per_round` wants the same treatment `village_inputs` already has:
`{village: {amity_grade: qty}}`. Migration must not invent a village for existing entries —
a yield whose village is unknown is unknown, and an unmeasured village counts for nothing (the
same rule the low-stock gate learned).

**Cannot, and these are the real blockers — data, not algorithm:**

1. ~~**`output_per_round` is `{}` for every chained good**~~ — **collected 2026-09-10** for
   Bison, Moccasin, Eagle Feather and Goldenseal by adding the Base tab read to
   `tools.learn_village_barter` (the grade is the key it is stored under, and the tool never
   opened that tab). What remains is that the key is the GRADE ALONE — see "the same good is a
   different trade at each village". Näverslöjd is still unread.
2. ~~**`source_villages` is empty on every chained material**~~ — **fixed 2026-09-10**. The
   learner called a wrapper that kept only `['market']`, so the village was read by the same
   code hardened on the Damascus Steel panel and discarded a line later. One call site.
   Note the panel read is not authoritative on its own: Cheyenne's listed all three Bison
   villages, Sioux's listed two, so sources must UNION rather than replace. The derived join
   (material -> recipe -> `villages`) proved the more reliable of the two and is still worth
   building — it is what repaired the dropped Pawnee entry.
3. **Nothing consumes it for planning.** `mission_runner.py:692` is explicit: the reroute
   builds a `gather` leg that **buys**. A material only a village trades has no path.
4. ~~**The village index is incomplete**~~ — **Cheyenne, Sioux and Pawnee read 2026-09-10**,
   each with amity, rounds and eligible goods. The learner had also been passing a name-only
   `Village` to `save_village`, which REPLACES the record, so learning a village's goods
   erased its amity and rounds; it now merges.
5. ~~**`Guarana` has no recipe at all**~~ — **sourced 2026-09-10** to Jívaro and Witoto
   Village, Pulque to Apache and Chinook. Neither village has been READ yet, so their yields,
   ratios and rounds are unknown and Eagle Feather still cannot be sized.
6. `waversioja` is an OCR-corrupt duplicate of `Naverslojd` and would be planned as a
   separate good.

---

## 4. Build order

Data first — the algorithm is cheap and cannot be tested without it.

1. **Resolve a material to its producing villages** by joining material name → recipe →
   `villages`, and record it in `source_villages` so the join is not re-derived. Cheap, pure,
   testable offline against the existing KB.
2. **Fill the village index.** Cheyenne and the other Bison/Moccasin villages need a remote
   check each: `output_per_round`, `barter_rounds_total`, `eligible_goods`. This is the
   long pole and it needs sailing.
3. **A round-budget model** — `barters_total − barters_used` per village, spent by the plan
   rather than handed to one call.
4. **Backward planner** over §2, emitting the existing `SubTask` legs. Plan-only first: print
   the assignment and the allocation and let a human check them before anything sails.
5. **Execution** — `mission_progress` phases are per-mission today (`planning / gathering /
   bartering / sailing_route`); a chain needs them per stage, or a stage index alongside.

## 5. Open questions

- **Staleness.** `output_per_round` re-rolls ~6h and amity decays. A chain spans days
  (`barter-chains-are-the-endgame`). What is re-checked between stages, and what is pinned?
  Today the recipe is pinned at mission start precisely to stop re-checks sailing the fleet
  out of a village it had reached.
- **Seasonality.** "Both Hutu and San had a seasonal barter taking Groundnut" is a
  *this-season* fact. Assignment must be re-derived when the window re-rolls, never cached
  as a route.
- **The dump rule inverts mid-chain.** `dump-materials-only-on-the-last-round` and "the
  output is never a dump candidate" contradict each other at Svear, where Birch Tree is both.
  Whether a material may be dumped depends on what the *rest of the plan* still wants — which
  is the same mission-level knowledge assignment needs. The three deferred overflow fixes
  (dump ordering, the three-tile completeness check, the misleading log lines) should land
  after this is decided, not before, or they will encode the single-village assumption.
- **Is a partial chain worth running?** If Cheyenne's rounds cannot fill the hold with
  Moccasin, is a half-load better than a Bison-only trip that sets up a full load tomorrow?
