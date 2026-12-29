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

## A lesson never closes the activity's own window

A lesson is learned when nobody owns the screen, and somebody may own it the next time. Live
2026-12-16 an invest dialog was left open on the phone while the bot was looking for a port; Claude
closed it and the answer was kept. At Calvi the Bureau then opened that very dialog to pay, and the
lesson closed it three times, until the port was given up with nothing spent.

So where the running activity answers dialogs, it is asked first (`Dispatcher._a_learned_screen`),
also when the screen behind the dialog cannot be named, and the lesson is used only if the activity
says the window is not its own.

## The other way to stop: going round in circles

**Built 2026-12-16**, `brain/stuck.py`, tests `tests/test_going_in_circles_asks_claude.py`. Here
every screen HAS a name. After eight ports an investment run took the bare map for an open port list
(Cagliari's marker stood where the list's X goes), and closing the "list" closed the map, again and
again. User: *"after 3 tries it should ask Claude … both cases it should ask ClaudeAPI to see how to
proceed, and learn how to handle it."*

- **When**: the same step comes out the same for the third time for one goal. Both loops in
  `brain/run_goal.py` ask `StuckWatch.note` after every step. The count of looks at a screen that
  could not be read (`unread_looks`) is left out of the comparison: with it, 1/4, 2/4 and 3/4 were
  three different steps and Claude was never asked.
- **What is asked about is the GOAL** (user, 2026-12-16: *"every screen is accessed with a goal, so
  the goal is the deciding factor, and it is also what should be asked to Claude when it is stuck"*).
  The map alone is opened for a village, a port, a port to invest in or a saved route. Each goal says
  what it is and, in `reached_by`, what reaches it. Which tab is lit is only a means.
- **What Claude sees**: the last steps, and every screen in the circle (up to three) with what the bot
  took it for and what it did there. Every screen, because the step that repeated need not be the one
  at fault: in a replay that showed only the port, Claude blamed a harmless card on it three times.
- **What it may answer**: the actions above, and these. `go_on`: the screen already shows what the
  goal needs, so stop insisting on what was missing; an activity allows that with a `go_on` switch.
  `zoom_in` and `nudge` (user, 2026-12-16: *"when stuck on world map, zoom or swipe slightly is also
  an option"*): things on the map cover each other, so look closer or drag it a little. An activity
  offers them as `MOVES` and does them itself, because zooming changes every distance on the map: the
  search divides by 3.07 while zoomed, and goes back to the normal level before it says "none in sight".
  `read_as`: the bot took this screen for the wrong one. An activity allows that by declaring `READINGS` and keeping `reading` / `read_as`; only
  `WorldMapActivity` does so far. A corrected reading lasts until the goal changes.
- **What is kept**: an answer after which the goal was REACHED, in `memory/knowledge/learned_stuck/`.
  It is used without asking the first time the same step repeats, never on a first go.
- **The end**: three answers that did not help, and the run stops as before.

Replayed on that run's own frames with the old detector, Claude answered *read destination_list as
map_open* and the search went on. The misreading itself is fixed too, so this has not fired live.

**The same day, the tab.** At Málaga the Port tab was lit and a port to invest in was in view, but the
number `800` drawn above the tabs spoiled the reading of them, and the run ended without looking at
the map. Asked about the tab, Claude had nothing to offer. Now `WorldMapActivity` asks first whether
the goal can be worked on from the screen as it is (`_shows_what_is_needed`), and needs the tab only
when it cannot. Replayed with that check switched off too, Claude was asked on the third look and
answered `go_on`, and the bot went on to open a low port.

## The bot's own windows are known by their title

`vision/obstruction_consult.py` asks Claude about a window too, and files the answer under its words.
Amounts are left out of that since 2026-12-16, but the deeds in the invest dialog are renamed every
season (user). So the answer "this is about the goal, leave it to the activity" is also kept under
the window's TITLE, `dialog__title_industry_investment__Invest.json`. Only that answer: it taps
nothing. How to close a window still goes by its words, because every `Notice` has the same title,
and `brain/recovery.py`, which taps what the answer says, never gets one kept by title.

The same goes for the deeds themselves: `invest_dialog.py` knows a row by `1,000,000 will be invested
per page`, not by its name.

## Not done


- `brain/perceive.py::handle_unknown_blocking` is the older learner (Qwen, then Claude, then a
  person). It still serves the loops that do not use the dispatcher, and is off while the dispatcher
  looks. Its records, `interruptors.json`, have another format and were not converted.
- The hand-written phrases in `brain/unexpected_dialog.py` still run. Lessons could replace them.
- Nothing removes a lesson that stops working: it is distrusted for the rest of that run only.

## A dialog that is part of the work

**BUILT 2026-12-29, not met live yet.** Code: `brain/work_dialogs.py`. Lessons:
`memory/knowledge/learned_work/<work>.json`. Tests: `tests/test_a_work_dialog_is_learned.py`.

Everything above gets the bot PAST a screen. A dialog the bot opened itself, to get something done in
it, is learned here instead (user, 2026-12-29: no more code for specific dialogs).

- The **activity** opens it and sets `work_in_hand`: what must come of it, in words and with today's
  numbers, and what it may use up. It names no button.
- **Claude** picks one control per step, by id, and says what pressing it uses up. Anything beyond
  what the work may use, red gems above all, is refused and the dialog is left by Cancel or its X.
- While work is in hand the default answer (the positive button) is off for that dialog. A written
  rule in `brain/game_rules.py` still comes first.
- The activity **judges the outcome** from its own screen. The steps are kept only if the work got
  done, and are repeated without asking the next time. Where the screen is not the learned one,
  Claude is asked again.

The first user is the village: it opens `Bulk Exch.` to negotiate a round when the amity is Friendly
and the round gains more than 2,000 by itself (`NEGOTIATE_ABOVE`, low while this is being tested), and plays plain rounds after a
drop until the amity is back.

**A learned step is repeated without weighing today's numbers.** So a lesson is as safe as the
activity's own rule for when to start.
