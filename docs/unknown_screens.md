# Screens nobody taught the bot

**BUILT and run live 2026-12-15.** Code: `brain/unknown_screens.py`, called from
`Dispatcher.step`. Lessons: `memory/knowledge/learned_screens/<name>.json`, one per kind of screen.
Tests: `tests/test_an_unknown_screen_is_learned.py`.

## Why

An investment run reached Edinburgh, closed the daily news and an event window, and ended on the
store offer underneath: *"a confirmation dialog nobody will answer"*. The bot was not stuck. It had
the popup in its hands and no rule for it. User: *"treat it as a unrecognized state, and ask Claude
API to evaluate the screen and what to do, and learn it … the goal right now is to get to the
overworld."*

## When it is used

| Where in the step | What is asked |
|---|---|
| after perceiving, and again after a known obstruction is cleared | `known`: is this a screen we were taught? No call to Claude |
| a dialog no activity and no game rule will answer | `ask` |
| the second look running at a state of `unknown` | `ask` |

The check comes again after a clearance because popups stack, which is how the store offer was
missed. The order in hand is never touched: the popup costs steps, not the order.

## What Claude decides, and what it does not

Claude gets the picture, the lines of text with ids, and the controls found with ids. It answers
with a **name** for this kind of screen, a **signature** (2 to 4 of the lines, fixed wording only),
an **action** (`tap_control`, `tap_outside`, `wait`, `leave_alone`), and whether the screen is part
of the work in hand. If it is, nothing is done here.

- It picks a control by id. It never gives a coordinate.
- `_may_tap` has the last word: nothing labelled purchase, confirm, receive, use and so on, and no
  gold button except a plain OK, Close, Cancel and the like.
- The control is stored as its distance from each signature line, and looked for among the detected
  controls near that place, so a card drawn elsewhere is still found. One signature line may be
  hidden when there are three or more.

## When a lesson is kept

Not on the tap. The next step looks again: the signature has to be gone AND the bot has to be on a
state it can name. The second half matters, because the launcher after a crash does not show the
popup either. A tap that changed nothing is repeated once, then Claude is asked again and told what
did not work. After three answers the screen is reported, as before.

If Claude cannot be reached the run ends as it used to, and a refused API key is named in the log.

## What happened live

`limited_time_pack_offer_popup`: asked once at Edinburgh and closed on the first answer, then
recognised and closed twice with no call to Claude, the second time at Bergen in a new run. An
almost identical lesson, learned offline from the recorded popup, matched none of 120 ordinary
frames sampled from the traces.

## Not done

- `brain/perceive.py::handle_unknown_blocking` is the older learner (Qwen, then Claude, then a
  person). It still serves the loops that do not use the dispatcher, and is off while the dispatcher
  looks. Its records, `interruptors.json`, have another format and were not converted.
- The hand-written phrases in `brain/unexpected_dialog.py` still run. Lessons could replace them.
- Nothing removes a lesson that stops working: it is distrusted for the rest of that run only.
