"""The village's Gifting page: raise the amity with gifts, until the grade is high enough.

Some goods can only be bartered from a grade up (a red lock lies over their tile), and the rounds
themselves can take the grade away again. The goal says which grade, and the grade the game shows
says when it is reached.

WHAT A GIFT MAY COST IS DECIDED HERE, from the price bar beside its button: Friendship Tokens when
the player has them, blue gems up to the limit in the goal, and nothing else (user, 2026-12-31).
A price that is not recognised as one of the two is refused, so red gems never pay. WHAT TO PRESS in
the question that follows is learned (`brain.work_dialogs`), with that same price as all it may use.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from loguru import logger

from brain import owned_state
from brain.dispatcher import (BLOCKED, FINISHED, UNREAD, UNRECOGNISED, WORKING, ActivityResult)
from memory.barter_kb import amity_at_least
from vision.region_detectors.gifting import BLUE_GEM, TOKEN, read_gifting_page

_TRIES = 2            # gifts in a row that changed nothing
_LOOKS = 2            # at the page after a gift, before it is said to have changed nothing


@dataclass(frozen=True)
class AmityAtLeast:
    """This village's amity is at `grade` or above."""
    grade: str
    village: str = ""
    blue_gems: int = 0                # the most that may be spent on it; tokens are always allowed

    def __str__(self) -> str:
        return f"{self.grade} amity" + (f" at {self.village}" if self.village else "")


