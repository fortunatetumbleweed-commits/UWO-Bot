# Learn mode — a use case learned from captures, run from data, graduated to local models

**Status: PROPOSED (2026-12-08).** Not built. Three decisions are still open (§11).

**The aim** (user, 2026-12-08). The bot gets a LEARN MODE for a new use case, investment
first:

  1. the user (or Claude) captures one or more sessions of the use case, covering its
     branches (e.g. Put In Bulk on or off);
  2. Claude analyses and labels the captures and builds a model of each screen;
  3. ONE generic use-case runner executes any learned use case from its data files;
  4. during runs the local models (OmniParser, Qwen, small trained models) are scored against
     Claude, and once they agree to a threshold (say 95%) Claude is asked only when the local
     answer is unsure;
  5. each use case has a SUCCESS CRITERION checked before and after. Claude's way is tried
     first; if it succeeds it is taken as right, and if it fails the other way is tried. The
     world decides which model was right, not either model.


## 1. Why: the components exist, but nothing assembles them into a screen

The codebase organises UI knowledge in six places that cannot see each other:

| Layer | Where | Keys on |
|---|---|---|
| Element | `vision/omniparser.py` `DetectedElement` | bbox, label, `text`/`button`/`icon` |
| Screen | family CNN, `vision/state_fingerprints*.py`, `perceive._classify_nav_state_inner`, `vision/panel_context.py`, `vision/scene_model.py` | words inside fixed rectangles; left-menu wording |
| Context | `brain/*_context.py` + each activity's `_HANDLERS` | per-place word and structure tests |
| Component | `vision/region_detectors/*` (dialog, goods tiles, left menu, keypad, buttons, panels) | per-component structure |
| Knowledge | `memory/knowledge/scene_layouts/**.md`, `obstruction_analyses/`, learned fingerprints | prose; per-dialog verdicts |
| Lifetime | `perceive_repository`, `[owned]` | `COMPANY > FLEET > PLACE > BUILDING > PANEL` |

There is no containment (the Market screen HAS a left menu, which HAS a lit item), and no
element carries a ROLE (title, menu item, panel header, commit button). Every reader re-derives
both, usually from a y-cutoff. That is how three readers came to hold three different boxes
for "the title" (`TOP_LEFT_TITLE` y<0.10, `SUB_MENU_TITLE` y<0.22, `_title_element` y<0.11).

**The evidence that settles the approach** — Claude on frames 21-25 of
`trace_barter_cmd_2026-10-11T18-29-50` (Calais market):

  * it described each screen as ROLES and their arrangement, and said what tells it from its
    nearest sibling;
  * it ranked the Purchase/Sell cues: the LIT menu item first, then the refresh strip, then
    the stats box's line count, with the title words fifth;
  * it showed that both words appear on all three market screens, and that the classifier's
    match `['purchase', 'sell']` on the Sell page (18:33) was the unlit `Purchase` MENU ITEM
    at y≈0.15 falling inside `SUB_MENU_TITLE`. The "sub-menu title at cy 0.13-0.17" measured
    on 2026-09-08 was the lit menu item, which only coincidentally says the same word;
  * it flagged the restock timer and the refresh cost (28 → 27, no input) as readings that
    must never be part of a signature.

That analysis IS the missing screen model. Learn mode is the way to produce one per screen,
save it, and use it.


## 2. The rule: a learned use case is a MAP and a CONDITION, never a recording

