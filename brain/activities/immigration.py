"""The Immigration Office: where a canal is used.

Suez, Port Said, Panama and Portobelo have one. Everything is on its landing page: the ports the
canal joins, `Add Trade Goods`, and `Use Canal`, which asks `Use the canal?` with the fees. The
first crossing of the day is free, then it is tickets, ducats or a blue gem, and after that RED
GEMS (user, 2026-12-26), which are real money and are never paid.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from loguru import logger

from brain.activities.port import screens_of
from brain.dispatcher import (BLOCKED, FINISHED, UNREAD, UNRECOGNISED, WORKING, ActivityResult)
from vision.omniparser import parse_fast_cached
from vision.region_detectors.canal_office import (BLUE_GEM, FREE, GOLD, read_canal_card,
                                                  read_canal_question)

_MAY_PAY = (FREE, GOLD, BLUE_GEM)     # a fee that is none of these is refused, unread ones too
_TICKS = 2                            # taps on `Add Trade Goods` before it is called stuck


@dataclass(frozen=True)
class UseCanal:
    """Be at `to`, the other end of the canal whose Immigration Office is in this port."""
    to: str
    dry_run: bool = False             # everything up to the last card, which is then cancelled

    def __str__(self) -> str:
        return f"cross the canal to {self.to}" + (" (dry run)" if self.dry_run else "")


class ImmigrationActivity:
    name = "immigration office"
    SERVES = screens_of("immigration office")
    CAN_START = ("EXIT_BUILDING",)
    LEADS_TO = {"EXIT_BUILDING": "port_overworld"}
    GOALS: tuple = (UseCanal,)

    def __init__(self) -> None:
        self._tick_frame = None
        self._ticks = 0

    def on_tick_frame(self, frame) -> None:
        self._tick_frame = frame

    def work(self, goal: UseCanal, state: Any) -> ActivityResult:
        where = getattr(state, "state", None) or getattr(state, "location", None)
        if where not in self.SERVES:
            return ActivityResult(UNRECOGNISED, {"state": where}, detail=f"not in the office ({where!r})")
        self._tick_frame = frame = getattr(state, "frame", None)
        elements = list(parse_fast_cached(frame))
        if read_canal_question(frame, elements) is not None:
            return self._answer(goal, elements)
        card = read_canal_card(frame, elements)
        if card is None:
            return ActivityResult(UNREAD, {}, detail="the canal card is not read")
        if card.here == goal.to:
            return ActivityResult(FINISHED, {"did": "nothing: already across"}, detail=str(goal))
        if card.there != goal.to:
            return self._blocked(f"the canal here goes to {card.there}, not {goal.to}")
        from actions import ui
        if not card.ticked and card.cargo != 0:
            # WITHOUT THE TICK THE CARGO STAYS BEHIND, so the fleet crosses unticked only with none
            # aboard, when the box cannot be ticked. A load not read counts as cargo.
            if self._ticks >= _TICKS:
                self._ticks = 0
                return self._blocked("Add Trade Goods will not stay ticked, and the cargo would "
                                     "be left behind")
            self._ticks += 1
            ui.tap_at(*card.tick_at, why="Add Trade Goods, beside its words")
            return ActivityResult(WORKING, {"did": "ticked Add Trade Goods"}, detail=str(goal))
        self._ticks = 0
        ui.tap_element(card.use, why=str(goal))
        return ActivityResult(WORKING, {"did": "tapped Use Canal"}, detail=str(goal))

    def on_dialog(self, dialog: Any, goal: Any) -> Optional[ActivityResult]:
        """`Use the canal?` is ours; anything else is the dispatcher's."""
        if not isinstance(goal, UseCanal) or self._tick_frame is None:
            return None
        elements = list(parse_fast_cached(self._tick_frame))
        if read_canal_question(self._tick_frame, elements) is None:
            return None
        return self._answer(goal, elements)

    def _answer(self, goal: UseCanal, elements) -> ActivityResult:
        from actions import ui
        card = read_canal_question(self._tick_frame, elements)
        logger.info(f"[canal] {goal}: the fees are {list(card.fees) or 'not read'}")
        refused = [f for f in card.fees if f not in _MAY_PAY]
        if refused or not card.fees:
            ui.tap_element(card.cancel, why="the canal's fee is not one the bot may pay")
            return self._blocked("the canal's fee is " + (", ".join(refused) or "not read")
                                 + ", which the bot does not pay")
        if goal.dry_run:
            ui.tap_element(card.cancel, why="dry run: not crossing")
            return ActivityResult(FINISHED, {"did": "cancelled (dry run)", "fees": card.fees})
        ui.tap_element(card.ok, why=str(goal))
        # CONFIRMED, NOT ACROSS: whoever asked reads the port's name next.
        return ActivityResult(FINISHED, {"did": "confirmed the crossing", "fees": card.fees},
                              detail=str(goal))

    @staticmethod
    def _blocked(why: str) -> ActivityResult:
        return ActivityResult(BLOCKED, {"stopped_because": why}, detail=why)
