# An action declares what it promises, and the next tick holds it to that

**Status: PROPOSED (2026-10-07).** Written after a `Back` meant to close a dialog took the
game off-screen to the Android home, and the loop — which re-perceives every tick — reported
`cannot read what this port holds`.

## 1. Re-perceiving is not verifying

This is the whole point, and it is easy to miss because the bot already does the first one.

The dispatcher perceives at the top of every tick. Nothing is assumed, nothing is carried.
By Guiding Principle #2 a primitive that acts does not report whether it worked — it taps and
returns, and the next perceive says what happened.

**But "the next perceive says what happened" is only true if someone asks the question.**
Live 2026-10-07 the invest leg pressed Back to close a dialog. The next tick perceived
faithfully and correctly: no modal, no readable panel. It concluded `cannot read what this
port holds` and stopped. That sentence is TRUE and it is about the wrong thing. The dialog was
not closed; the game was not running; the phone was showing a launcher.

Nothing was wrong with the perception. What was missing was a COMPARISON — the action had
promised something, and no one checked.

## 2. What the dispatcher has today, and why it is not this

| mechanism | question it answers | what it cannot see |
|---|---|---|
| `_in_flight` | have I already sent this intent on this screen? | whether the intent did what it meant to |
| the stall guard (3 identical steps) | am I repeating myself? | a step that changes the world WRONGLY — it never repeats, so it never stalls |
| `CAN_START` | may this activity begin this goal here? | anything after the action |
| `brain/verify.py` | light: did the screen change? heavy: is the goal met? | — it is wired only into `plan_loop` / `plan_runtime`, the DEPRECATED planner path |

Both live mechanisms are NEGATIVE: they detect *nothing changed*. The Back changed a great
deal, so both were silent. A failure that moves the world is invisible to a repeat-detector.

## 3. The shape

Context → Intent → Action, as today, with one addition: **the action is chosen together with
the observable condition it promises to produce.**

    Step(action=CLOSE_DIALOG,
         promises=lambda obs: not obs.modal and obs.in_game)

The next tick evaluates `promises` against the fresh observation, before deciding anything
else. Four outcomes, and they are not interchangeable:

| verdict | what was seen | what to do |
|---|---|---|
| `LANDED` | the promise holds | carry on; decide the next action |
| `NO_CHANGE` | same context, promise unmet | the tap was swallowed — repeat, BOUNDED |
| `ELSEWHERE` | a different context we can name | not a failure. Re-decide from where we are |
| `LOST` | a context nobody expected, or outside the game | escalate; never repeat |

The distinction that matters most is `NO_CHANGE` vs `LOST`. A swallowed tap wants the same
action again — this game drops roughly one tap in twenty-five. A `LOST` wants the opposite:
repeating a Back that left the game presses Back on a launcher. **Today's failure is exactly
a `LOST` being handled as if it were nothing at all.**

## 4. Who declares and who checks

Split along the lines Guiding Principle #1 already draws.

  * **The ACTIVITY declares the promise.** Only it knows what the control means — that this X
    closes this card, that this tab switch is a tab switch and not a transition.
  * **The DISPATCHER checks it**, because it owns the observation and already has a fresh one.
    It never decides what the promise MEANS; it compares and reports a verdict.
  * **The ACTION still does not report.** It taps and returns (#2). Nothing about this gives a
    primitive a success value — the promise is declared by the caller, evaluated by the tick.

## 5. The promise must be the SMALLEST observable change, not the goal

The trap this project has already fallen into once, written down under *the boundary is the
screen*: `select_world_map_tab` waiting for the tab to light is right, `open_world_map`
waiting for a new screen is wrong.

So a promise names the nearest thing the action itself produces:

    tap the Bronze field       ->  the keypad is up            NOT  the amount is 96
    type 96 and confirm        ->  the Bronze row reads 96     NOT  the commit succeeded
    tap the commit             ->  the dialog's total changed   NOT  the port holds 2,000

The last one is the sharp case. *The port holds 2,000* is the GOAL, and a goal is checked by
the goal's own condition (#8), on a later tick, from a screen where it is READABLE. Making it
the commit's promise would fail every time, because the panel that reports it is covered by
the very dialog the commit was made in.

## 6. An action with no promise is a defect

Not an error — a defect, logged, the same shape as an undispatched work order. If nothing can
be named that the action should produce, either the action is not understood well enough to
take, or the promise is really the goal's condition and belongs there.

This is what keeps the mechanism from decaying into a field everybody fills with `True`.

## 7. The mirror: preconditions

Postconditions are what this note is about, but the same failure has a front half. Live
2026-10-06 a probe tapped a gold `Invest` on the belief that it stood on the sub-menu, while
a dialog was open over it, and committed 50,000 ducats. No promise was broken; the action was
chosen for a world that was not there.

`CAN_START` already does this at the GOAL level. The action level has nothing, and the cheap
version is the same observation the promise is checked against: an action names the context it
is for, and the dispatcher refuses it in any other.

## 8. Relation to what exists

  * `docs/perceive_act_verify_substrate.md` (2026-08-19) states this principle for the ACT
    layer — primitives declaring post-conditions. It was never built. This note moves it to
    the dispatcher layer, where the observation already lives and where the loop already is,
    which is why it can be small.
  * `brain/verify.py` is the same idea in the deprecated planner. Its `light_check` /
    `heavy_check` split maps onto §5 here: light is the promise, heavy is the goal condition.
    It should be read before writing a new one.
  * `docs/a_screen_is_described_once.md` carries the three-way version of §3's table; this
    adds `LOST`, which is the case that bit.