This has been tried once. `tools/capture_flow.py` + `tools/analyze_flow.py` recorded screens
one keypress at a time into `memory/knowledge/flows/{market_buy,market_sell,harbour_depart}/
flow.json`. That was a SEQUENCE, and the market spent the following months moving off
sequences onto context handlers, because a sequence breaks on the first screen it did not
record (Guiding Principles #5, #8).

So what learn mode produces is:

  * a set of SCREENS, each recognisable on its own;
  * TRANSITIONS between them (an action on a role, and the screen it leads to);
  * a GOAL CONDITION, read on a named screen.

The runner never replays. Each step it asks the three questions of Principle #8 against the
map. Recorded coordinates are never used; a role is found again in the current frame.


## 3. The pipeline

```
 learn mode (observe only)        Claude                   review              run
 ─────────────────────────   ─────────────────────   ──────────────────   ─────────────────
 user plays, recorder saves  →  labels each frame:  →  user accepts or  →  UseCaseActivity
 (before, touch, after)         screens, roles,        fixes on a review    follows the map;
 for every touch;               signatures,            page (boxes drawn);  local models run
 2+ sessions that differ        transitions, values,   output = first       alongside Claude
 on purpose                     goal condition         GOLD SET             and are scored
```

**Capture.** The recorder saves, for every touch: the settled frame before it, the touch
point (from `adb shell getevent`), and the settled frame after it. No keypresses. The bot has
no touch recorder today (nothing in the repo reads `getevent`). Learn mode never taps.

**Sessions that differ on purpose.** Record at least two: a different port and a different
amount. What changed between them is a slot or a reading; what stayed identical is fixed text
(§5). Branches (Put In Bulk on or off) are recorded too, and become VARIANTS of one screen — a
toggle role in a different state — not separate screens.

**Claude labels** one session per call, with the touches as context, and returns the three
files in §4. It proposes; the user reviews before anything runs.

**Review** is a page extending `tools/trace_viewer`: each frame with Claude's boxes and roles
drawn on it, accept or fix. Roughly 20-40 frames for investment — an hour, not days. The
reviewed frames are the first GOLD SET (§7).


## 4. The data files

Proposed home: `memory/knowledge/usecases/<name>/` for the model (committed), captures under
`data/learn/<name>/` (frames, large; whether they are committed is open, as for
`data/sessions/`).

**`screens/<screen>.json`** — one per distinct screen:

  * `regions`: each with a `role`, a normalised bbox, `interactive`, and `required` (must be
    found for the screen to count as recognised);
  * `signature`: which roles are present and how they are arranged, plus `distinguishes`: the
    ONE feature that separates it from its nearest sibling;
  * `variants`: the same screen with a toggle in another state;
  * `constraints`: rules a correct reading must obey (commit button is gold; nothing inside a
    tile is a control; the title sits beside the back chevron) — the rules already scattered
    through the codebase, given a home;
  * `readings`: values the screen reports, where, and their type and range.

**`transitions.json`** — from screen A, action on role R, leads to screen B. The arrival at
B is the action's PROMISE, checked with the four verdicts of Principle #9 (LANDED /
NO_CHANGE / ELSEWHERE / LOST). Each transition is marked `reversible` or `irreversible`.

**`usecase.json`**:

  * `slots`: parameters the caller supplies (port, target points);
  * `goal`: the condition and the screen it is read on (`this port holds ≥ target points`);
  * `success`: the before/after criterion (§6);
  * `derived`: values computed from slots and readings (the amount to type), as a rule the
    user approves — see §5.


## 5. Values: four kinds, confirmed by two sessions

Every value Claude finds on a frame is one of:

| Kind | Example | Used as |
|---|---|---|
| FIXED | `Total Investment` | part of the signature |
| SLOT | port name, target points | supplied by the caller |
| READING | current points, gems held, restock timer | read each time, never identity, never stored |
| DERIVED | amount to type = f(slot, reading) | computed by an approved rule |

Claude classifies; two sessions that differ on purpose CONFIRM it — anything that changed is
not FIXED. A value Claude could not read is flagged in review, never dropped: a missed number
makes a reading look complete (the lost `44` on the Matchlock Gun tile, CLAUDE.md).

