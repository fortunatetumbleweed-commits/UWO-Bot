# A screen is described once, then reasoned over

**Status: PROPOSED, not built (2026-10-06).** Written after an experiment on the Bureau's
Invest sub-menu, where the local model failed four times on the same screen and succeeded as
soon as it was given a description instead of an element list.

## The experiment

One frame: inside the Bureau, Invest sub-menu, the port holding 43 of a 500-point goal. One
intent: invest in this port. Four attempts, in order:

| input | prompt | answer |
|---|---|---|
| `qwen_perceive`, full KB context | 26,441 chars | scene_type `harbor`; echoed the task hint back as the detail |
| hand-written, 15 labelled right-panel elements | 1,806 chars | `{"id": 1}` — the **red gem counter** |
| hand-written, narrowed to the 3 Invest buttons | <500 chars | correct id, invented reason ("Commerce has the highest goal of 2000") |
| simplified, all 76 raw elements | 2,784 chars | `{"index": 1}` — an **unlabelled chrome icon**, and it invented the label |

Note the shape of the failures. Twice it answered `1` regardless of whether it was offered
fifteen candidates or seventy-six, each time with a confident sentence attached. The output
was always well-formed JSON. **The failure mode is not malformed, it is confidently wrong**,
which is the worst kind to build a tap on.

Then the same model, same intent, same context — but handed Claude's *description* of the
screen rather than the element list:

> **Next action:** Click the "Invest" button in the middle-right area of the Investment
> Categories section.
> **Why:** The "Invest" button is the primary action to take when investing in the port's
> Bureau. It initiates the investment process, which requires choosing the amount to invest.

Correct, sound, and from a 1,454-character prompt — SHORTER than the one that returned a
chrome icon. Length was never the constraint.

## Why the element list cannot work

`label, type, cx, cy` discards exactly what makes a screen legible. On that frame SIX
elements carry the label `Invest`:

    x=185  y=58    the left-strip sub-menu entry
    x=2073 y=144   the right panel's TITLE
    x=2076 y=431   the Industry category's button
    x=2076 y=611   the Commerce category's button
    x=2079 y=795   the Military category's button

Nothing in the tuple says which is a menu item, which is a heading, and which three are
actions — nor that each action belongs to the row named above it. A reader given only that
cannot tell them apart. Neither could a person.

Claude, given the IMAGE and no element list at all, bound each button to its category, marked
`Manage Market Event` as unavailable rather than listing it as an option, and identified the
chevrons as detail expanders. 1,611 input tokens, 373 out.

## The proposal

**Claude describes a screen ONCE. Qwen reasons over that description forever after.**

This is the tiered cascade this project already runs for OCR — local cache, then local model,
then Claude — moved up a level from reading text to understanding screens.

### Key it on the screen's IDENTITY, not its pixels

`obstruction_analyses` keys on a perceptual hash because a given card looks the same every
time. **A screen does not.** A Bureau differs by port, by numbers, by leaderboard; a hash
would never hit twice and every visit would pay for Claude.

The key already exists: `learned_fingerprints` produces stable state ids from structural
signals, and is what named the hurricane screen `learned_sea_god_charm_miracle`. Attach the
description to the STATE ID and it hits at every port's Bureau.

### Describe controls by LABEL, never by coordinate

The description's job is to carry what the element list throws away: grouping, role, enabled
state. Each control recorded with a label that can be matched against a detected element on
THIS frame, so the tap target comes from this frame's parse.

A coordinate in a cache is the one thing guaranteed to go stale — the game re-bakes its
camera-cutout offset per screen, and the same panel has rendered ~110px apart between
sessions (AUDIT.md).

### The description is also an EXPECTATION, and that is half its value

If the cache says this screen has three category rows each with an Invest button and the
parse returns two, the bot knows something is MISSING instead of silently shifting an index.

That is exactly the 2026-09-17 failure: `_explore_left_icons` returned two icons where the
rail had two and the castle was not among them, index 0 meant the scales, and the bot opened
the trade-goods list and typed `Trip` into it four times. A description turns a short read
from invisible into reportable.

### "Confused" is an OBSERVATION, not a mood

Three triggers, all already logged:

  * `[dispatch] no activity for state X — asking for a goal` — the hurricane case exactly.
  * an activity handing back `UNRECOGNISED`.
  * an action that produced no change (see *Detecting a dropped tap* below).

Anything else must not fire the cascade, or it runs on screens that are working.

## What this must NOT become

