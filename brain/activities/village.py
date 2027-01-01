"""The village: barter until the village will not.

`brain.barter_mission_live.barter` is 241 lines and is BOTH the goal and the procedure — it
opens the panel, picks the tile, taps Exchange, confirms the dialog, clears overflow, counts
rounds, and decides whether to sail. Nearly every bug of 2026-08-26 lived in it.

THE GOAL CARRIES NO NUMBER. `Barter("Birch Tree", "Svear Village")` is the whole of it. The
pre-sail plan's round count was an estimate formed from a remote check hours old by the time
the fleet arrived, and it was systematically too small — it priced each round at its peak
footprint while a round actually FREES space (2026-08-23: 648 units of materials left, 497 of
product arrived, a net -151, so a plan of 1 against materials that funded 3). The panel is
ground truth and the panel bounds the loop.

WHAT COMES BACK IS TASK VOCABULARY: how many rounds, what the amity did, what materials are
left, and WHY IT STOPPED. `stopped_because` is the load-bearing field — "the village refused",
"the materials ran out" and "the good is not on offer today" are three different situations,
and none of them is a failure.

The loop here is allowed by the rule: it drives to a measurable target and terminates. "Until
the village refuses" is measurable — the Exchange button goes grey, and the game's answer
outranks any arithmetic in BOTH directions (grey means done even if the maths says another
round is fundable; live means continue even if the maths says it is not).

This activity never sails, never leaves the village, and never decides where to go next.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Optional

from loguru import logger

from brain import owned_state
from brain import village_context as _ctx
from brain.village_context import (BARTER_PANEL_BLOCKED, BARTER_PANEL_NO_GOOD,
                                   BARTER_PANEL_READY, VILLAGE_TOP_MENU)
from brain.activities.sea import ArriveAshore
from brain.dispatcher import ActivityResult, BLOCKED, FINISHED, UNREAD, UNRECOGNISED, WORKING
from memory.barter_kb import AMITY_GRADES, amity_at_least


# A safety stop, not a plan. Nothing should reach it — the panel stops the loop long before
# — and if anything ever does, that is a bug worth seeing rather than an all-night session.
_MAX_ROUNDS = 20


@dataclass(frozen=True)
class ReadBarterPanel:
    """What does this village's panel say about `good`, without committing anything?

    ENTRY BY PERCEPTION. Standing in the village, the ratio can be read off the panel — the
    remote check exists for a village the fleet has NOT sailed to, and using it here would
    mean opening the world map, which a village has no control for. So the bot would have to
    leave the very place it needs to be (live 2026-08-23).

    It reuses the Barter handlers exactly — open the submenu, select the good, read back —
    and differs only in the ENDING: it reports the panel instead of tapping Exchange.
    """
    good: str
    village: str = ""

    def __str__(self) -> str:
        return f"read the barter panel for {self.good!r}"


@dataclass(frozen=True)
class Barter:
    """Barter `good` here until the village will not. No quantity: see the module docstring."""
    good: str
    village: str = ""
    # A mission over two days (user, 2026-12-29; `brain.two_day_barter`). The rounds of the day after
    # this one, whose materials are aboard and not to be dumped, and a `time.time()` stamp: no round
    # that would end after it is begun.
    rounds_later: int = 0
    leave_by: Optional[float] = None
    supply_days: Optional[float] = None      # the days of supply the mission carries, when it says
    # A stage of a longer barter (`brain.barter_chain`): the rounds the later stages have use for, and
    # the goods aboard for them, which no overflow may throw away.
    most_rounds: Optional[int] = None
    # After those, one on what is left of the materials, which the game offers as a smaller round (user,
    # 2027-01-01: at Amis 11, 22 and 22 left would have made 124 muntjac more).
    leftovers: bool = False
    keep: tuple = ()
    # The amity grade the good takes. Below it the barter hands back, for gifts
    # (`brain.barter_at_a_grade`), and no round is negotiated, since that costs amity.
    needs_grade: Optional[str] = None

    def __str__(self) -> str:
        return f"barter {self.good}" + (f" at {self.village}" if self.village else "")


@dataclass(frozen=True)
class WaitInVillage:
    """Stay in the village until a moment, a `time.time()` stamp. Supplies do not go down here."""
    until: float
    why: str = ""

    def __str__(self) -> str:
        return f"wait in the village for {self.why or 'the time to come'}"


# SEVEN, not eight. The strip draws eight slots, but the last is only reachable by PAYING for
# it (user, 2026-08-31), so seven is the ceiling for a day we actually play. More taps than
# that is a loop, not a barter — and this is only a loop guard: what decides whether there is
# another round is the Exchange button, which the game greys when there is not.
_MAX_DAILY_ROUNDS = 7
# Negotiating costs amity, so a round is negotiated only when it gains more than this by itself
# (user, 2026-12-29). What it costs is different every time — a try that wins costs less than one that
# fails — so this is not the cost: a round that turns out to lower the amity is won back by plain ones.
NEGOTIATE_ABOVE = 5_000
# The lowest amity ever read as Friendly is 91,472, the highest as Trusting 84,307 (December 2026).
_SURELY_FRIENDLY = 91_500
# Panel to panel, December 2026: a plain round took 40 s (105 of them, nine in ten within 46), a
# negotiated one 61 s (5 of them, and 111 for the one that was still being learned).
PLAIN_ROUND_S = 46
NEGOTIATED_ROUND_S = 65
_CLOSE_CALL = 2                 # rounds still in time at which "another one, or leave?" is a question


class VillageActivity:
    """Barter. Nothing else."""

    name = "village"

    SERVES = ("village", "sub_menu:barter")

    # A village is chromed — a back arrow, no ☰, NO GLOBE. Leaving is all it starts.
    CAN_START = ("EXIT_BUILDING",)

    # You leave a village to the SEA. There is no overworld under it.
    LEADS_TO = {"EXIT_BUILDING": "sea"}

    # WHICH ORDERS IT SERVES. Declaring none does not mean "none" — the dispatcher reads an
    # activity with no GOALS as a state-CLEARING one, "in the way of every goal and must run
    # whatever the order is". So this absorbed EVERY goal at a village and answered BLOCKED
    # to the ones it cannot do, which is the same failure its own comment below names and the
    # reason this list is declared explicitly. Found when `ClearOfTheVillage` was
    # swallowed here instead of being routed to a Back.
    #
    # `ArriveAshore` JOINED THIS LIST when `AshoreActivity` was split into `PortActivity`
    # (2026-09-11). A village is a screen a voyage can END at, and the activity that owns a
    # screen is the one that says you have arrived on it — the same rule the port now states
    # once instead of a second activity serving both worlds at once.
    GOALS: tuple = (Barter, ReadBarterPanel, ArriveAshore, WaitInVillage)

    # The screens this activity owns while it is running — its intent filter on SCREENS, the
    # way SERVES filters on states and GOALS on orders. Anything else is a MISS and an exit.
    CONTEXT_STATES = _ctx.CONTEXT_STATES

    # NOTE: `run_phase_fn` is GONE. It injected the flow sub-loop, and leaving it accepted
    # but unused would let a caller pass a stub that silently never runs — which is how four
    # test files kept asserting a contract the activity no longer had.
    _tick_frame = None
    _tick_panel = None          # the panel as read THIS tick — see `_panel`
    _tick_reading = None        # the RAW reading behind it, same tick

    def __init__(self, *, open_panel_fn=None, select_fn=None, read_panel_fn=None,
                 commit_fn=None, jettison_fn=None,
                 exchange_live_fn=None, recipe_fn=None, overflow_fn=None,
                 saw_fn=None, context_fn=None, open_rounds_fn=None) -> None:
        self._open_panel = open_panel_fn
        self._select = select_fn
        self._read_panel = read_panel_fn
        self._commit = commit_fn
        self._jettison = jettison_fn
        self._exchange_live = exchange_live_fn
        self._recipe = recipe_fn
        # Injectable because the defaults CAPTURE THE SCREEN. Left un-injected, a unit test
        # reaches for the device (tests/conftest blocks ADB, so it does not steer the ship —
        # it just spends a minute failing to). A slow test is evidence, not an annoyance:
        # 18 tests went 0.2s -> 66s the moment `_what_it_saw` was added un-injected.
        self._overflow = overflow_fn
        self._saw = saw_fn
        self._context_fn = context_fn
        self._open_rounds = open_rounds_fn
        # Rounds committed in THIS activity's lifetime. Not a plan and not a bound — the
        # panel is the bound. It exists only so the report can say how many happened.
        self._committed = 0
        self._taps = 0
        self._last_after = None
        # HOW MANY ROUNDS THE PANEL FUNDED, read just before the exchange that may raise an
        # overflow card. Carried for the same reason `_last_after` is: the card COVERS the
        # panel, so the reading cannot be taken on the tick that needs it.
        self._funded_rounds = None
        self._a_full_round = 0          # the most a round made here, in units
        # HOW MANY ROUNDS THE DAY ALLOWS AFTER THIS ONE, WHAT THEY CANNOT USE, and what a
        # reduced round would still make. All read on the same tick.
        self._rounds_after = None
        self._spare = []
        self._next_round_makes = 0
        # The goal's own two-day fields, and the rounds there is still time for (None: no hurry).
        self._rounds_later, self._leave_by, self._in_time = 0, None, None
        # What was asked about the next round, and the materials as read then.
        self._asked_at_tap, self._materials_before = None, []
        self._goal_key = None
        self._selects = 0
        self._forget_the_negotiating()
        # The game's own "daily Trade Count is spent" Notice, heard by `on_dialog` on one
        # tick and acted on by the next. It holds the GOAL it was heard for, not a bare
        # flag: `on_dialog` runs before `work` has registered the goal, so a bool would be
        # set on one tick and cleared by the key check on the very next. What it means is
        # "this barter is over", and a fact belongs to what it is about (Guiding Principle
        # #4) — so it is stored that way and expires when the goal does.
        self._day_spent_for = None

    # ── the one entry point: classify in context, take ONE action ────────────
    def work(self, goal: Any, state: Any) -> ActivityResult:
        """One action per call. The context says which; the dispatcher calls again.

        This replaced `_barter -> _loop -> run_barter_phase`, a `for _ in range(20)` that
        committed round after round without ever handing back. Nothing tells this bot that
        the world moved (Guiding Principle #0), so a loop that does not return cannot be
        told it is wrong — and on 2026-08-27 that loop kept tapping Exchange after the game
        had CLOSED the barter submenu, concluded "the panel must be stale", and crashed.

        Rounds are not counted here. The panel is the bound and the task runner owns the
        sequence; this call does one thing and says whether the goal is done.
        """
        # THE TICK'S FRAME. The handlers below are called with (self, goal) and never see
        # `state`, so without this each one captured a fresh screen — several captures inside
        # one tick, every one a DIFFERENT screen from the one that routed us here. It belongs
        # to the tick, the way `_goal_key` belongs to the goal.
        self._tick_frame = getattr(state, "frame", None)
        self._tick_panel = self._tick_reading = None    # a new tick, a new panel

        where = getattr(state, "state", None) or getattr(state, "location", None)
        if where is not None and where not in self.SERVES:
            return ActivityResult(UNRECOGNISED, {"state": where},
                                  detail=f"not in a village ({where!r})")
        # ARRIVAL IS AN OBSERVATION, and it is answered before anything is read. Being on
        # this screen IS the answer, so there is no panel to open and no round to weigh —
        # and `voyage_runner` reads the port out of `observed` to record where the voyage
        # ended. Handled ahead of the barter work for the same reason `SeaActivity` answers
        # a `ReadHold` first: the goal decides which question this tick is.
        if isinstance(goal, ArriveAshore):
            return ActivityResult(FINISHED, {"port": getattr(state, "port", None),
                                             "state": where},
                                  detail=f"ashore at {getattr(state, 'port', None) or where}")

        if isinstance(goal, WaitInVillage):
            from brain.activities.port import wait_until
            return wait_until(goal)

        if not isinstance(goal, (Barter, ReadBarterPanel)):
            return ActivityResult(BLOCKED, {}, detail=f"the village cannot serve {goal!r}")

        # THE COUNTER BELONGS TO THIS BARTER, NOT TO THE ACTIVITY. `default_activities()`
        # registers ONE VillageActivity and the dispatcher reuses it, so a count kept across
        # goals would report the previous mission's rounds as this one's — the same lifetime
        # mistake as any other datum outliving its owner (Guiding Principle #4). The goal IS
        # the owner here, so the count resets when the goal does.
        key = _key_of(goal)
        self._rounds_later = getattr(goal, "rounds_later", 0)
        self._leave_by = getattr(goal, "leave_by", None)
        if key != self._goal_key:
            self._goal_key, self._committed, self._selects, self._taps = key, 0, 0, 0
            self._forget_the_carried_reading()
            self._forget_the_negotiating()
            if self._day_spent_for != key:
                self._day_spent_for = None

        local = self._classify(state)
        if self.work_in_hand is not None and local in (
                BARTER_PANEL_READY, BARTER_PANEL_BLOCKED, BARTER_PANEL_NO_GOOD, VILLAGE_TOP_MENU):
            self._judge_the_negotiating(at_the_panel=local != VILLAGE_TOP_MENU)

        if getattr(goal, "needs_grade", None):
            below = self._below_the_grade(goal, local)
            if below is not None:
                return below

        # AN OPEN PANEL IS NOT *OUR* GOOD. The context reads SCREENS; which good is selected
        # is a GOAL question, so it is answered here — the division the whole design rests
        # on (Guiding Principle #1: centralize the observation, localize the interpretation).
        #
        # Live 2026-08-26 at Svear the bot had Naverslojd selected while it wanted Birch
        # Tree. A panel full of Naverslojd's materials reads exactly like one full of Birch
        # Tree's: populated, with a good, and Exchange live. Only tapping and READING BACK
        # establishes which good it is, so a panel state that is not ours is re-selected
        # before anything is committed against it.
        if local in (BARTER_PANEL_READY, BARTER_PANEL_BLOCKED):
            wrong = self._wrong_good(goal)
            if wrong is not None:
                # AN ACTION THAT REPORTS SUCCESS BUT CHANGES NOTHING MUST NOT BE REPEATED.
                # `_select_trade_good` taps and reads back, so a True that leaves the panel
                # showing another good means the read and the tap disagree — and retrying
                # forever would be a WORKING loop that never ends, which is the sub-loop
                # failure re-created one level up.
                if self._selects >= _MAX_SELECT_ATTEMPTS:
                    return self._done(goal, f"selected {goal.good!r} {self._selects}x but "
                                            f"the panel still shows {wrong!r}", ok=False)
                logger.info(f"[village] the panel shows {wrong!r}, not {goal.good!r} — "
                            "selecting ours before acting on it")
                local = BARTER_PANEL_NO_GOOD

        # A READ ENDS WHERE A BARTER WOULD ACT. Everything up to here is shared — the same
        # handlers open the submenu and select the good, one step per tick — and the only
        # difference is that this one reports the panel instead of tapping Exchange.
        if isinstance(goal, ReadBarterPanel) and local in (BARTER_PANEL_READY,
                                                           BARTER_PANEL_BLOCKED):
            panel = self._panel()
            return ActivityResult(FINISHED,
                                  {"panel": panel, "good": goal.good,
                                   "rounds_remaining": getattr(panel, "rounds_remaining", None),
                                   "shortfall": getattr(panel, "shortfall", None)},
                                  detail=str(goal))

        handler = self._HANDLERS.get(local)
        if handler is None:
            # MISS — the hypothesis expired. Not an error: the normal way a context ends.
            saw = (self._saw or _what_it_saw)()
            return ActivityResult(UNRECOGNISED,
                                  {"state": "village", "context": local,
                                   "rounds_committed": self._committed, **saw},
                                  detail=f"no village screen matched (saw "
                                         f"{saw.get('screen') or 'unidentified'})")
        logger.info(f"[village] {local} -> {handler.__name__}")
        return handler(self, goal)

    def on_tick_frame(self, frame) -> None:
        """The dispatcher's frame for THIS tick, handed over before `on_dialog`.

        `work()` sets this itself; `on_dialog` runs earlier in the same tick and would
        otherwise read the previous screen — which is what `_on_overflow` would then be
        jettisoning against.
        """
        self._tick_frame = frame

    def on_dialog(self, dialog, goal):
        """First refusal on a dialog covering the village. None means "not mine".

        THE ACTIVITY IS THE ONLY THING THAT KNOWS WHAT THE BUTTONS MEAN (see
        `docs/dialogs_are_windows.md`) — but knowing does not mean overriding. The unclaimed-
        goods prompt at the end of a barter round is ours, and the right answer to it is the
        DEFAULT one:

            Insufficient Empty Space - Cannot receive item due to insufficient space
            Notice - Complete the trade? 486 Bambara Groundnut has not been claimed yet.
                     Unclaimed trade goods will be discarded.        [Cancel] [Ok]

        OK finishes the round and acknowledges the loss. Cancel returns to the dialog behind,
        whose `Receive` cannot succeed with a full hold, which raises this same Notice again —
        a loop, because a village has no market to free space in. And "will be discarded" is
        what OK ACKNOWLEDGES, not what it causes: the goods are gone either way. This run had
        already taken that trade three times, discarding ~2,000 units to land 4,279.

        So this logs what it costs and hands back, rather than blocking a mission over a
        decision the game has already made for us.
        """
        text = " ".join(getattr(dialog, "body_text", ()) or ()).lower()

        # THE DAY'S ROUNDS ARE GONE, and this Notice is the game saying so:
        #
        #     Notice / You have used all your daily Trade Count: / 17.3348 / OK
        #
        # Live 2026-08-30 at Svear the Barter item was not locked — the tap went through and
        # the game answered AFTER it. `_open_barter_panel` used to capture its own frame to
        # catch this, and without that catch the run looped: tap, notice, dismiss, tap. The
        # dispatcher sees the Notice as what it is, so the fact is recorded here and the next
        # tick ends the goal on it. OK is still the right button, so this hands back.
        from actions.barter_panel import _DAILY_COUNT_SPENT
        if _DAILY_COUNT_SPENT in text:
            logger.info("[village] the game says the daily Trade Count is spent — the "
                        "bartering is finished and the fleet should leave")
            self._day_spent_for = _key_of(goal)
            return None

        # THE OVERFLOW CARD IS NOT THE DISCARD NOTICE, and only one of them can be acted on.
        #
        #   the NOTICE   "Complete the trade? 486 Bambara Groundnut has not been claimed yet.
        #                 Unclaimed trade goods will be discarded."      [Cancel] [Ok]
        #                 -- nothing to organise; the goods are gone either way, so Ok.
        #
        #   the CARD     "Insufficient Empty Space -- Cannot receive item due to insufficient
        #                 space. Please organize your Cargo Hold."
        #                 Received: 379   Cargo 4,952/4,952: water 223, food 213, Pig 1,812,
        #                 Groundnut 2,704                                [Receive]
        #                 -- it SHOWS the hold and invites us to free it. Receive here keeps
        #                 what fits and discards the rest.
        #
        # Both say "will be discarded", so the single text test below claimed the card too,
        # logged the notice's reasoning at it, and handed back — and the default answer to a
        # card whose only button is `Receive` is Receive. Live 2026-09-07 at San Village
        # (frame 222 of trace_barter_cmd_2026-09-07T15-20-16) that threw away 379 Bambara
        # Groundnut while 1,812 Pig sat aboard that NO remaining round could use, the Raisin
        # having run out two rounds earlier — the exact condition that makes a material safe
        # to jettison.
        #
        # `vision.region_detectors.overflow_cards` owns telling them apart, by the furniture
        # rather than the wording, and the notice is tested first because it opens OVER the
        # card and only the innermost is live.
        from vision.region_detectors.overflow_cards import is_discard_notice, is_overflow_card
        if not is_discard_notice(text) and is_overflow_card(text) and isinstance(goal, Barter):
            logger.info("[village] the hold is full and the card is showing it — freeing "
                        "space before receiving, rather than letting the overflow be dropped")
            return self._on_overflow(goal)

        if "has not been claimed" in text or "will be discarded" in text:
            logger.warning(
                "[village] the hold is full, so this round's output cannot be received — "
                "confirming acknowledges the loss and finishes the round. Cancelling would "
                "return to the same prompt with nowhere to put the goods. Said: "
                f"{' '.join(getattr(dialog, 'body_text', ()) or ())!r}")
        return None

    @property
    def _day_spent(self) -> bool:
        """True when THIS goal is the one the Notice was raised against."""
        return self._day_spent_for is not None and self._day_spent_for == self._goal_key

    def _frame(self):
        """The frame for THIS tick — the dispatcher's, or a fresh one if it carried none."""
        if self._tick_frame is not None:
            return self._tick_frame
        from capture.adb_capture import capture_screen
        return capture_screen()

    def _classify(self, state) -> str:
        if self._context_fn is not None:
            return self._context_fn(state)
        from brain.village_context import classify
        frame = self._frame()
        # `panel=None` on purpose: the classifier reads the RAW panel itself. `self._panel()`
        # is the DERIVED state (rounds/binding/shortfall) and knows nothing about which good
        # is selected — passing it made every screen read as the top menu.
        return classify(frame, exchange_live=self._live_or_none())

    # ── one handler per context state; each does ONE thing and returns ───────
    def _on_top_menu(self, goal: Barter) -> ActivityResult:
        """The submenu is not up. Either we have not opened it, or the game CLOSED it
        because the day's rounds are spent — `_open_barter_panel` says which."""
        # THE DAY IS SPENT, AS THE DISPATCHER HEARD IT. The opener used to capture again
        # after its tap and look for the Notice itself; now that Notice arrives as a dialog
        # and `on_dialog` records it, which is the same fact read in the place that already
        # sees dialogs. Checked before tapping, or we would tap Barter once more first.
        if self._day_spent:
            return self._done(goal, "the village's barters for today are used up")
        opened = _call_frame_reader(self._open_panel or _default_open, self._frame())
        if opened == "unavailable":
            # OR THE AMITY FELL, and took with it the rounds of the higher grade.
            grade = (self._grade_on_the_menu() if getattr(goal, "needs_grade", None)
                     and self._rounds_after else None)
            if grade and not amity_at_least(grade, goal.needs_grade):
                return self._grade_lost(goal, grade)
            return self._done(goal, "the village's barters for today are used up")
        if not opened:
            saw = (self._saw or _what_it_saw)()
            return ActivityResult(UNRECOGNISED,
                                  {"state": "village", "rounds_committed": self._committed,
                                   **saw},
                                  detail=f"the Barter panel would not open "
                                         f"(screen: {saw.get('screen') or 'unidentified'})")
        return ActivityResult(WORKING, {"rounds_committed": self._committed, "did": "opened the barter panel"}, detail=str(goal))

    def _on_no_good(self, goal: Barter) -> ActivityResult:
        """The panel opens with NOTHING selected. Selecting TAPS AND READS BACK — an open
        panel is not a selected good (live 2026-08-26: Naverslojd selected while Birch Tree
        was wanted, and its materials would have passed a laxer check)."""
        select = self._select or _default_select
        self._selects += 1
        picked = select(goal.good, self._recipe_for(goal.good))
        if picked is None:
            # The goods row could not be read. Say so and hand back — an unread panel is a
            # reason to look again, not a verdict on what the village is offering today.
            return ActivityResult(UNRECOGNISED,
                                  {"rounds_committed": self._committed, "good": goal.good},
                                  detail="the Barter panel's goods row could not be read")
        if not picked:
            # "NOT ON OFFER TODAY" IS ONE EXPLANATION OF "NO TILE LIT EXCHANGE", AND AFTER A
            # ROUND HAS BEEN COMMITTED IT IS THE ONE EXPLANATION WE CAN RULE OUT.
            #
            # The others: the day's barters are spent, or the materials are gone. Guiding
            # Principle #3 — enumerate the causes, do not hardcode one.
            #
            # Live 2026-09-05 at Berber, having just bartered Argan Oil FIVE TIMES in four
            # minutes: the fifth round consumed the last Mutton and used the last of the
            # day's five barters, Exchange greyed, no tile could light it, and this reported
            # "'Argan Oil' is not on offer today" as a FAILURE. The mission ended there —
            # ~3,900 units aboard, never sailed, never sold.
            #
            # A barter that committed rounds and then stopped is a barter that WORKED. That
            # is what `_why_it_stopped` is for, and it is already the rule on the ready path:
            # "three situations the task treats differently, and none is a failure".
            if self._committed:
                return self._done(goal, self._why_it_stopped({}, self._panel()))
            return self._done(goal, f"{goal.good!r} is not on offer today", ok=False)
        return ActivityResult(WORKING, {"rounds_committed": self._committed, "did": f"selected {goal.good}"}, detail=str(goal))

    def _on_ready(self, goal: Barter) -> ActivityResult:
        """Exchange is live: commit ONE round, then hand back. The next perceive says what
        the round did — including whether it was the last one the day allows."""
        panel = self._panel()
        _log_shortfall(panel)
        makes = getattr(self._reading(), "output_quantity", None) or 0
        if goal.most_rounds is not None and self._committed >= goal.most_rounds:
            if not (goal.leftovers and self._committed == goal.most_rounds
                    and 0 < makes < self._a_full_round):
                return self._done(goal, f"{self._committed} round(s) played, all the later stages take")
            logger.info(f"[village] one round more, on what is left of the materials: {makes} {goal.good}")
        self._a_full_round = max(self._a_full_round, makes)
        negotiate = goal.needs_grade is None and self._may_negotiate()
        self._in_time = self._rounds_in_time(negotiate)
        self._ask_about_another_round(goal, panel, negotiate)
        if self._in_time == 0:
            return self._done(goal, "no time for another round before the fleet has to leave")
        # READ IT NOW, WHILE THE PANEL IS THE FRONT WINDOW. If this exchange fills the hold
        # the game raises "Insufficient Empty Space" OVER the panel, and the one question the
        # overflow handler must answer — is this the last round? — is answered here, not
        # there. Re-deriving it from the card meant tapping every cargo tile to learn its
        # name; see `_is_last_round`.
        self._funded_rounds = getattr(panel, "rounds_remaining", None)
        self._rounds_after = self._rounds_after_this()
        self._spare = self._spare_after_this()
        self._next_round_makes = self._reduced_round_after_this(panel)
        before = _amity(panel)
        if negotiate:
            opened = self._open_the_bulk_exchange(goal)
            if opened is not None:
                return opened
        # HAND THE COMMIT WHAT WE ALREADY SAW. The previous round's `after` is this round's
        # `before` — between them only a dispatcher tick passed, and a tick that ACTED would
        # have moved the context off "panel ready". Re-reading it cost a capture, a panel
        # parse, a cargo read and a strip read every round, all to re-learn a screen nobody
        # had touched. Injected callers (tests) keep their old zero-argument shape.
        commit = self._commit or _default_commit
        try:
            res = commit(before_state=self._last_after) or {}
        except TypeError:
            res = commit() or {}
        self._panel_changed()          # the exchange moved materials and amity
        owned_state.changed(owned_state.FLEET, owned_state.PLACE)
        self._taps += 1

        # WHILE THE BUTTON IS GOLD, TAP IT. Ending is not this handler's call: the classifier
        # already routes a GREY Exchange to `barter_panel_blocked` and a CLOSED submenu back
        # to the village top menu, which are the only two real endings.
        #
        # This used to stop on `exhausted`, which `barter_commit_verified` infers from "the
        # round did not progress AND the panel is not open". Live 2026-08-30 at Hutu Village
        # both halves were wrong at once: amity sat at its 100,000 cap and the hold at
        # 4,952/4,952 with the overflow discarded, so a real round moved neither witness; and
        # the panel only looked closed because the "unclaimed goods will be discarded" dialog
        # was over it. The mission ended with the strip reading 4 of 6 rounds spent, Exchange
        # still gold, and material for four more aboard.
        #
        # A tap that changes nothing is cheap; a day thrown away is not. The only thing worth
        # guarding against here is tapping FOREVER, so bound it by what a day can hold.
        if self._taps > _MAX_DAILY_ROUNDS:
            return self._done(goal, f"tapped Exchange {self._taps}x — more than a day allows; "
                                    "stopping rather than tapping on")
        if not res.get("ok"):
            logger.info(f"[village] commit {self._taps} reported no change "
                        f"({res.get('reason')}) — the Exchange button decides whether there "
                        "is another round, so looking again rather than concluding")
            return ActivityResult(WORKING,
                                  {"rounds_committed": self._committed,
                                   # A round that overflows the hold is not counted above, but
                                   # it is played: the day has one fewer (2026-12-18, Tucano).
                                   "rounds_left": self._rounds_after,
                                   "did": "committed, awaiting the panel"}, detail=str(goal))
        self._last_after = res.get("after")
        self._committed += 1
        # THE COMMIT ALREADY LOOKED. `barter_commit_verified` reads the panel on both sides to
        # decide whether the round progressed and hands back {before, after} — so re-reading
        # here was a capture + OmniParser pass (~2-3s) to fill in a log line, on the one path
        # where the cache has just been dropped because the exchange changed the panel.
        #
        # Same defect as `perceive()`-for-a-message earlier this session: the observation was
        # in hand and the code went and took another one.
        # BOTH SIDES FROM THE COMMIT'S OWN READS. It captured the panel before and after the
        # tap to decide whether the round progressed, so this is the closest reading to the
        # exchange that exists — and it costs nothing.
        logger.info(f"[village] round {self._committed} committed "
                    f"(amity {_amity(res.get('before')) or before} "
                    f"-> {_amity(res.get('after'))})")
        return ActivityResult(WORKING, {"rounds_committed": self._committed, "did": "committed a round",
                                        "rounds_committed": self._committed},
                              detail=str(goal))

    # ── a good that takes an amity grade ─────────────────────────────────────
    def _below_the_grade(self, goal: Barter, local: str) -> Optional[ActivityResult]:
        """Hand back when the panel's grade is too low for the good. None: nothing against a round."""
        if local not in (BARTER_PANEL_READY, BARTER_PANEL_BLOCKED, BARTER_PANEL_NO_GOOD):
            return None
        reading = self._reading()
        grade = (getattr(reading, "amity_grade", None) or "").strip().capitalize()
        if grade not in AMITY_GRADES:
            if local == BARTER_PANEL_READY:          # a live Exchange is the game's own yes
                return None
            return ActivityResult(UNREAD, {"rounds_committed": self._committed},
                                  detail="the amity grade on the barter panel is not read")
        if amity_at_least(grade, goal.needs_grade):
            return None
        # No gift for a round nobody will play.
        if goal.most_rounds is not None and self._committed >= goal.most_rounds:
            return self._done(goal, f"{self._committed} round(s) played, all the later stages take")
        if self._rounds_in_time(False) == 0:
            return self._done(goal, "no time for another round before the fleet has to leave")
        if self._wrong_good(goal) is None and any(
                not m.have for m in getattr(reading, "materials", None) or []):
            return self._done(goal, "the materials ran out")
        return self._grade_lost(goal, grade)

    def _grade_lost(self, goal: Barter, grade: str) -> ActivityResult:
        logger.info(f"[village] {goal.good} takes {goal.needs_grade}, and the amity is {grade}")
        self._forget_the_carried_reading()
        self._selects = 0                            # the panel is opened anew after the gifts
        done = self._done(goal, f"the amity is {grade}, and {goal.good} takes {goal.needs_grade}")
        return ActivityResult(done.status, {**done.observed, "grade_lost": grade}, done.detail)

    def _grade_on_the_menu(self) -> Optional[str]:
        """The grade beside the amity circle on the village's own page. None when it names several."""
        from vision.omniparser import parse_fast_cached
        named = {t for e in parse_fast_cached(self._frame())
                 if (t := (e.label or "").strip().capitalize()) in AMITY_GRADES}
        return named.pop() if len(named) == 1 else None

    # ── negotiating a round ──────────────────────────────────────────────────
    #
    # WHETHER to negotiate is decided here, because it is about the bartering. WHAT TO PRESS in the
    # dialogs that follow is not here and must not be: the bot learns those (`brain.work_dialogs`).

    def _forget_the_negotiating(self) -> None:
        self.work_in_hand = None        # read by the dispatcher
        self._at_the_start = None       # (rounds open, amity, materials held) when the bulk exchange was opened
        self._amity_to_regain = 0
        self._no_negotiating = False

    def _may_negotiate(self) -> bool:
        """The user's rule (2026-12-29): only at Friendly, only when the round gains well over what a
        negotiation costs, and after one that lowered the amity, plain rounds until it is back."""
        reading = self._reading()
        points = (_amity(reading) or (None,))[0]
        gain = getattr(reading, "total_amity_change", None)
        if self._no_negotiating or points is None or gain is None:
            return False
        grade = (getattr(reading, "amity_grade", None) or "").strip()
        if grade.lower() != "friendly" or gain <= NEGOTIATE_ABOVE:
            logger.info(f"[village] a plain round: the amity is {grade or 'unread'} and the round "
                        f"gains {gain:,}; negotiating takes Friendly and over {NEGOTIATE_ABOVE:,}")
            return False
        if points < self._amity_to_regain:
            logger.info(f"[village] amity {points:,}, and it was {self._amity_to_regain:,} before "
                        "the last negotiation: a plain round, to win it back")
            return False
        return True

    def _open_the_bulk_exchange(self, goal) -> Optional[ActivityResult]:
        from actions import ui
        from brain.work_dialogs import WorkInHand
        button = self._bulk_button()
        if button is None:
            logger.info("[village] no Bulk Exch. in view — a plain round")
            return None
        reading = self._reading()
        points, most = _amity(reading)
        gain = reading.total_amity_change
        self._at_the_start = (self._rounds_open(), points, _held(reading))
        self.work_in_hand = WorkInHand(
            name="negotiate a barter round",
            need=(f"exchange ONE round of {goal.good} at a village, with every negotiation try it "
                  "allows made in bulk first, quantity before price, so that the round gives more. "
                  f"The amity is Friendly now, {points:,} of {most:,}, and the round gains "
                  f"{gain:,} by itself. Negotiating uses amity, and the final amity must still be "
                  f"Friendly, which is sure from {_SURELY_FRIENDLY:,} up. If the screen shows it "
                  "would end below that, make fewer tries or back out. The work is done when the exchange is confirmed and its result "
                  "is closed."),
            may_spend="village amity, and the materials of this one round")
        logger.info(f"[village] negotiating this round: amity {points:,}, {gain:,} to gain")
        ui.tap_element(button, why="open the bulk exchange, to negotiate this round")
        self._panel_changed()
        self._last_after = None
        owned_state.changed(owned_state.FLEET, owned_state.PLACE)
        return ActivityResult(WORKING, {"rounds_committed": self._committed,
                                        "did": "opened the bulk exchange to negotiate"},
                              detail=str(goal))

    def _bulk_button(self):
        from vision.omniparser import parse_fast_cached
        return next((e for e in parse_fast_cached(self._frame())
                     if (e.label or "").strip().lower().startswith("bulk exch")), None)

    def _rounds_open(self) -> Optional[int]:
        return _call_frame_reader(self._open_rounds or _read_open_rounds, self._frame())

    def back_from_the_work(self, state) -> bool:
        """Is this the village's own menu? The day's last round closes the panel, and at night the
        menu is as dark as a screen behind a dialog (live 2026-12-29, Qashqai)."""
        self._tick_frame = getattr(state, "frame", None)
        return self._classify(state) == VILLAGE_TOP_MENU

    def _judge_the_negotiating(self, *, at_the_panel: bool) -> None:
        """Back on the village's own screen: was a round played, and what did the amity do?"""
        was_open, was_amity, was_held = self._at_the_start
        if at_the_panel:
            now_open = self._rounds_open()
            played = was_open - now_open if was_open and now_open is not None else 0
            if played <= 0:             # unread, or the day turned over: the materials say it too
                played = int(_held(self._reading()) < was_held)
        else:                           # the panel closes by itself on the day's last round
            played = int(was_open == 1)
        self.work_in_hand.done, self.work_in_hand = played > 0, None
        if not played:
            self._no_negotiating = True
            logger.warning("[village] the bulk exchange played no round — plain rounds from here")
            return
        self._committed += played
        self._taps += played
        amity = (_amity(self._reading()) or (None,))[0] if at_the_panel else None
        if amity is not None:
            self._amity_to_regain = was_amity if amity < was_amity else 0
        logger.info(f"[village] {played} negotiated round(s) played, amity {was_amity} -> {amity}")

    def _forget_the_carried_reading(self) -> None:
        """Only a round that just happened may hand its `after` to the next one. Any other
        path — a dialog, a reopen, a grey button — means the screen moved for a reason we did
        not cause, and a carried reading would describe a panel that no longer exists."""
        self._last_after = None
        self._funded_rounds = None
        self._rounds_after = None
        self._spare = []
        self._next_round_makes = 0

    def _rounds_in_time(self, negotiate: bool) -> Optional[int]:
        """Rounds that end before the fleet has to leave, this one included. None: no such moment."""
        if self._leave_by is None:
            return None
        a_round = NEGOTIATED_ROUND_S if negotiate else PLAIN_ROUND_S
        return max(0, int((self._leave_by - time.time()) // a_round))

    def _ask_about_another_round(self, goal: Barter, panel, negotiate: bool) -> None:
        """Claude's view of it, beside the rule's (`brain.strategy_advice`): once a round, and only
        when the clock is close enough to matter."""
        if self._in_time is None or self._in_time > _CLOSE_CALL or self._asked_at_tap == self._taps:
            return
        from brain import strategy_advice, strategy_questions
        from brain.two_day_barter import MARGIN
        self._asked_at_tap = self._taps
        reading = self._reading()
        have = [f"{m.label} {m.have}/{m.need}" for m in getattr(reading, "materials", None) or []]
        before, self._materials_before = self._materials_before, have
        strategy_advice.ask("another round", lambda: strategy_questions.another_round(
            good=goal.good, in_time=self._in_time, now=time.time(), leave_by=self._leave_by,
            round_s=NEGOTIATED_ROUND_S if negotiate else PLAIN_ROUND_S,
            margin_s=MARGIN.total_seconds(), rounds_played=self._taps,
            brings=getattr(reading, "output_quantity", None),
            funded=getattr(panel, "rounds_remaining", None), materials=have, before=before))

    def _rounds_after_this(self) -> Optional[int]:
        """Rounds the day still allows once this one is played. None when the strip is unread.

        OFF THE VILLAGE, NOT A FIXED SEVEN: the open slots on the strip, and the locked ones
        amity can still open, which at Friendly is none (user, 2026-12-14)."""
        from brain.barter_quantity import slots_amity_can_open
        open_slots = _call_frame_reader(self._open_rounds or _read_open_rounds, self._frame())
        if self._in_time == 1:                  # a round cut for time is no round (2026-12-29)
            return 0
        if not open_slots:                      # 0 on a live panel is a misread, not an answer
            return None
        grade = getattr(self._reading(), "amity_grade", None)
        logger.info(f"[village] {open_slots} round(s) open at {grade or 'an unread grade'}")
        after = open_slots - 1 + slots_amity_can_open(grade) + self._rounds_later
        return after if self._in_time is None else min(after, self._in_time - 1)

    def _spare_after_this(self) -> list:
        """[(units left after this round, units no later round can use)], one per material.

        WHAT THE REMAINING ROUNDS NEED IS KNOWN NOW, so the rest need not wait for the last
        one (user, 2026-12-14: *"it should calculate for the remaining barters, how much is
        needed, so it can dump before reaching the last step"*). Live that day at Svear, after
        round 4 of 6: 829 Flour against 382 for the last two rounds, and over 1,400 units spare
        in all, while 322 Holiday Cookie were given up in rounds 4 and 5 for want of room.

        The rounds that will run are the fewer of what the day allows and what the scarcest
        material funds, a reduced round included."""
        from brain.barter_quantity import _have_need
        materials = getattr(self._reading(), "materials", None) or []
        if isinstance(materials, dict):         # the derived panel's shape
            materials = materials.values()
        rows = [(max(0, have - need), need)
                for have, need in map(_have_need, materials) if need > 0]
        if not rows or self._rounds_after is None:
            return []
        rounds = min([self._rounds_after] + [left / need for left, need in rows])
        return [(left, max(0, left - math.ceil(need * rounds))) for left, need in rows]

    def _to_come(self) -> int:
        """Units the full rounds after this one will leave waiting: with the hold full, all that each
        brings beyond what it uses."""
        reading = self._reading()
        rows = [(m.have - m.need, m.need) for m in getattr(reading, "materials", None) or [] if m.need]
        if not rows or not self._rounds_after:
            return 0
        rounds = min([self._rounds_after] + [left // need for left, need in rows])
        brings = (getattr(reading, "output_quantity", None) or 0) - sum(need for _left, need in rows)
        return max(0, rounds * brings)

    def _reduced_round_after_this(self, panel) -> int:
        """Units a round on the LEFTOVERS would bring, once the last full one is played. 0
        when there is none to play, or when the strip could not be read to say so.

        THE GAME STEPS THE EXCHANGE DOWN BY ITSELF. Leftovers short of a full round are still
        a round: at Berber on 2026-09-05 the fifth ran at `Food 91/91` and made 621 units.

        A ROUND LEFT IN THE DAY IS READ, NOT ASSUMED — see `_rounds_after_this`.
        Never worth more than the room the leftovers themselves can make, because by then
        the hold is full and they are what leaves it.
        """
        if getattr(panel, "rounds_remaining", None) != 1:
            return 0
        if not self._rounds_after:
            return 0
        out = getattr(self._reading(), "output_quantity", None) or 0
        made = int(out * (getattr(panel, "partial_fraction", 0) or 0))
        # From the READING, whose rows are a list: `panel.materials` is keyed by label, and
        # two materials of one category (Honey and Butter, both Seasoning) share an entry.
        left = sum(max(0, m.have - m.need)
                   for m in getattr(self._reading(), "materials", None) or [])
        return min(made, left)

    def _is_last_round(self, pending: Optional[int] = None) -> Optional[bool]:
        """Is the round that just ran the last one available? None when it cannot be told.

        TWO WAYS TO BE LAST, and both are read BEFORE the overflow card exists: the DAY is
        spent, or the MATERIALS are. `_funded_rounds` was read on the tick that committed, so
        a panel funding exactly one more round was funding THIS one — after it, none remain.

        This used to be derived from the overflow card instead, by tapping every cargo tile
        to learn its name and summing the materials. That probe is what the answer is for, so
        deriving the answer from it put the cost before the decision that justifies it.

        THE ROUND IN FLIGHT IS NOT YET COUNTED. The overflow card is raised BY an exchange,
        and `_committed` is incremented only once the panel confirms it — so at the card the
        round being asked about is `_committed + 1` (user, 2026-09-11: *"after 6 committed,
        then the next is the 7th, so the count needs to be modified"*).

        Live 2026-09-11 at Berber: the card arrived with `_committed` at 6 against an
        allowance of 7, so `6 >= 7` said "not the last round" and the 233 pending Argan Oil
        were let go. Forty-four seconds later the village said its barters for today were
        used up — it HAD been the last round, `materials_left` was empty, and the last-round
        dump that would have made room never ran.

        LEFTOVERS THAT STILL MAKE MORE THAN IS PENDING ARE NOT LEFTOVERS (the user's rule of
        2026-09-04: the floor is the minimum-size exchange, not the full-size one). Live
        2026-12-13 at Svear: 140 Honey against a full need of 148, one slot still open, and
        this counted FULL rounds only, so 583 Flour and 226 Ginger were dumped to save 330
        Holiday Cookie, and with them a sixth round of about 770.
        """
        # Only for an unread strip: with the season pass a day has eight.
        if (self._rounds_after is None and not self._rounds_later
                and self._committed + 1 >= _MAX_DAILY_ROUNDS):
            return True
        # THE STRIP IS THE DAY'S OWN COUNT. `_committed` cannot say it: a round that raises the
        # overflow card is not counted there. Live 2026-12-14 at Svear the sixth round of six
        # was called "not the last" because the materials funded three, and 197 Holiday Cookie
        # were given up beside 1,400 units of material nothing could use any more.
        if self._rounds_after == 0:
            return True
        if self._funded_rounds is None:
            return None
        try:
            if int(self._funded_rounds) > 1:
                return False
        except (TypeError, ValueError):
            return None
        if self._next_round_makes > (pending or 0):
            logger.info(f"[village] the leftovers still make a round of about "
                        f"{self._next_round_makes}, against {pending or 0} pending — "
                        "keeping them")
            return False
        return True

    def _on_blocked(self, goal: Barter) -> ActivityResult:
        """Exchange is GREY with the panel still OPEN, so rounds REMAIN and something is
        short — a material at 0, or amity too low. That is a different screen from the
        submenu the game closes when the rounds run out, and naming which one it is turns
        'the day is over' into 'buy this much and come back'."""
        self._forget_the_carried_reading()
        panel = self._panel()
        # SAY WHAT IS SHORT. A blocked panel is where the operator most needs this — it is
        # the difference between "the day is over" and "buy 95 more and come back".
        _log_shortfall(panel)
        short = [m for m, v in (getattr(panel, "materials", {}) or {}).items()
                 if isinstance(v, (list, tuple)) and v and not v[0]]
        why = (f"Exchange is grey — short: {', '.join(short)}" if short
               else "Exchange is grey — a material is short or amity is too low")
        return self._done(goal, why)

    def _on_confirm(self, goal: Barter) -> ActivityResult:
        """OUR OWN dialog, raised by our own Exchange tap — complete it, never dismiss it.

        ONE TAP, THEN HAND BACK. This used the LOOPING form, and that is how FC-3 happened
        (`docs/market_as_contexts.md`): iteration 1 pressed `OK`, the game raised
        "Insufficient Empty Space", iteration 2 pressed its `Receive`, and a third pressed
        `OK` on "Unclaimed trade goods will be discarded" — three screens inside one handler
        call. The dispatcher never ticked, so `_on_overflow` below, which owns exactly that
        card, was never reachable, and 360 units were discarded in silence.

        The dispatcher re-perceives after every action. If a confirm is still up next tick,
        this handler runs again on a screen that has been LOOKED at; if the overflow card is
        up instead, its own handler gets it.
        """
        from brain.commit_actions import tap_one_positive
        tap_one_positive(goal_keywords=["ok", "confirm"])
        return ActivityResult(WORKING, {"rounds_committed": self._committed, "did": "confirmed the exchange"}, detail=str(goal))

    def _on_result(self, goal: Barter) -> ActivityResult:
        """The result dialog is the PROOF the round happened. Clear it and carry on.

        One tap, then hand back — see `_on_confirm`. The result card is also where the
        overflow appears behind, so pressing on past it is precisely FC-3.
        """
        from brain.commit_actions import tap_one_positive
        tap_one_positive(goal_keywords=["ok", "confirm"])
        return ActivityResult(WORKING, {"rounds_committed": self._committed, "did": "cleared the result dialog"}, detail=str(goal))

    def _on_discard_notice(self, goal: Barter) -> ActivityResult:
        """"Complete the trade? N has not been claimed yet." — answer it, do not dump here.

        REACHING THIS CARD MEANS THE CHANCE TO MAKE ROOM HAS PASSED. It opens only after
        `Receive` has been pressed on the overflow card, and by then the game has already
        decided what fits. `_on_overflow` is where space is freed, and it now gets its tick
        first (FC-3: it never used to, because the context could not be classified).

        So the answer is the positive one, for the reasons `docs/dialogs_are_windows.md`
        already set out: Cancel returns to "Insufficient Empty Space", whose `Receive` cannot
        succeed with a full hold, which raises this card again — it LOOPS. And the goods are
        lost either way; OK acknowledges that, it does not cause it. Same rule as flow
        completeness: Back/Cancel is refusing to play, not progress.
        """
        from brain.commit_actions import tap_one_positive
        tap_one_positive(goal_keywords=["ok", "confirm"])
        return ActivityResult(WORKING,
                              {"rounds_committed": self._committed,
                               "did": "acknowledged the discard notice"},
                              detail=str(goal))

    def _on_overflow(self, goal: Barter) -> ActivityResult:
        """Units held PENDING because the hold is full. Dismissing this loses them."""
        if self.work_in_hand is not None:
            # GOODS ARE WAITING, SO THE NEGOTIATED ROUND IS PLAYED. Live 2026-12-30 at Nubia Village
            # the negotiating was still in hand at the notice behind this card, and its Cancel came
            # back here, over and over.
            self._committed += 1
            self._taps += 1
            self._amity_to_regain = self._at_the_start[1]   # judged by the next panel's amity
            self.work_in_hand.done, self.work_in_hand = True, None
        pending = _call_frame_reader(self._overflow or _read_overflow, self._frame())
        jettison = (self._jettison
                    or _default_jettison(goal.good, self._recipe_for(goal.good),
                                         rounds_done=(None if self._rounds_later
                                                      else self._committed),
                                         last_round=self._is_last_round(pending),
                                         rounds_after=self._rounds_after,
                                         spare=self._spare, to_come=self._to_come(),
                                         supply_days=goal.supply_days, keep=goal.keep,
                                         leave_by=self._leave_by))
        jettison(pending)
        return ActivityResult(WORKING, {"rounds_committed": self._committed,
                                        "rounds_left": self._rounds_after,
                                        "did": f"jettisoned for {pending} pending"},
                              detail=str(goal))

    # ── reporting ────────────────────────────────────────────────────────────
    def _done(self, goal: Barter, why: str, *, ok: bool = True) -> ActivityResult:
        panel = self._panel()
        return ActivityResult(
            FINISHED if ok else BLOCKED,
            {"rounds_committed": self._committed,
             "good": goal.good,
             "amity": _amity(panel),
             "materials_left": dict(getattr(panel, "materials", {}) or {}),
             "rounds_funded": self._rounds_still_funded(panel),
             "stopped_because": why},
            detail=str(goal))

    def _rounds_still_funded(self, panel) -> Optional[int]:
        """Full rounds the materials aboard would fund, None when it was never read. The day's last
        round closes the panel, so then it is the last reading less the round it was taken for."""
        if getattr(panel, "materials", None):
            return getattr(panel, "rounds_remaining", None)
        return None if self._funded_rounds is None else max(0, self._funded_rounds - 1)

    def _wrong_good(self, goal: Barter) -> Optional[str]:
        """The good the panel is showing, when it is not the one we came for — or a marker
        when the panel is populated and the good CANNOT BE READ.

        An unreadable good is not evidence that it is ours (Guiding Principle #3). A panel
        full of Naverslojd's materials reads exactly like one full of Birch Tree's, so
        "populated" says nothing about WHICH good, and only tapping and reading back does.
        The original code selected unconditionally for this reason; this keeps that, while
        skipping the tap in the one case where the panel positively names our good.
        """
        from brain.village_context import selected_good
        panel = self._reading()
        showing = selected_good(panel)
        if showing:
            return None if _same_good(showing, goal.good) else str(showing)
        if getattr(panel, "materials", None):
            # A REPEAT READ MEASURES THE READER, NOT THE PANEL. "unreadable" asks to confirm
            # BY SELECTING — but once we have selected, confirming means re-tapping the same
            # tile and re-reading the same label that already failed. That cannot produce
            # evidence it did not produce the first time; it only spends taps.
            #
            # Live 2026-09-05 at Berber: Argan Oil's name does not OCR on this panel on ANY
            # frame. `_select_trade_good` picked its tile correctly and accepted it on the
            # game's own live Exchange, and this then called the result "unreadable" and sent
            # it back to select again — six taps a minute, no rounds, then BLOCKED at the
            # attempt cap with every material aboard.
            #
            # The wrong-good protection is NOT weakened, because it does not live here: it
            # lives at the selection point, where there is still a choice to make.
            # `_try` matches the recipe first and REJECTS a tile that names another good,
            # falling back to the live Exchange only when our own reading is inconclusive.
            # After that there is nothing left for this check to decide.
            if self._selects:
                return None
            return "unreadable"          # populated, unnamed, and NOT ours to explain yet
        return None

    def _reading(self):
        """The RAW `BarterPanelReading` — which good is selected. Distinct from `_panel()`,
        the derived `PanelBarterState` used for rounds and materials.

        Cached for the tick like `_panel()`, and for the same reason: `_wrong_good` asks for
        it, and `_panel()` now derives from it rather than reading the screen a second time.
        Both views of the panel therefore come from ONE parse of ONE frame, and cannot
        disagree with each other.
        """
        if self._tick_reading is not None:
            return self._tick_reading
        if self._read_panel is not None:
            self._tick_reading = self._read_panel()   # tests inject one object for both
            return self._tick_reading
        try:
            from actions.barter_reader import read_barter_panel
            self._tick_reading = read_barter_panel(self._frame())
        except Exception as exc:
            logger.debug(f"[village] raw panel read failed: {exc}")
            return None
        return self._tick_reading

    def _live_or_none(self):
        live = self._exchange_live
        if live is None:
            return None                       # let the context reader decide
        try:
            return bool(live())
        except Exception:
            return None

    # ── why it stopped ───────────────────────────────────────────────────────
    def _why_it_stopped(self, res: dict, panel) -> str:
        """Three situations the task treats differently, and none is a failure.

        THE GAME'S ANSWER OUTRANKS THE MATHS IN BOTH DIRECTIONS. A greyed Exchange means done
        even when the materials look sufficient; a live Exchange means there is more to do
        even when they do not. Live 2026-08-23 the arithmetic said one more round was funded,
        the game disagreed, and the mission FAILED with its cargo aboard because a stall was
        read as an error.
        """
        if self._refused():
            return "the village refused — Exchange is greyed"
        if panel is not None and getattr(panel, "rounds_remaining", 0) == 0:
            return "the materials ran out"
        return res.get("reason") or "stopped"

    def _refused(self) -> bool:
        live = self._exchange_live
        if live is None:
            from actions.barter_panel import _exchange_still_live as live
        try:
            return not live()
        except Exception as exc:
            logger.debug(f"[village] could not read the Exchange button: {exc}")
            return False

    # ── helpers ──────────────────────────────────────────────────────────────
    def _panel(self):
        """The barter panel as read THIS TICK. Read once, shared by every caller.

        ONE OBSERVATION PER TICK (CLAUDE.md: "capture the screenshot once per tick, pass the
        same Image"). This read captures the screen and runs OmniParser — ~2-3s — and five
        call sites reach it inside a single tick: the goal check, `_on_ready`, `_on_blocked`,
        the shortfall log and the round-committed log.
        #
        # Measured at Svear 2026-08-30: SIX reads of the same panel per barter round, four of
        # them before a single tap, and one round took 57 seconds. The panel cannot change
        # between them — nothing has been tapped — so five of the six were pure cost.
        #
        # Scoped to the tick, not to the activity: the panel is PANEL-owned data (Guiding
        # Principle #4) and dies the moment anything is tapped. `work()` clears it.
        """
        if self._tick_panel is not None:
            return self._tick_panel
        read = self._read_panel
        if read is None:
            from actions.barter_panel import _read_panel_state
            # HAND OVER WHAT THIS TICK ALREADY PARSED. `_raw_panel()` reads the same screen
            # from the tick's frame, so deriving the state from that reading costs nothing
            # and the two views of the panel cannot disagree.
            raw = self._reading()
            read = lambda: _read_panel_state(self._frame(), reading=raw)
        try:
            self._tick_panel = read()
        except Exception as exc:
            logger.debug(f"[village] panel read failed: {exc}")
            return None
        return self._tick_panel

    def _panel_changed(self) -> None:
        """Something was tapped, so the panel we hold is stale. Drop BOTH views."""
        self._tick_panel = self._tick_reading = None

    def _recipe_for(self, good: str) -> Optional[dict]:
        if self._recipe is not None:
            return self._recipe(good)
        from brain import mission_progress
        prog = mission_progress.current() or {}
        recipe = prog.get("recipe")
        return (recipe or {}).get("materials") if isinstance(recipe, dict) else None


# THE HANDLER TABLE — the activity's intent filter on SCREENS. One entry per context state,
# each doing ONE action. Declared here, after the methods exist, so the states and their
# handlers cannot drift apart: a state with no handler is a MISS by construction.
VillageActivity._HANDLERS = {
    _ctx.VILLAGE_TOP_MENU:      VillageActivity._on_top_menu,
    _ctx.BARTER_PANEL_NO_GOOD:  VillageActivity._on_no_good,
    _ctx.BARTER_PANEL_READY:    VillageActivity._on_ready,
    _ctx.BARTER_PANEL_BLOCKED:  VillageActivity._on_blocked,
    _ctx.EXCHANGE_CONFIRM:      VillageActivity._on_confirm,
    _ctx.BARTER_RESULT:         VillageActivity._on_result,
    _ctx.OVERFLOW_PROMPT:       VillageActivity._on_overflow,
    _ctx.DISCARD_NOTICE:        VillageActivity._on_discard_notice,
}
assert set(VillageActivity._HANDLERS) == set(VillageActivity.CONTEXT_STATES), \
    "every declared context state needs a handler, and vice versa"


# How many times to re-select before calling it a disagreement between tap and read.
_MAX_SELECT_ATTEMPTS = 2


def _key_of(goal: Any) -> tuple:
    """Which barter this is. The two days of one mission are two: each has its own count of rounds
    and its own "the day is spent"."""
    later = getattr(goal, "rounds_later", 0)
    key = (getattr(goal, "good", None), getattr(goal, "village", None))
    return (*key, "rounds later") if later else key


def _same_good(a: str, b: str) -> bool:
    """Loose match — the panel's OCR of a name need not be byte-identical to the plan's.

    Loose about SPELLING, strict about WORDS. This stripped to alphanumerics and asked
    whether either contained the other, so 'almond' matched 'almondoil' — and the game is
    full of such pairs (Almond / Almond Oil, Duck / Duck Meat, Olive / Olive Oil). The same
    test in `_find_material_tile` bought 1,020 of the wrong good at Lisboa on 2026-09-05.
    """
    from utils.fuzzy import same_good_name
    return same_good_name(a, b)


def _what_it_saw() -> dict:
    """The screen the bot is actually looking at, for a caller that must reposition."""
    try:
        from actions.barter_panel import _no_panel_failure
        fail = _no_panel_failure() or {}
        return {k: fail[k] for k in ("screen", "submenu") if k in fail}
    except Exception as exc:
        logger.debug(f"[village] could not name the screen: {exc}")
        return {}


def _log_shortfall(panel) -> None:
    """A SHORTFALL IS INFORMATION, NOT A FAULT.

    When the panel funds fewer rounds than the hold was supposed to carry, the estimate has
    aged exactly as expected — a loss en route, or the ratio moved since the remote check. It
    is worth SAYING, because it tells the operator what happened. It is NOT returned as a
    field: the caller would only be able to compare it against a plan, and that comparison
    belongs to whoever made the plan (docs/architecture_DRAFT.md).
    """
    if panel is None:
        return
    binding, short = getattr(panel, "binding", None), getattr(panel, "shortfall", 0)
    rounds = getattr(panel, "rounds_remaining", None)
    logger.info(f"[village] the panel funds {rounds} full round(s)")
    if binding and short:
        logger.warning(f"[village] limited by {binding!r}; short {short} for one more round")
    partial = getattr(panel, "partial_fraction", 0) or 0
    if rounds == 0 and partial > 0:
        logger.info(f"[village] {partial:.1%} of a further round is fundable — not spending "
                    "a daily round on a partial")


def _amity(panel) -> Optional[tuple]:
    """Amity from whatever carries it — a panel reading, or the commit's own state dict.

    `barter_commit_verified` reads the panel either side of the tap and hands back
    `{"amity": ..., "cargo": ..., "good": ...}`; a `BarterPanelReading` exposes
    `.amity_points`. This accessor knew only the second, so the round log printed
    `amity None -> None` for every round of every run — the value was in hand and unread.
    """
    if panel is None:
        return None
    if isinstance(panel, dict):
        return panel.get("amity")
    return getattr(panel, "amity_points", None)


def _held(reading) -> int:
    """Units of the round's materials aboard, all together."""
    return sum(m.have for m in getattr(reading, "materials", None) or [])


def _read_overflow(frame=None) -> int:
    """Units the game is holding PENDING because the hold is full. Non-zero must be cleared
    before they are discarded — dismissing that dialog loses them.

    Reads the TICK'S frame. It used to capture its own, which is a second look at the same
    screen taken a moment later — and the screen it is reading is a dialog the dispatcher
    has just classified, so the fresh capture could only disagree with the routing, never
    improve on it.
    """
    try:
        from actions.overflow_dialog import read_overflow
        from vision.omniparser import parse_fast_cached
        if frame is None:                     # no tick frame — the caller is not a handler
            from capture.adb_capture import capture_screen
            frame = capture_screen()
        ov = read_overflow(parse_fast_cached(frame))
        if ov is not None and ov.pending:
            logger.warning(f"[village] OVERFLOW — {int(ov.pending)} unit(s) pending")
            return int(ov.pending)
    except Exception as exc:
        logger.debug(f"[village] overflow probe skipped: {exc}")
    return 0


def _read_open_rounds(frame=None) -> Optional[int]:
    """Rounds the day still allows, off the strip on the tick's frame. None = unread."""
    try:
        from actions.barter_reader import read_open_rounds
        return read_open_rounds(frame)
    except Exception as exc:
        logger.debug(f"[village] trade count strip unreadable: {exc}")
        return None


# ── the defaults, which touch the device ─────────────────────────────────────

def _call_frame_reader(fn, frame):
    """Call an injected reader that may or may not want the tick's frame.

    The injection points predate the frame and their stubs are written `lambda: 0` /
    `lambda: True`; an argument the caller cannot accept is not a reason to fail to read the
    screen or to open a panel.
    """
    try:
        return fn(frame)
    except TypeError:
        return fn()


def _default_open(frame=None):
    from actions.barter_panel import _open_barter_panel
    return _open_barter_panel(frame)


def _default_select(good: str, recipe) -> bool:
    from actions.barter_panel import _select_trade_good
    return _select_trade_good(good, recipe)


def _default_commit(before_state=None) -> dict:
    from actions.barter_executor import barter_commit_verified
    from actions.barter_panel import refresh_stale_panel
    return barter_commit_verified(refresh_fn=refresh_stale_panel, before_state=before_state)


def _default_jettison(good: str, needs_per_round=None, rounds_done: Optional[int] = None,
                      last_round: Optional[bool] = None, spare=None,
                      supply_days: Optional[float] = None, rounds_after: Optional[int] = None,
                      keep: tuple = (), to_come: int = 0, leave_by: Optional[float] = None):
    """THE ORDER OF SACRIFICE, decided in advance so nothing is escalated mid-round
    (user, 2026-12-31): supply first, down to what the longest leg needs; then what no barter
    here uses; then the materials no round can use; abandon barter goods only after both. Barter goods fetch very high profit, so
    the only real constraint is that the fleet must not run out of supply.

    `needs_per_round` is the recipe, and it is what lets the overflow module tell a MATERIAL
    from any other trade good. Without it materials are dumped on any round, which can throw
    away the inputs for every round still to come (user, 2026-09-04).

    `rounds_done` is this activity's committed count, which the overflow module needs for the
    one last-round test it cannot read off the dialog: the day's seventh round.

    `last_round` is the village's own answer, taken from the barter panel before the exchange
    covered it. While a round remains, what it needs is protected, the output is never a
    candidate and supply is needed at sea, so the only thing worth dumping is `spare`: what
    `_spare_after_this` says no later round can use. With none, the card is just received
    (user, 2026-09-10: *"if it is not the last round, just receive"*)."""
    def jettison(pending: int) -> dict:
        from actions.overflow_dialog import clear_overflow
        from brain.supply_planner import VILLAGE_LEG_RESERVE_DAYS, supply_needed_each
        from brain import strategy_advice, strategy_questions
        reserve = supply_needed_each(supply_days or VILLAGE_LEG_RESERVE_DAYS)
        asked = []

        def on_choice(plan, found):
            now = time.time()
            asked.append(strategy_advice.ask("full hold", lambda: strategy_questions.full_hold(
                good=good, pending=pending, to_come=to_come, rounds_after=rounds_after,
                last_round=last_round, spare=spare, needs=needs_per_round, reserve=reserve,
                plan=plan, found=found, now=now, leave_by=leave_by)))

        res = clear_overflow(output_good=good, needs_per_round=needs_per_round,
                             rounds_done=rounds_done, last_round=last_round, spare=spare,
                             rounds_after=rounds_after, keep=keep, to_come=to_come,
                             reserves={"water": reserve, "food": reserve}, on_choice=on_choice)
        for ident in asked:
            strategy_advice.came_of(ident, {k: res.get(k) for k in ("discarded", "sacrificed", "reason")})
        if res.get("sacrificed"):
            logger.warning(f"[village] {res['sacrificed']} unit(s) of {good} given up — the "
                           "supply reserve could not be preserved any other way")
        logger.info(f"[village] overflow: {res.get('reason')}")
        return res
    return jettison