class GiftingActivity:
    name = "gifting"
    SERVES = ("village", "sub_menu:gifting", "sub_menu:barter")
    CAN_START = ("EXIT_BUILDING",)
    LEADS_TO = {"EXIT_BUILDING": "sea"}
    GOALS: tuple = (AmityAtLeast,)

    def __init__(self) -> None:
        self._tick_frame = None
        self._begin(None)

    def _begin(self, goal: Optional[AmityAtLeast]) -> None:
        self._goal = goal
        self._spent = 0               # blue gems, for this goal
        self._in_vain = self._looks = 0
        self._before = None           # (the page, the gift) when its button was pressed
        self.work_in_hand = None      # read by the dispatcher

    def on_tick_frame(self, frame) -> None:
        self._tick_frame = frame

    def on_dialog(self, dialog: Any, goal: Any) -> None:
        """None of them is this activity's to read: one a gift opened goes to `brain.work_dialogs`."""
        return None

    def back_from_the_work(self, state: Any) -> bool:
        return self._page(getattr(state, "frame", None))[0] is not None

    def work(self, goal: AmityAtLeast, state: Any) -> ActivityResult:
        where = getattr(state, "state", None) or getattr(state, "location", None)
        if where not in self.SERVES:
            return ActivityResult(UNRECOGNISED, {"state": where}, detail=f"not in a village ({where!r})")
        if goal != self._goal:
            self._begin(goal)
        frame = getattr(state, "frame", None)
        page, elements = self._page(frame)
        if page is None:
            if self.work_in_hand is not None:        # the question, or what is shown after it
                return self._result(UNRECOGNISED, "a gift is being given")
            return self._open(frame, elements)

        if self.work_in_hand is not None and not self._judge(page):
            return self._result(UNREAD, "the gift is not seen on the page yet")
        if amity_at_least(page.grade, goal.grade):
            return self._result(FINISHED, str(goal), amity_grade=page.grade, amity=page.points)
        if self._in_vain >= _TRIES:
            return self._blocked("the gifts change nothing")
        return self._give(page)

    @staticmethod
    def _page(frame) -> tuple:
        from vision.omniparser import parse_fast_cached
        elements = list(parse_fast_cached(frame)) if frame is not None else []
        return read_gifting_page(frame, elements), elements

    def _open(self, frame, elements) -> ActivityResult:
        from actions import ui
        from vision.region_detectors.left_menu import detect_left_menu
        menu = detect_left_menu(elements, frame.width, frame.height, frame=frame) if elements else None
        item = menu.find("Gifting") if menu else None
        if item is None:
            return self._result(UNREAD, "no Gifting in the village's menu")
        if item.get("is_locked"):
            return self._blocked("the village takes no gifts now")
        if item.get("is_selected"):
            return self._result(UNREAD, "the Gifting page is up and cannot be read")
        ui.tap_element(item, why="village → Gifting", dwell="dialog")
        return self._result(WORKING, did="opened Gifting")

    def _give(self, page) -> ActivityResult:
        """Press the one gift that may be paid for."""
        from actions import ui
        from brain.work_dialogs import WorkInHand
        left = self._goal.blue_gems - self._spent
        gems = [g for g in page.gifts if g.paid_in == BLUE_GEM]
        gift = next((g for g in page.gifts if g.paid_in == TOKEN), None)
        if gift is None and gems:
            if any(g.price is None for g in gems):
                return self._result(UNREAD, "the price in blue gems is not read")
            # THE LARGEST THAT FITS: the gift "to maximum" is one gift, and what it gives over the
            # grade is what the rounds after it may take away again.
            gift = max((g for g in gems if g.price <= left), key=lambda g: g.price, default=None)
            if gift is None:
                return self._blocked(f"a gift costs {min(g.price for g in gems):,} blue gems and "
                                     + (f"{left:,} may still be spent" if self._goal.blue_gems
                                        else "the command allows none"))
        if gift is None:
            return self._blocked("no gift can be given" if not page.gifts else
                                 "the gifts are paid in " + ", ".join(sorted({g.paid_in for g in page.gifts}))
                                 + ", which the bot does not pay")
        if gift.paid_in == TOKEN:
            pays, only = f"{gift.price or 'the'} Friendship Token(s)", "No gems of any colour, and no ducats"
        else:
            self._spent += gift.price                # counted before it is confirmed: a restart in
            pays, only = f"{gift.price:,} blue gems", "Never red gems, and not one blue gem more"    # between pays once
        self.work_in_hand = WorkInHand(
            name=f"give a village gift for {gift.paid_in}s",
            need=(f"give {self._goal.village or 'this village'} the gift that was just chosen, for {pays}, "
                  f"to raise its amity. It is {page.grade} now, {page.points:,}, and has to become "
                  f"{self._goal.grade}. The work is done when the gift is confirmed and whatever the "
                  "game shows after it is closed."),
            may_spend=f"{pays}. {only}",
            paid_in=gift.paid_in)
        self._before, self._looks = (page, gift), 0
        logger.info(f"[gifting] {page.grade} {page.points:,}: a gift for {pays}")
        ui.tap_element(gift.button, why=f"give a gift for {pays}")
        owned_state.changed(owned_state.PLACE)
        return self._result(WORKING, did=f"chose a gift for {pays}")

    def _judge(self, page) -> bool:
        """Back on the page: did the amity rise? False: too early to say."""
        was, gift = self._before
        given = page.points > was.points
        self._looks += 1
        if not given and self._looks < _LOOKS and not self.work_in_hand.given_up:
            return False
        paid = None if None in (was.blue_gems, page.blue_gems) else was.blue_gems - page.blue_gems
        price = gift.price if gift.paid_in == BLUE_GEM else 0
        if not given and paid == 0:
            self._spent -= price                     # the bar at the top says nothing was paid
        elif paid is not None and paid > price:
            logger.warning(f"[gifting] {paid:,} blue gems are gone, and the price read was {price:,}")
            self._spent += paid - price
        self._in_vain = 0 if given else self._in_vain + 1
        self.work_in_hand.done, self.work_in_hand = given, None
        logger.info(f"[gifting] amity {was.points:,} -> {page.points:,} ({page.grade}), "
                    f"{self._spent:,} blue gems spent")
        return True

    def _blocked(self, why: str) -> ActivityResult:
        return self._result(BLOCKED, why, stopped_because=why)

    def _result(self, status: str, detail: str = "", **seen) -> ActivityResult:
        return ActivityResult(status, {"blue_gems_spent": self._spent, **seen},
                              detail=detail or str(self._goal))
