# A dialog is asked about once, then answered from the KB

**Status: PROPOSED (2026-10-10).** Written the night a dialog with 3,709 Box of Nutmeg in it
— about 1.29 billion ducats — went unanswered one tap from the sale.

**UPDATE 2026-10-11 — THIS DIAGNOSIS WAS WRONG ABOUT THE CAUSE, AND THE SAME FAILURE
RECURRED AT LISBOA** with 2,188 Birch Tree at 14,625 each. Same card, same goal, same
message. The cause is not among the three listed below.

**The market was never ASKED.** The dispatcher offers a dialog to the activity FIRST, via
`MarketActivity.on_dialog`, whose `_mine` table says which goals own which card. It read
`TRADE_GOODS_INFO: (TrimHold, Hold, FreeHold)` — and the mission's sale runs under
`SellHold` (`barter_mission_live.py`, `run_goal(SellHold(tuple(keep)))`). So `on_dialog`
returned None, and only THEN did `game_rules` see a lone `Cancel` and refuse. Every
observation in §1 is downstream of that. `_on_goods_info`, the context-table handler, was
missing `SellHold` too, so even being asked would not have been enough.

`FreeHold` was added to `_mine` on 2026-09-09, a month before the Box of Nutmeg night — so
that failure was already inside this window, and the fix below would have prevented it.

What this means for the three findings:

  1. **the model saw only `Cancel`** — REAL, and worth the fix it names, but SECONDARY: it
     is only reached once the market has disowned a card it raised itself.
  2. **"knowing the button is not enough"** — MOOT FOR THIS CARD. `market_buy.on_goods_info`
     IS the Max-then-Load sequence, and it already existed. It was unreachable, not absent.
  3. **the consult was dead (RGBA→JPEG)** — real, and since fixed.

Both enumerations now carry every goal; `_mine` names the RULE (`self.GOALS`) rather than
members, because every goal here stages by tapping a tile. And the two regression tests
written after the earlier instances asserted on SOURCE TEXT (`"FreeHold" in src`), so they
passed through the very failures they were written for; both now drive `on_dialog` with
every goal.

**THE PROPOSAL BELOW IS NOT JUSTIFIED BY THIS INCIDENT.** It may still be right for the case
it describes — a card nobody has a handler for — but that was never this card. Read §1-§3 as
observations about the fallback path, not as the diagnosis.

See also the still-unchecked `Put In Bulk` on the sell page, which is what raises this card
at all: the buy side ticks the box, the sell side does not.

## The failure

London, 20:10. 97 minutes of mission behind it: three gathers, six barter rounds, the route
home. The Sell tab open, the goods aboard, and this card up:

```
                        Trade Goods Info                      [X]
  Box of Nutmeg  3709        Calculation
  Spices                     Sales Cost   261,104   Surcharge +87,992
  Description                Per Price    349,096
  Prices  (chart)            [ - ]  1/3,709  [keypad]  [ + ]
  Max Price 638,568          [ Min ]            [ Max ]
  Min Price 255,427          Final Sales Price  349,096
            [ Cancel ]   [ Load ]
```

    FAILED at step mission: sail_route: a confirmation dialog nobody will answer

Three separate things were wrong, and only the first is a bug.

## 1. The model saw one action, and it was Cancel

`DialogModel` reported `actions=('Cancel',)`. OmniParser had seen `Load` perfectly —
`(1205,907,1421,979) type=button` — so the parse was never at fault. `_DIALOG_ACTION_VERBS`
has `cancel` and not `load`, and the colour fallback that exists for exactly this case is
reached by:

```python
if out:
    return out
# NO READABLE VERB — LOOK FOR THE GOLD PILL INSTEAD.
```

It runs only when NOTHING was found. A readable NEGATIVE beside an unreadable POSITIVE is the
one shape it cannot help with — and it is the shape that loses money, because the only option
offered is the one that throws the work away. Measured on that frame: `Load` is 33.5% yellow
and `looks_like_commit_button` accepts it; `Cancel` is 0.0%. Calling `_find_gold_action`
directly returns `Load` at the correct bbox. **The machinery worked. It was never called.**

Fix: run the gold search whenever no POSITIVE was found, not only when no action was found.

## 2. KNOWING THE BUTTON IS NOT ENOUGH

This is the part no existing design covers. Tapping `Load` with the field at `1/3,709` loads
ONE unit. The dialog carries a QUANTITY CONTROL — `Min`, `Max`, `-`, `+`, a keypad field — and
the goal needs `Max` first. **The answer is a short sequence over named controls, not a
button.**

Every mechanism we have returns a single verb: `ObstructionAnalysis.dismissal` is one of
`tap_anywhere | tap_close_x | tap_accept | …`, and `game_rules.answer_dialog` returns one
option label. Neither can say *set the quantity to Max, then commit*.

