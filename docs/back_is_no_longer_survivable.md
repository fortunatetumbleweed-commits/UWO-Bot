# Audit: every `press_back()` in the codebase, 2026-10-10

**Why now.** The game patched between 2026-10-07 and 2026-10-09 (on-screen build
`4.1001.031.334 2610062329` -> `4.1001.041.335 2610081026`; APK `lastUpdateTime` 2026-10-06
22:41). The `Exit Game?` confirmation that used to catch a stray Back **is gone**. Measured
twice on 2026-10-10, on two different screens:

    world map       pid 20476 -> (none) in under 1s, focus NexusLauncherActivity
    port overworld  pid 31360 -> (none) in under 1s, focus NexusLauncherActivity

**FOUR SCREEN KINDS TESTED, FOUR KILLS.** There is no surviving case:

    world map             pid 20476 -> (none) in under 1s
    port overworld        pid 31360 -> (none) in under 1s
    full-screen popup     pid 32198 -> (none) in under 1s   (Monthly Attendance Event)
    chromed sub_menu      pid 21325 -> (none) in under 1s   (sub_menu: purchase)

No dialog. No map close. No panel dismissal. `am_proc_died ... ,900,18` with no `am_crash` —
an orderly background-and-reclaim every time. **BACK IS SIMPLY NOT USABLE ANY MORE.** Not on
a world, not over a popup, not on a chromed screen that carries its own `<`.

A `am_proc_start ... next-top-activity` a few seconds after a kill is NOT the system healing
itself — on 2026-10-10 those were the user relaunching by hand (user: *"some of the cases you
saw it was back that was relaunched by me"*). Nothing brings the game back on its own. A new
pid in the log after a Back means a person intervened.

This cost the Box of Nutmeg run on 10-09: the remote village check had succeeded, the recipe
was saved and a 7-round plan built, and the mission died one intent later closing the map.

## A. Fires on a screen where Back is now FATAL

| site | function | note |
|---|---|---|
| `brain/intents.py:262` | `dispatch` CLOSE_WORLD_MAP | **PROVEN** — this is the one that killed the run |
| `brain/activities/world_map.py:820` | `_close_panel` | Back on the world map to close a Location Info panel |
| `brain/goals/sail_to.py:909` | `_action_select_destination` | comment: *"Press back to close world map"* |
| `actions/village_check.py:1036` | `_learn_sources_on_screen` | closes a Source panel — which sits over the WORLD MAP |
| `tools/learn_village_barter.py:763` | — | same pattern, same screen |
| `tools/village_scroll_report.py:63` | — | *"close the world map"* |
| `brain/recovery.py:1157`, `:1226` | `_recover_to_port_overworld` | destination IS the port overworld; a Back once arrived is fatal |
| `brain/states/port_map.py:183` | `open_port_map` | fires on the port overworld |
| `actions/sail_actions.py:2656` | `open_world_map` | map-adjacent; needs reading |

## B. Fires from WHEREVER THE BOT HAPPENS TO BE — the worst category

These have no state gate, so they reach category A from any tick.

| site | function |
|---|---|
| `brain/nav_step.py:191` | `_execute` — *"one step out of {state}"* |
| `brain/recovery.py:182`, `:209` | `_execute_transition` |
| `actions/screen_exit.py:187` | `exit_current_screen` — the last-resort fallback |
| `brain/perceive.py:1106`, `:1215` | interruptor dismissal |
| `brain/agent.py:569`, `:1035` | `act`, `_random_tap_exploration` |
| `brain/human_escalation.py:345` | `_execute_action` |
| `brain/plan_actions.py:114` | `_handle_press_back` |
| `actions/ui/__init__.py:177` | `ui.back` — the primitive itself |

`screen_exit.py` already refuses Back on `port_overworld` — and **only** there. It does not
guard `world_map` or `sea`, which is the gap this audit is about. `ui.back`'s own docstring
says *"on an overworld or the main menu it can open 'Exit game?'. Know the state before
calling"* — written when the worst case was a dialog.

## C. Fires on a chromed screen — ALSO FATAL (tested 2026-10-10)

`sail_to.py:409` `_action_back_out_of_submenu`, `:573` `_handle_village`, `:726`
`_action_exit_building`; `exploring_port.py:279`, `:296` `exit_building`;
`sail_actions.py:1231` `_tap_depart_button`, `:1376` `_ensure_harbor_top_level`, `:5289`,
`:5334`; `market_actions.py:2252`; `barter_panel.py:148`; `fleet_status.py:114`;
`explore_actions.py:234`; `clear_cloud.py:317`.

**This category was the open question and it is now closed, in the worst direction.** Back on
`sub_menu: purchase` killed the game exactly like the others. These sites are not safe; they
have simply not fired since the patch.

## D. Dead protection

`brain/recovery.py:946` `_tap_dialog_ok` carries *"Exit Game prompt without closing the
game"* — a handler written specifically for a dialog that can no longer appear. It is now
dead code, and the safety it used to provide is gone.

## Recommendation

The per-screen policy this document was originally structured around is **moot**: there is no
screen where Back is safe, so there is nothing to gate on.

1. **`ui.back` refuses, always, and says so.** One change, and every caller in category B
   inherits it. A `force=True` escape hatch is NOT worth having — there is no known case for
   it, and the first caller to pass it will be re-learning today's lesson.
2. **`actions.adb_actions.press_back` stops being importable for ordinary use.** Thirty-five
   call sites bypass `ui.back` today; the gate is worthless while the raw primitive is one
   import away.
3. **Every site becomes the screen's own exit.** Chromed screens carry a `<` beside the title
   ([[chromed-title-is-a-back-button]]); popups and panels carry an X. Both are findable, and
   finding one IS the check that the bot is where it thinks it is.
4. **Delete D**, the Exit-Game-prompt handler, so nobody reads it as live protection.
5. **Where no exit can be found, REFUSE** — report "I cannot leave this screen" and let the
   caller decide. That is strictly better than an action that ends the session.

The deeper point is Guiding Principle #0: we do not control the game. This was a conclusion
that was RIGHT when written and went stale because the game changed underneath it — so the
answer is not "check harder at authoring time", it is "never depend on what Back does".
