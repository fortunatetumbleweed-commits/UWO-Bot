# Strategy by Claude, numbers by code

User, 2027-01-01: *"many of the 6 items you listed are strategies, I am thinking using an LLM for
strategy, so the bot is more intelligent instead of relying on fixed rules."*

## Who does what

- **Code** reads the screen and works out the numbers: minutes left, days of supply, what each
  option earns, what it costs.
- **Claude** chooses between the options, at turning points only: about 10-15 times a run.
- **Code refuses** what may never happen, whatever the answer: red gems, and discarding supplies
  below 5 days.
- No answer in time: today's rules decide, as now. Every choice and what came of it is logged.

Turning points: a full hold at a village; another round or leave; which supplies to load; stop at a
port or sail on; sell now or wait; where to buy what is missing; a tap that failed twice.

## Steps

1. **Recorded moments, no phone.** Done, below.
2. **Advise during a live run** while the rules decide; log both choices. Built, not met live yet.
3. **Let it decide**, starting with the full hold and the time left at a village.

## Step 2: what is asked in a run

`run_barter.py` turns it on for every real run (not `--dry-run`). The run never waits for an answer.

| Decision | When | The rules' way |
|---|---|---|
| `full hold` | goods wait and the hold is full | `actions/overflow_dialog.py` |
| `another round` | two rounds or fewer fit before the fleet must leave for the bazaar | leave when none fits |
| `event or market` | ashore at the port of the bazaar sale | the market, the schedule, the market again |
| `sell or schedule` | the Sell page shows the price index | the schedule first |

`brain/strategy_questions.py` works out the numbers, `brain/strategy_advice.py` asks and keeps the
rows in `data/training/strategy/decisions.jsonl`: the question, both choices, Claude's reason, and what
came of the rules' choice. In the log: `grep '\[strategy\]'`; the run's last such line counts how often
the two agreed.

## Step 1: 20 moments

`data/reference/strategy_moments.json`, asked by `python -m tools.strategy_test`. 14 come from runs
(a few with rounded or estimated numbers, as their `when` says) and 6 check rules and limits. Claude
(`claude-opus-5-6`) does not see what the bot did or which answer counts as best.

| | Claude | the bot |
|---|---|---|
| 13 moments of runs, costs worked out, 3 times each | 39 of 39 (low effort), 39 of 39 (medium) | 2 of 13 |
| all 19 judged moments, only what the screens showed, 5 times each (`--bare`) | 95 of 95 | 8 of 19 |

An answer takes 4 s, the slowest 11 s, and costs about 1 cent. Low effort is enough.

**The local Qwen, same questions** (18 judged moments without a picture, 3 times each; picking blindly
gives about 23 of 54):

| | costs worked out | only the screens | an answer |
|---|---|---|---|
| Qwen2.5 7B | 25 of 54 | 23 of 54 | 7 s |
| Qwen2.5 1.5B, the one the bot uses | 20 of 54 | 18 of 54 | 1.5 s |

Both paid the red gems every time and mostly discarded supplies below 5 days, with both limits stated
in the question. So Qwen does not decide strategy, and is not the fallback either: without an answer
from Claude, the rules decide.

**What this does not show.**

- The moments were picked because the bot had gone wrong there: 2 of 13 is not how often it is wrong.
- The options and facts were written afterwards, knowing the answer. Most of the bot's mistakes were an
  option nobody had given it ("all the spare water AND food"). So the work of step 2 is making code
  offer the right options and the right numbers.
- "Best" is the user's word where there is one, else a judgement.

**The one it was not sure of**: one more round with the bazaar closing. With the same numbers it left
twice and stayed three times. Where a close call hangs on the clock, code should state the
margin it wants to keep instead of leaving it to the answer.

**A misread number**: it noticed each time that Wine 158 cannot follow 1,351 less 193. It could only because the
reading before was among the facts, so those belong in every question.