**Learned data says WHERE an amount goes, never HOW MUCH to spend.** The spending decision
stays in code (`brain/investment.py`, `5cb9baa`), and every irreversible transition still
passes `brain.game_rules`. A general runner that can tap anything is a general runner that
can spend the certificates (Principle #8, corollary).


## 6. The success criterion — the world decides which model was right

Every use case declares a SUCCESS CRITERION: observations taken BEFORE the use case starts
and AFTER it finishes, and the relation between them that means it worked. It is Principle
#2 applied to labelling: *done* is an observation, and so is *right*.

**Investment:**

| | Observation | Where |
|---|---|---|
| before | the port's investment points `P0`; the certificates and ducats held `R0` | the port's pill / the invest dialog; the hold of currencies |
| after | points `P1`; resources `R1` | same places |
| success | `P1 ≥ target`, and `P1 − P0` and `R0 − R1` match what the dialog's bottom bar said would be spent and gained | |
| progress | `P1 > P0` but below target | not a failure; the goal is not met yet |

**Built 2026-12-10** as `brain.investment.judge`, with the user's rule: target 2,000 of OUR
points (`Investment Point Goal`; 1,000 until 2026-12-12) AND a weekly drop of at most 5%, read from
the message at the foot of the Invest page; deeds first, at any ducat balance; ducats only for what
the deeds cannot cover, never below 10 billion. Verdicts: `success`, `stopped` (the rules
allow no more), `short`, `nothing_spent`, `spent_not_gained`, `rule_broken` (met, but money
spent against the rule), `unreadable`. `BureauActivity.verdict` logs it as `RESULT` at the end.

**Two levels of check, not one:**

  * per STEP — the transition's promise (Principle #9): did this action land where it said?
  * per USE CASE — the success criterion: did the whole thing achieve its purpose?

A run can keep every promise and still fail (the right screens, the wrong amount), so the
step checks alone cannot certify it.

### Claude first; on failure, the other

  1. Each step both Claude and the local models answer; the runner FOLLOWS Claude, and records
     every step where they disagreed.
  2. At the end the success criterion is checked.
  3. **Success** → every executed step is labelled OUTCOME-VERIFIED: Claude's answer was right,
     and a local answer that disagreed at that step was wrong. These labels join the gold set
     without needing review.
  4. **Failure** → a second attempt follows the LOCAL answer at the steps where they disagreed
     (Claude everywhere else). If it succeeds, the local answer was right at the divergent
     step and Claude's was wrong; both are labelled accordingly.
  5. **Both fail** → the frames go to the review set (§7), and the use case reports failure.

### Where trying "the other way" must stop

Retrying is free only while nothing irreversible has happened. So the failure is classified
first, by the same before/after observations:

| Failure | What the observations show | Next |
|---|---|---|
| NOTHING SPENT | `R1 = R0`, `P1 = P0` | safe — try the other way |
| SPENT, NOT GAINED | `R1 < R0` but points short of what the dialog promised | STOP. No automatic retry; escalate to the user. Something was paid for. |
| LOST | the run ended on a screen nobody expected | re-orient (dispatcher), then decide; never repeat an irreversible step |

An alternative answer is never applied AT an irreversible step without passing
`game_rules`, and the number of attempts per invocation is bounded (two). A failed attempt
that spent nothing is what makes the second one affordable; that is why the classification
comes first.

### The credit is per step, and needs care

A successful run proves the path, and each step's kept promise proves that step. It does not
prove the local model's disagreeing answer would have FAILED — only that it was different.
So a disagreement at a step whose alternative was never tried is recorded as
`unverified-disagreement` and sent to review, not counted against the local model.


## 7. The gold set, and graduating local models

**Start with a reviewed gold set** (§3): Claude's labels on the first sessions, accepted or
fixed by the user. Claude is measured against it too — Claude saw frames 21-25 downscaled
and its boxes are estimates, so "match Claude" is only a valid target where Claude itself
scores high against gold.

**Grow it where it is weakest.** Every frame where Claude and a local model disagree during a
run is saved for review — exactly the cases worth labelling. Outcome-verified steps (§6) join
without review.

**Score by what each answer is for:**

| Answer | Scored by |
|---|---|
| screen identity | exact match |
| role assignment | right element given the right role |
| box | the tap point falls inside the true box (overlap scores punish differences that do not move the tap) |
| reading | exact value |

**Graduate per screen and per role, not globally.** The investment-points reading may pass
95% long before "which card is this" does. A role that passes stops asking Claude, except:

  * when the local answer is UNSURE (§8);
  * on a random audit sample (1 in 20), so a model that drifts while staying confident is
    still caught;
  * on a screen not in the map.

A role whose audit agreement falls below the threshold is demoted back to asking Claude.


## 8. "Unsure" is decided by checks, not by model confidence

Local models are often confidently wrong (the family CNN read the Svear village as
`transient` at 0.87-0.96 on all five frames). So the local answer counts as SURE only if all
of these pass:

  * **signature margin** — the best screen beats the second by a gap measured on the gold set;
  * **required roles present** — every `required` region of the matched screen was found;
  * **constraints hold** — the screen file's `constraints`;
  * **readings are consistent** — they parse, fall in range, and agree with each other and with
    the last known state (cargo ≤ capacity; points do not fall after an invest — *constraints
    beat votes*);
  * **the last promise was kept** — after a NO_CHANGE or LOST, the next look is unsure whatever
    the matcher says.

Any failure → ask Claude, and the frame joins the review set.


## 9. Generality: build for one, prove on a second that differs

  * Build the runner against investment; keep the FILE FORMATS general from the start —
    formats are cheap to get right early and expensive to migrate; runner code is the opposite.
  * Prove generality on **market buy**: a keypad, a toggle (Put In Bulk), a cart, and a
    repeated component (goods tiles) — none of which investment has — and existing
    hand-written code to compare against.
  * The test is market buy running with NEW DATA FILES and NO runner code changes. Every code
    change it needs marks a place the first design was specific to investment.
  * In code stays only what the runner must DECIDE: irreversible actions (`game_rules`), the
    success check, the four verdicts, the spending decision. Everything that DESCRIBES the
    screen is data.


## 10. What already exists to reuse

| Piece | Where | Role in learn mode |
|---|---|---|
| Investment as a goal, one action per step | `brain/activities/bureau.py` (`Invest`), `brain/invest_leg.py` | the baseline the learned runner is compared against |
| What to spend | `brain/investment.py` (`5cb9baa`) | stays in code; called by the runner |
| Invest dialog reader, bottom-bar check | `vision/region_detectors/invest_dialog.py` (`a7e7d26`) | the success criterion's "what the dialog said" |
| Investment pill, map-mode selector | `vision/region_detectors/investment_pill.py`, `map_mode.py` | before/after readings |
| Answering dialogs, red-gem refusal | `brain/game_rules.answer_dialog` | gates every irreversible transition |
| Ask-once, cache-by-hash consult | `vision/obstruction_consult.py` | the shape of the Claude call |
| Frame viewer with boxes | `tools/trace_viewer` | basis of the review page |
| The dialog signature design | `docs/the_prompt_is_the_signature.md` | the same idea for cards; screens files subsume it |

Related: `docs/an_action_declares_what_it_promises.md` (transitions' promises),
`docs/the_plan_is_a_checklist.md` (done is a predicate), `docs/intent_graph.md` (transitions
as edges, the next intent rather than a plan), `docs/screen_knowledge_as_kb.md`,
`docs/game_element_detection.md`.


## 11. Decisions (user, 2026-12-08)

  1. **Capture: the touch recorder first** (`getevent` while the user plays). Keypresses, as
     `capture_flow.py` did, only if the recorder proves unworkable.
  2. **Existing investment code stays as the BASELINE** (`BureauActivity`, `brain/invest_leg.py`)
     until the learned runner matches it on a live leg. Compare on the success criterion,
     steps taken and Claude calls. Both run in the dispatcher since 2026-12-12, so time compares too.
  3. **Runner placement: a `UseCaseActivity` inside the dispatcher, routed by GOAL**
     (confirmed — it leaves the existing activities untouched). The baseline was the other shape, with
     its own loop in `run_invest.py`, until it became the `Invest` goal on 2026-12-12. Inside the dispatcher the use case inherits obstruction
     clearing, dialogs through `game_rules`, re-orientation on LOST, and can be one leg of a
     mission (sail to Kilwa, then invest).
       * The task layer hands `RunUseCase(name, slots)`; the dispatcher routes any such goal to
         `UseCaseActivity` whatever the screen (per-goal routing exists since 2026-09-11).
       * The activity matches its OWN screen files (Principle #1: routing central,
         interpretation local — as `market_context` does); learned screens never enter the
         global fingerprint registry.
       * The Claude-first / other-way attempts (§6) are work orders from the passive task
         layer (Principle #7), not retries inside the activity.
       * `run_usecase.py <name> ...` launches it through `run_goal`, as easy to start as
         `run_invest.py` without a second loop.
     **The cost**: the dispatcher clears obstructions BEFORE offering the step to an activity,
     so a learned screen perceive does not recognise reads `unknown` and falls into the
     unknown-blocking path (Qwen/Claude teaching, possibly a dismiss tap) — on a screen the use
     case knows. The fix: while a use-case goal is active, ask the use case "is this screen
     yours?" before treating it as an obstruction. Small, but in `brain/dispatcher.py`, which
     is shared — so it is a full-suite change.


## 12. Build order

  1. This doc, agreed.
  2. The touch recorder; learn mode as a run mode that never taps.
  3. Record two investment sessions that differ on purpose (port, amount).
  4. Claude labels them; the review page; the first gold set.
  5. The runner, as an activity, with the success criterion and the before/after check.
  6. Live runs with Claude answering and local models scored alongside; graduation per role.
  7. Market buy from data files only.