## 3. The rescue path is dead everywhere

```
[perceive] obstruction consult skipped: cannot write mode RGBA as JPEG
```

The consult never ran. An ADB screencap is RGBA; the encoder is handed JPEG without a
conversion. It fired twice in two seconds here and will fire for EVERY unknown dialog, so the
learn-what-this-is path is currently disabled across the whole bot. The same log line also
shows `goal=None` — even when it does run, it is asked without the intent.

## The frame: UNBLOCKING, never dismissing

**A dialog is never the thing the bot wants. The task is** (user, 2026-10-10: *"the goal of
dialog should always be unblocking rather than dismissing... Dialog shows when the bot is
trying to do a task, the goal is to finish the task"*).

Everything we have is built the other way round. `ObstructionAnalysis.dismissal` names the
answer "dismissal"; the consult prompt asks the model to "work out what it is" and pick the
"SAFEST action that clears the obstruction"; `DialogModel.safe_exit()` is a way OUT.
Dismissing is one possible way to unblock — right for a daily-news notice, wrong for a card
holding 1.29 billion ducats of staged sale.

So the question put to the model is always the same one: **given where I am and what I am
doing, how do I get on with it from here?** A notice answers "tap OK". This dialog answers
"Max, then Load". Same question, same schema, different length of answer.

**THIS IS WHY ONE TEMPLATE IS ENOUGH, and why it must not be tweaked per dialog.** The bot
should not carry a program for each card the game can raise — that is what it has been doing,
and each one is written only after a run dies on it.

## The template — owned by DialogModel, four slots and a constant

`DialogModel` already holds everything the prompt needs, so it is the thing that should build
it:

    DialogModel.consult_prompt(where: str, goal: str) -> str

    1. WHERE THE BOT IS        "in the Sell sub-menu at the port of London"
    2. WHAT IT IS TRYING TO DO "sell the 3,709 Box of Nutmeg in the hold"
    3. THIS DIALOG             title, body, and every control label with its box
    4. THE GAME'S UI IDIOMS    a CONSTANT — the part a general model cannot infer

Only 1-3 vary. Slot 4 never changes:

      - a GOLD/YELLOW filled button is the commit; grey/white is secondary or cancel
      - an X in a corner dismisses without committing
      - `Min` / `Max` / `-` / `+` around a field like `1/3,709` is a QUANTITY SETTER;
        the field reads <staged>/<available> and `Max` stages everything
      - tapping the field opens a numeric keypad
      - Android Back is NOT available: it kills the game

**Measured 2026-10-10: this template, filled in for the Trade Goods Info card, is 3,334
characters and gets the right answer.** Compare the 26,441-character KB dump of 2026-10-06,
which produced `scene_type: harbor`. Containment is not a cost saving, it is what makes the
answer correct.

## The proposal

**Dialogs are the right place for the model, and the only place it needs to be.** They are
bounded, they are rare, they are already detected structurally, and they are where a wrong
guess is most expensive. Everything else the bot does has a cheap structural answer.

### When

A dialog is up, and nothing answers it — no owning activity, no `game_rules` rule, no KB
entry. That is "stuck", and stuck is the trigger. **Never on the tick path for a dialog the
KB already knows**, which is what keeps this affordable.

### The prompt

The four slots above, plus the dialog's own crop as an image. Note the consult ran here with
`goal=None` — intent is exactly what distinguishes `Load` from `Cancel`, and it was missing.

### The answer — a small plan over CONTROL NAMES

```json
{
  "says":     "Confirms how many Box of Nutmeg to load for sale, at 349,096 each.",
  "controls": [{"name": "Max",    "role": "set the quantity to everything in the hold"},
               {"name": "Load",   "role": "commit the staged quantity"},
               {"name": "Cancel", "role": "abandon without loading"}],
  "to_achieve": ["Max", "Load"],
  "costs":    "none — this stages a sale, it does not spend",
  "confidence": "high"
}
```

**Control NAMES, never coordinates.** `test_the_model_names_the_screen_not_the_pixel` already
pins this: a model offered (879,109) when the control was 900px away. The bot resolves each
name against the live parse itself, and a name it cannot find is a refusal.

### The KB key — the dialog's STRUCTURE, not its pixels

`obstruction_consult` caches on a perceptual hash. That is wrong here: the same card with
`1/1,216` instead of `1/3,709` is the same dialog and must hit the same entry. Key on the
TITLE plus the set of control labels — `Trade Goods Info` + `{Min, Max, Cancel, Load, Load
All}` — which is what `a_screen_is_described_once.md` concluded for screens.

### Execution — one control per tick, verified

The plan is a checklist, not a script. Each tick: re-read the dialog, find the next control in
`to_achieve` that has not taken effect, tap it, and let the next tick verify (Principle #9).
`Max` promises the field stops reading `1/N`; `Load` promises the dialog closes. No sub-loop,
and a dialog that changes under us re-derives instead of breaking.

### What stays hardcoded

`game_rules` keeps the last word on spending. The model proposes `to_achieve`; anything that
spends red gems is refused regardless of what it says, and a plan whose controls cannot be
found on screen is refused rather than approximated.

## Verified end to end, 2026-10-10

The template was filled in for the Trade Goods Info card and sent. The answer:

    "to_achieve": ["Max", "Load"]
    "controls":   Max   -> "set the staged sell quantity to the maximum available (3,709)"
                  Load  -> "commits the sale of the staged quantity (GOLD button = confirm)"
                  Cancel-> "dismisses the dialog without selling anything"

It was not told which button was gold; it worked that out from the idioms plus the image.
Both names then resolved against the live parse and both taps landed:

    tap Max   -> the dialog's field went 1/3,709 -> 3,709/3,709
    tap Load  -> the dialog closed, 3,709 staged, Sell shows 1,337,016,611

**One caution the test produced, about OUR side.** The first verification read `4,581/4,924`
and reported NO CHANGE — that is the CARGO BAR at (1854,177), outside the dialog, not the
quantity field at (1286,688) inside it. `Max` had worked; the check was looking at the wrong
number and would have retried a tap that had already succeeded. CLAUDE.md records this exact
"N / M" confusion being found and fixed twice before.

So a promise under Guiding Principle #9 must be **scoped to the dialog**, never matched by
shape across the whole frame. That belongs in the executor, not in each caller.

**AND IT MATTERS WHICH BBOX.** Scoping to `DialogModel.bbox` is not enough — it caught the
Cargo bar a second time. The two detectors disagree about the same card:

    detect_dialog  (element cluster) : (543,  97, 2140, 986)
    detect_overlay (scrim-measured)  : (549, 107, 1855, 984)

The Cargo bar is at x2069-2223: inside the first, outside the second. `detect_dialog` infers
its extent from an x-band around the buttons it recognised, so it overruns the card and takes
in the panel behind; `detect_overlay` measures the pixels the game actually dimmed. **Content
reads scope to the SCRIM bbox.** This is the third time the "N / M" Cargo-bar confusion has
bitten — CLAUDE.md records the first two — and the first time the reason has been measured
rather than patched.

## Implemented 2026-10-10

`DialogModel` now carries `contents` — every label inside the card with its box — and
`consult_prompt(where, goal)` builds the four-slot template. Running the whole loop live
against the Trade Goods Info card:

    PROMPT  3,738 chars, built by DialogModel.consult_prompt()
    PLAN    ['Max', 'Load']
    COSTS   "none (you receive gold, not spend it)"
    result  Cargo 4,581 -> 872, sell total 1,294,797,064 staged

**One bug this found before it could matter.** `contents` was first built from `cluster`, the
x-band used to FIND the card. With only `Cancel` recognised (cx 1091) the band came out
[611,1571] and `Max` at cx 1684 fell outside it — so the prompt could not name the one control
the task needed. Recognising `Load` too would have moved the band to [722,1682] and still
missed by two pixels. The band is not the fix; the card's bbox is.

## Build order

1. **The RGBA fix.** DONE 2026-10-10. One line — `thumb.convert("RGB")` before the JPEG
   encode. This is NOT a per-dialog patch and it is not optional: every ADB screencap is
   RGBA, so the consult raised on EVERY call and the whole learn-what-this-is path was dead.
   Nothing else in this document can work until it is in.
2. **Pass the goal to the consult.** It is in hand at the call site and currently `None`.
   Intent is what distinguishes `Load` from `Cancel`.
3. **The schema and the structural KB key.**
4. **The executor**, one control per tick, promises scoped to the SCRIM bbox.

## Deliberately NOT doing: gold-when-no-positive

An earlier draft listed "run the gold search when no POSITIVE was found" as a fix. **Dropped**
(user, 2026-10-10: *"these look to me to be specific to certain dialogs, and by consulting
Claude API there is no need for that"*), and the reasons are measured, not assumed:

  * It does not prevent a wrong tap. `game_rules.answer_dialog(['Cancel'], ...)` returns
    `None` — "no positive option, leaving it alone". The failure mode is a stall, and a stall
    is what the consult is for.
  * It does not fix the card's extent. Re-running detection with `load` added to the verb
    list gives a byte-identical bbox: `(543,97,2140,986)` either way. The extent comes from
    the title-bar detection, not from the action cluster.
  * Its only remaining value is avoiding one API call.

So it is exactly the per-dialog heuristic this design exists to stop writing. The verb list
stays as it is; dialogs it cannot read are ASKED ABOUT, not patched for.
