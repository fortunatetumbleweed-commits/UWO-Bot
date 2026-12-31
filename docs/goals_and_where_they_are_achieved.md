# Goals, and where they are achieved

**Status: RULE (user, 2026-12-12).** The short form is Guiding Principle #10 in `CLAUDE.md`.

> *"Any activity should be treated like a goal, like buy 200 iron, hire minimum amount of crew,
> invest to reach 2000 etc. And a goal needs to be achieved at a certain building, like market,
> harbor or bureau ... if the bot tapped another building by mistake, it knows it needs to get
> to the bureau, and that means it needs to exit the building to be able to see the building
> list again in the overworld to achieve its goal."*

## The rule

Everything the bot does is a goal with two parts:

| part | says | example |
|---|---|---|
| **the condition** | what must be TRUE when it is done | this port holds 2,000 points, falling by no more than 5% a week |
| **the place** | the only kind of screen where it can be made true | the Bureau |

Neither part says HOW. No goal lists taps, and no goal lists the way there.

Every step asks three questions, from the screen as it is now:

1. **Is the condition met?** Then the goal is done, because the screen says so.
2. **Am I in the place?** Then take ONE action toward the condition.
3. **Not in the place?** Then take ONE transition toward it.

## Why the place is what makes it recover

The way back is worked out from *where I am* and *where the goal is achieved*. It is never
remembered, so it cannot be wrong after a surprise.

The case in the rule: the goal is `Invest(2000)`, and a stray tap has opened the tavern.

| step | on screen | in the Bureau? | the one move |
|---|---|---|---|
| 1 | inside the tavern | no; a building shows no building list | leave the building |
| 2 | the port overworld | no, but the building list is here | enter the Bureau |
| 3 | the Bureau's landing page | yes | open `Invest` |
| 4 | the Invest page | yes | read the points, go on |

**The overworld is the hub.** The building list exists only there, so going from one building to
another is always OUT, then IN. The bot does not need to know that the tavern was a mistake, or
how it got there: a run started in the tavern on purpose takes the same four steps.

An interruption is the same case. A notice, the idle lock or a swallowed tap changes the screen
or leaves it alone; the goal is untouched, and the next step asks the same three questions.

## Goals and their places today

Read off the activities' own `GOALS` and `SERVES`:

| goal | condition | place |
|---|---|---|
| `Hold({"Iron": 200})` | the hold has about 200 Iron | market |
| `TrimHold`, `FreeHold`, `SellHold` | the hold is down to what is kept | market |
| `RecruitCrew` | enough crew to sail (the game knows the minimum) | harbour |
| `Depart` | the fleet is at sea | harbour |
| `Invest(2000)` | the port holds 2,000 points, falling by at most 5% | Bureau |
| `UseCanal("Suez")` | the fleet is at the other end of the canal | Immigration Office |
| `Barter` | the rounds are done | village |
| `AmityAtLeast("Friendly")` | the village's amity is at that grade | village, the Gifting page |
| `FindLowPort` | the nearest port in sight below 1,000 points is known, or there is none | world map |
| `ChooseDestination`, `RemoteCheck` | a course is set; a village has been read | world map |
| `ReadHold` | capacity and cargo are known | anywhere with the ☰: port overworld or sea |
| `EnterFromTheList` | the fleet is inside the village it has just left | at sea, right beside it: the panel's list of places |
| `LookAtGood` | a good's category and price index are known | market |
| `ReadEventSchedule` | the trade events are known | world map |
| `CheckForBoom` | whether a boom is on, and its card, are known | world map |
| `ReadBoomOffer` | the booming good's unit price and sources are known | world map, Trade tab |
| `WaitAshore` | a moment has come | port overworld |
| `EnterBuilding(name)` | standing inside that building | the building itself |

**Some places cannot be reached by walking.** From a village or at sea there is no building list,
and getting one means a voyage. That is a goal of its own, owned by the mission: the dispatcher
refuses rather than sailing the fleet somewhere to find a Bureau.

**Selling the excess is a step toward holding the goods** (user, 2026-12-14: *"just sell
excessives ... wire that at any step if no room"*, *"they are all part of a goal rather than a
strict sequence"*). When the market reports `cargo_full`, the mission answers with `FreeHold`, then
`TrimHold` down to what the plan needs, then the same `Hold` again: `MissionRunner._make_room`. The
market says there is no room; the mission says what may be sold, because only the plan knows what is
excess. It stops when nothing is over the plan, or when the same excess is still aboard after a
trim.

## Where the place is written down

**Once, with the activity that does the work**: its `GOALS` say what it serves and its `SERVES`
say on which screens. Not in the goal as well. Two copies of one fact have drifted here before:
on 2026-08-26 the market's screens were listed in two modules, and the bot tried to enter the
market on every step while standing in it.

What a building is CALLED and which pages belong to it is game knowledge rather than logic. It
lives in `brain/activities/port.py` (`_SCREENS_OF`) for hand-written activities. A learned use
case has no activity class of its own, so its place belongs in its KB file, beside its goal.

**The routing is one rule for every building** (`brain/intents.to_intent`, 2026-12-12). It asks
the registered activities which building serves the goal: on one of its pages, do the work; on
a page of another building, leave; anywhere else, enter. Two pages are never left this way:

- **a building whose name could not be read**, because it may be the right one and leaving the
  market drops the cart;
- **any page of a village**, because leaving puts the fleet at sea. `Recruit Crew` is a page of
  both the village and the harbour, and counts as the village.

**Gap, not yet closed: learned use cases do not record their place.**
`usecases/investment/usecase.json` has the goal and the payment choices but no field saying "the
Bureau". `UseCaseActivity` (`docs/learn_mode.md`) needs it before it can be routed this way.

## Adding something new to do

1. A goal dataclass: the condition, with its numbers. `__str__` reads as the condition.
2. An activity declaring `GOALS`, `SERVES`, `CAN_START` and `LEADS_TO`, whose `work` takes one
   step and returns.
3. Registering it in `brain/run_goal.default_activities`. The routing follows from that; add its
   menu pages to `_SCREENS_OF` so that `EnterBuilding` knows them too.
4. The interruption test: copy `tests/test_investing_is_a_goal.py`, which interrupts the run at
   EVERY step with a wrong building, the overworld, a notice and a swallowed tap, and checks
   that the goal is still reached and nothing is paid for twice.

What is never added is a script with its own loop. A loop that does not return cannot be told
that the world moved under it.

## Related

- `docs/one_loop_task_drives_state.md`: why there is one loop.
- `docs/the_plan_is_a_checklist.md`: a mission as a list of such conditions.
- `docs/activity_capability_registry.md`: the same fact from the other side, what can be done here.
- `docs/an_action_declares_what_it_promises.md`: how the one action is checked.