**Not a licence to tap.** Claude's own reply here ended with "Commerce for trade bonuses",
which nothing on screen supports and which is irrelevant anyway — all three categories add to
the same port total. Cache the recommendation; do not let it choose where money goes. The
existing split holds (`brain/game_rules.py`): the model says what the screen MEANS, the
activity decides what may be PRESSED.

**Not permanent.** Screens change. Two of the three reward icons were redrawn between season
1 and season 7 — only their POSITION in the row was stable. Every entry wants a first-seen
date, a visit count, and a retirement path; a description that disagrees with the parse is a
reason to re-ask, not to trust the cache.

**Not on the tick path.** Claude costs ~2-6s. This fires on confusion, which is rare, not per
frame. Qwen against a cached description is the per-visit path and needs no image at all.

## Did it land? — nothing happened vs something unexpected

Measured ~4.8% of taps land with zero effect (2026-09-02, 3 of 62 in one mission), and the
game also goes unresponsive on its own. Telling those apart, and telling both apart from a tap
that did something nobody asked for, is what decides the response.

**"NOTHING HAPPENED" CANNOT MEAN "NOTHING CHANGED"** (user, 2026-10-06). NPCs walk, water
moves, a recommended button shimmers gold. Measured on a port doing nothing at all, the scene
differed by 2.6-13.1 between consecutive ticks. And tapping ANY point on a port makes the
player run there, so even a meaningless tap changes the screen. A frame diff cannot answer
this question.

**THE DISCRIMINATOR IS THE CONTEXT, WHICH IS ALREADY COMPUTED EVERY TICK:**

| context | expected region | diagnosis | response |
|---|---|---|---|
| same | changed | it landed | carry on |
| same | unchanged | **nothing happened** | RETRY — the same tap, the same point |
| different | — | **something unexpected** | RE-PERCEIVE, and the context may have to change |

Retrying is only ever sanctioned in the middle row, and that is not a new rule: a primitive may
wait for its OWN effect on the SAME screen and never on a transition (CLAUDE.md, *the boundary
is the screen*). Row two is the same screen by definition. Row three has already crossed a
boundary, which is the dispatcher's business, and reissuing there is how one stray tap becomes
two.

A fourth outcome sits outside the table: **nothing animating ANYWHERE** — not the water, not
the NPCs, not the button glow — is a frozen app rather than a quiet one, and wants waiting or
`the_game_is_in_front()`, never a re-tap.

## What "the expected region" means, per kind of change

Only the middle row needs a pixel comparison, and only for changes that stay WITHIN a context.
Everything that crosses a context boundary is answered by the classifier for free. Five kinds,
four of which have a better signal than a diff, three of them already built:

| expected change | signal | built? |
|---|---|---|
| enter/exit a building, a world switch | the family classifier's verdict | yes |
| a dialog / panel / overlay / popup opens | the **scrim** — the gutter white point 255 -> 154 | `vision/overlay.scrim_state` |
| a world-map swipe moves the view | translation in px | `vision/frame_shift.measure_frame_shift` |
| a sub-menu's content swaps | region diff on the content area, chrome excluded | measured, not generalised |
| a checkbox toggles | that one control's box | nothing scoped |

The scrim is the strongest and the most underused: a dialog opening has a PHYSICAL signature
none of the others produce, so "did a dialog open" never needs a diff.

The checkbox is the one that breaks a generic test, and the bot already toggles them (`Put In
Bulk`, Gijón and Bordeaux, 2026-09-27). It is perhaps 40px square against a background moving
by 2.6-13.1, so any frame- or panel-scoped comparison is swamped. It needs the control's own
box, which means the check depends on having LOCATED the control — not on comparing frames.

Measured separations, where a region diff is the right tool:

    the tab strip, across a real switch        6.921
    the tab strip, across four dead ticks      0.109 - 0.113     (x60)

    the Barter Calculations card, 38s, 3 taps  0.000
    the scene behind it, same ticks            2.6 - 13.1

**The expectation names the scope.** A world switch is the whole frame, a sub-menu is the
content region, a dialog is the scrim, a pan is a translation, a checkbox is one control. That
argues for the activity DECLARING what it expects as it acts, rather than a generic verifier
guessing afterwards — which is the perceive-act-verify substrate already sketched in
`docs/perceive_act_verify_substrate.md`.

## Related

- `docs/dialogs_understood_not_matched.md` — the same argument one level down, for cards.
- `vision/obstruction_consult.py` — the working precedent: goal in the question, cached
  learn-once, advisory not authoritative.
- `memory/knowledge/scene_layouts/` — hand-written layout docs. This proposal is the
  automatic version of those, and would retire the TODO-riddled ones.
