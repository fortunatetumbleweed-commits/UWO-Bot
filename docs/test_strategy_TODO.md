# Test suite: what to run when, and how to make it more targeted

**Status:** the rule for what to run is DECIDED (user, 2026-12-12) and lives in `CLAUDE.md` →
*Scoped test runs*. Making the tests themselves more targeted (§3) is future work, not started.
First written 2026-08-28; §1-§3 rewritten 2026-12-12 with new measurements.

## 1. What the suite covers, and where the time goes

6,053 tests, 15.5 minutes, run one at a time (2026-12-12).

| area (`tests/groups.py`) | tests | files | covers |
|---|---|---|---|
| business | 3,429 | 317 | market, harbour, villages, barter, missions, dialogs, investment |
| both, or neither | 2,094 | 177 | shared screen reading, general code; 527 are two hygiene sweeps (imports resolve, nothing defined twice) |
| navigation | 530 | 41 | mini-map, steering, speed, shoreline |

**The time is not spread like the tests.** The two heavy files were timed in full. The next two
rows are scaled up from samples (14 of 64 files, 80 of 470), so they are rough:

| tests | time | why |
|---|---|---|
| `test_tactical_scenarios.py`, its 7 slowest | 4.4 min | each replays a recorded voyage through the real `AiNavPipeline`, 20-78s each |
| `functional/test_stages.py` | about 1 min | real screenshots through the vision models |
| 64 other files that read real frames | about 4 min (estimated) | one OmniParser read costs seconds, so 2-8s a test is common |
| 470 files of plain logic | about 3 min (estimated) | over 5,000 tests, nearly all well under a second |
| not traced | about 3 min | probably slow tests the samples missed |

For scale: the 98 tests chosen for a routing change took 7 seconds. They check decisions with the
screen readings faked.

**What each kind can and cannot catch:**

- **Plain logic tests** catch a wrong DECISION. They cannot catch a misread screen, because the
  reading is faked.
- **Screenshot tests** catch a wrong READING. They are needed when a reader changes and tell us
  nothing when only a decision does.
- **The voyage replays** say nothing about a business change, and are over a quarter of the run.

## 2. What to run today

`CLAUDE.md` is the authority. In short: the changed module's own tests; when something shared
changed, ONE other activity as well; the full suite only when the user asks.

The question for choosing is not "how risky does this feel?" but **"could a module I did not
edit behave differently now?"** Changing `MarketActivity` cannot alter the village. Changing the
registry's shape alters everything that reads it: one `AshoreActivity` registration once silently
overwrote `VillageActivity`. A second activity is there to catch that.

When a screen READER changed, include that screen's screenshot tests.

## 3. Making the tests more targeted: future work

Today the files are picked by hand, and a wrong pick is silent. In order of value for effort:

1. **Mark the slow tests.** `pytest.ini` has no `slow` marker. Put one on the voyage replays and
   anything over about 5s, and leave them out by default. Removes the biggest cost at once. The
   marked ones must still be easy to ask for, or they stop being run at all.
2. **Find the 3 untraced minutes.** The next time the full suite runs, add `--durations=50` and
   put the result here.
3. **Choose the files from the diff.** A small tool: changed modules in, test files out, plus the
   one other activity when a shared module changed. `tests/groups.py` already reads each test
   file's imports, so it can answer "which tests name this module?". Two things to get right: a
   module everybody imports must not select everything, and the tool should print WHY each file
   was chosen.
4. **One smoke test per activity.** "The one other activity" needs an obvious short file to run:
   the goal reached end to end against a pretend screen, interrupted at every step.
   `tests/test_investing_is_a_goal.py` is the model; `test_the_market_loop_end_to_end.py` is the
   nearest the market has. Harbour, village and world map need one each.
5. **Pair each reader with its frames.** So that changing a reader selects its screenshot tests,
   and nothing else does.
