# Training the bot's eyes: numbers, screens, elements (PLAN, 2026-12-30, started)

Three pieces of work the user picked: read numbers, recognise screens, find buttons and cards. One lead
session and at most two agents at a time.

## What there is
* 57,822 recorded frames in about 600 runs (135 GB, gitignored, in the main checkout and the worktree
  that ran the bot). Beside 32,622 of them is what OmniParser saw. `tools/frame_index.py` lists them.
* About 760 goods cards labelled by Claude, some wrongly (`name_corrections.json`).
* `tools/train_family_classifier.py` and `tools/finetune_family_classifier.py`, with a
  5-class model (it cannot say "lock screen"). **It was retrained on 2026-12-29** on 2,184 pictures, after the map over Arabia was
  taken for a port 17 times, and tested on whole runs held back.
* One Mac (M1, 16 GB) and one phone, both also needed by the bot.

## Rules for everybody
1. **One owner per file** (table below). Nobody else edits it; a change needed elsewhere is asked of the lead.
2. **Before writing code** each agent sends the lead its file list, its first step and its test for done.
   The lead checks them against the other agent's and answers. No answer, no start.
3. **Only the lead** uses the phone, edits shared code (`perceive.py`, `dispatcher.py`, `omniparser.py`,
   the activities), merges, and spends the user's attention.
4. **One training job at a time, and none while the bot runs**: they share the same chip and memory.
5. **Frames are read where they are**, never copied or changed. Each agent has its own worktree and branch.
6. **Test runs are held out by run, not by frame.** Neighbouring frames are nearly the same picture, so
   splitting by frame makes any model look good.
7. **A model is compared with what the bot does today on the same held-out frames.** It must win there,
   then run beside the old reader on live runs with only its disagreements logged, then replace it.
8. **Unsure is an answer.** Below its confidence floor a model says nothing and today's path decides.
9. No rule for one specific dialog, no fixed positions, no edits to what the bot has learned.

## Step 0: the common ground (lead)
* `tools/frame_index.py` (done): `rows()` gives every frame in order, with its run, action and whether
  its elements are saved. `held_back(run)` keeps one run in five for testing, 9,960 frames, by the same
  rule the classifier already used. Nobody trains on those or changes the rule.
* A check set the user looks over: about 300 numbers, 200 screens, 100 full screens with boxes.

## The three pieces
| | A. Screens | B. Numbers | C. Elements |
|---|---|---|---|
| Aim | which kind of screen this is; the map is never called a port | amounts, prices, stock, days | tiles, tabs, buttons and dialogs with true edges |
| Owns | `vision/family_classifier.py`, the two family training tools, their tests | new `vision/number_reader.py`, `tools/train_number_reader.py`, their tests | new `vision/element_detector.py`, `tools/train_element_detector.py`, their tests |
| Labels | the step after: a tap that led where that screen leads proves the screen. Claude for what is left | digits drawn in the game's own font on its own backgrounds, plus real crops proven by a second source (result dialog, sums, capacity) | OmniParser and the existing detectors where they agree; Claude where they do not |
| Watch for | rare screens; labels made by today's model repeat its mistakes, so they are not proof | lost first digit (146 read 46), extra digit (166 read 1166), dots for commas | a box cut short, a banner taken for a button |
| Done when | fewer mistakes than today overall, no map/port mix-up on held-out runs, still about 50 ms | fewer wrong numbers than today, and wrong-but-sure close to none | edges and kinds better than OmniParser on tiles and buttons, well under its 2.6 s |
| Size | small: the tools exist | medium | large: labels are the work |

A starts by measuring, because the retraining has just been done: how often is today's model wrong on
held-back runs, and on which screens? It trains only if there is something left worth fixing.

**A is finished (2026-12-30).** The new model is in use, by the user's choice: on 83 held-back runs 15
frames wrong against 278, the harbour 0 of 16 against 10. It misses the condition set for ports: sunlit
Tripoli reads as a map at 0.71, just over the 0.7 `perceive` trusts, though the whole check still answers
the same as before. Watch sunlit ports. To go back, copy `family_classifier_2026-12-29.pt` over
`family_classifier.pt` in `data/models`.

**A third round is in use since the evening of 2026-12-30.** The user corrected a label: the "City" and
"Sailing" loading screens are transient, not a port. On the held-back runs: City loading 0 of 55 wrong
(51 before), arrival card 2 of 12 (12), port 0 of 956 (1), village 10 of 560 (9), and Tripoli a port
at 0.95. The second round is kept as `family_classifier_2026-12-30.pt`. Watch arrival cards.

**B reads beside the old readers since then**: Purchase and Sell pages, the overflow card, the days at
sea, the menu's water and food. It decides nothing; the log says `[numbers]` wherever the two differ,
and how often they agreed before. On the cookie run's frames they differed on Chamomile's red 277,
read as 211 today, and on the output's tile, where today's 323 has lost a digit in front.

C first measures the plain-rules tile finder recommended in `docs/game_element_detection.md`. If that is
good enough for the market, the trained detector is only built for what is left.

B does not wait for C: the saved elements already say where the numbers are.

## Order
1. Lead: step 0. The user looks over the check set.
2. Agents A and B in parallel. Labels and code while the bot runs; training between runs, A first.
3. Lead: A, then B, beside the old readers on live runs, then in place of them.
4. Agent C starts when A is finished: labels, plain rules, then training if still wanted.
5. Lead: C beside OmniParser, one page at a time, the market first.

The lead stops a piece that has not beaten today's reader after two rounds of training, and says so.