6. **Read a frame once.** Many screenshot tests parse the same saved frame again. Keeping the
   parse per frame and per model version would help, as long as tests OF the parser skip it.
7. **Run in parallel.** The machine has 8 cores and the suite uses one. The vision models are the
   obstacle, since each process loads its own copy, so start with the plain logic tests. In
   August, 41 pytest processes at once starved each other; keep the number bounded.

**How to tell it worked:** a change to one activity verifies in under 30 seconds, a change to the
dispatcher in under a minute, and a live failure that a skipped test would have caught is written
down here. That last one is the real cost of running less, so it has to be visible.

## 4. Retire or rewrite — candidates seen 2026-08-28

Several tests were found asserting contracts that no longer exist. Each was rewritten rather
than deleted, but they suggest a systematic pass is overdue:

- **Tests pinning behaviour that was the bug.**
  `test_blocked_perception_is_not_a_wrong_place` asserted "the recovery must survive for the
  case it exists for" — protecting the navigation that sailed the fleet home mid-voyage.
- **Two files asserting one rule through different literals.**
  The world-map tab guard was pinned in two places; when the call sites moved to
  `require_world_map_tab`, one file broke and the other passed. Consolidated, but the shape
  recurs.
- **Stubs that agree with a mistake.**
  `classify()` read `good`/`out` (from the LOG's formatting) instead of `selected_good`/
  `output_quantity`, and every stub used the same wrong names, so 27 tests agreed with the
  bug. The fix — assert against the real dataclass, not a stub — should be applied wherever
  a stub stands in for a typed object.
- **Tests for deleted machinery.** `run_barter_phase`, `_await_route_arrival` and
  `run_phase_fn` are gone or dead; their coverage moved, and the leftovers should follow.

## 5. What "obsolete" means here, concretely

A test earns removal when the behaviour it protects no longer exists AND nothing else
asserts the rule behind it. A test earns REWRITING when the rule survives but the mechanism
changed — which was every case today. Deleting those would have lost the reason, and the
reasons are most of what these tests carry: nearly every one names the live incident it came
from.


## Future enhancement: the `barter_mission_live` façade (deferred 2026-08-28)

`brain/barter_mission_live.py` is a task module that still reaches the UI — 8 UI imports, 6
perception calls, 5 `run_goal` calls. Two otherwise-clean modules, `brain/barter_command.py`
and `brain/barter_task.py`, reach the UI THROUGH it. That is how `barter_command` came to
measure 0 UI imports while using the entire barter panel: a guard that looks one hop is
defeated by a façade.

**Deferred on purpose** (user: "lets mark this barter_mission_live facade as future
enhancement, and log all the calls and see if they cause issues"). The market work is the
bulk of it and is out of scope for now.

**Held in place, not merely noted:**

- `tests/test_the_layering_is_enforced.py::KNOWN_SECOND_HOP` declares who reaches through it,
  so the set cannot grow.
- `FACADES` records its UI-import count, so that cannot grow either.
- Every call through it logs `[facade] <fn> <- <caller>`.

**How to decide when to do it.** After a live run:

```bash
python tools/facade_calls.py <logfile>
```

A quiet report is evidence the deferral is safe. A noisy one names the first thing to move,
and the CALLERS matter more than the counts — a function called only from inside the façade
is internal plumbing, while one called from `barter_command` or `barter_task` is a clean
module reaching the UI through it.

**What is left, and who owns each piece when it moves:**

| still in the façade | owner when it moves |
|---|---|
| `current_position`, `_current_port` | the dispatcher already perceives this |
| `_at_a_market_port`, `supply_verify` | the same question again |
| `gather`, `sell`, `sell_surplus`, `barter` | market work orders |
| `_enter_market_at`, `_exit_market_to_overworld` | transitions the dispatcher should route |

**Known dead code inside it:** `_await_route_arrival` has had no callers since 2026-08-28 and
is marked "delete on the next pass".
