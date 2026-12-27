"""The Bureau: hold a port's investment points where the goal says they should be.

INVESTING IS A GOAL LIKE ANY OTHER (user, 2026-12-12: *"at each step there are different goals,
like buy 200 iron. Investment is the same, it is a goal, so if something interrupts it, that is
fine, the goal does not change, and the bot knows it needs to be done in the Bureau ... a subloop
can get stuck, but the dispatcher will not"*). `run_invest.py` used to run its own loop in here,
with its own capture, its own notice handling and its own way of giving up.

Now `Invest(2000)` says what must be TRUE and this activity takes ONE step toward it, then
returns. Everything between two steps is the dispatcher's: a level-up window, the idle lock, a
card nobody asked for, a wrong building. It routes back to the Bureau because that is where
this goal is served, and the next step re-reads the page and goes on from what it finds.

WHAT IS REMEMBERED BETWEEN STEPS is what the dialog covers: the holding read before it opened.
It dies on leaving the Bureau, which is seen as standing on the landing page again — so a goal
resumed after a detour reads the port before it sizes a payment.

The decision is `brain.invest_leg.next_step`; what to pay is `brain.investment`. This module
only reads the screen for them and taps what they choose. The COMMIT is gated on what the
DIALOG says it will buy, and nothing else in the bot may press that button
(`brain.game_rules` refuses the invest dialog by name).
"""
from __future__ import annotations

import re
import types
from dataclasses import dataclass, replace
from typing import Any, Optional

import numpy as np
from loguru import logger

from actions import ui
from actions.adb_actions import the_game_is_in_front
from brain.activities.port import screens_of
from brain.dispatcher import (ActivityResult, BLOCKED, FINISHED, UNREAD, UNRECOGNISED, WORKING)
from brain.invest_leg import (CLOSE_DIALOG, COMMIT, DONE, LOST, NO_CHANGE, OPEN_DIALOG,
                              SET_AMOUNT, SET_MIN, UNREADABLE, Seen, Step, next_step, verify)
from brain.investment import (DEFAULT_TARGET, DUCAT_RESERVE, SUCCESS, Reading, judge,
                              plan_payment, points_to_aim_for)
from vision.omniparser import parse_fast_cached
from vision.overlay import detect_overlay
from vision.region_detectors.invest_dialog import (read_invest_dialog, read_point_goal,
                                                   read_weekly_drop)

_CATEGORIES = ("Industry", "Commerce", "Military")   # the panel's order, top to bottom
_DIGITS = re.compile(r"^[\d,.]+$")
_BAR_NUMBERS = 4                     # in the top bar: ducats, blue gems, red gems, contribution
_MAX_NO_CHANGE = 3        # the same step swallowed this many times is a fact to report


@dataclass(frozen=True)
class Invest:
    """This port holds at least `target` points, falling by no more than 5% a week.

    `dry_run` does everything except the payment: it closes the filled-in dialog instead.
    `port` says WHICH port's goal this is when a run has several. What the activity remembers
    belongs to one port, so the next port has to be another goal.
    """
    target: int = DEFAULT_TARGET
    dry_run: bool = False
    port: str = ""

    def __str__(self) -> str:
        return (f"hold {self.target:,} investment points {'at ' + self.port if self.port else 'here'}"
                + (" (dry run)" if self.dry_run else ""))


def _is_gold(p):
    """Gold by RED-MINUS-BLUE, not by an absolute blue ceiling.

    The dialog's commit button fills rgb(243,213,67) and the category buttons a much paler
    rgb(231,204,149) — a `b < 120` test passes the first and rejects the second entirely,
    which is why a pixel scan found no buttons at all on 2026-10-07. Against the panel they
    sit on, r-b is 82 for a pale button and 5 for white and for grey, so one test covers both
    renderings. Same discriminator the investment pills use.
    """
    return (p[:, 0] - p[:, 2] > 40) & (p[:, 0] > 180)


def _gold_bands(frame, x_lo=None, x_hi=None, min_frac: float = 0.55, min_h: int = 40):
    """The panel's gold buttons found by PIXELS, for when the parse emits nothing there.

    Live 2026-10-07 OmniParser returned the right panel's dev numbers and chevrons but
    neither `Industry LV 10` nor any `Invest` — repeatedly, not as a flake — while all three
    buttons were plainly on screen. An element that is not in the parse cannot be tapped
    through the parse.

    Returns (x1, y1, x2, y2) per band, top to bottom.
    """
    arr = np.asarray(frame.convert("RGB")).astype(int)
    h, w = arr.shape[:2]
    lo = int(w * 0.70) if x_lo is None else max(0, int(x_lo))
    hi = int(w * 0.98) if x_hi is None else min(w, int(x_hi))
    strip = arr[:, lo:hi]
    frac = _is_gold(strip.reshape(-1, 3)).reshape(strip.shape[:2]).mean(1)
    out, start = [], None
    for y in range(h):
        on = frac[y] >= min_frac
        if on and start is None:
            start = y
        elif not on and start is not None:
            if y - start >= min_h:
                row = _is_gold(arr[(start + y) // 2, lo:hi])
                xs = np.flatnonzero(row)
                if xs.size:
                    out.append((lo + int(xs[0]), start, lo + int(xs[-1]), y - 1))
            start = None
    return out


def _close_dialog(frame, elements, overlay, why: str) -> bool:
    """Close the dialog with ITS OWN close X, never with Back.

    Live 2026-10-07 a Back pressed here to "get back to a readable panel" did not close the
    dialog — it left the game altogether, onto the Android home screen. That is the rule this
    project already wrote down: a primitive never presses Back to make the screen match its
    expectation, because Back is context-dependent and the context is exactly what is in
    doubt. The X is a control that can be FOUND, and finding it is the check.
    """
    x1, y1, x2, y2 = overlay.bbox
    best = None
    for e in elements:
        try:
            b = (int(e.x1), int(e.y1), int(e.x2), int(e.y2))
        except (TypeError, ValueError):
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        if not (20 <= w <= 90 and 20 <= h <= 90):
            continue                                  # the X is a small square icon
        # THE X OVERHANGS THE CARD. It is drawn ON the top border, so it sits ABOVE the
        # measured extent — live 2026-10-07 the X was at y=77 against a bbox top of y=98 and
        # a 20px allowance missed it by one pixel, leaving the dialog open.
        if not (x2 - 160 <= b[0] <= x2 and y1 - 60 <= b[1] <= y1 + 90):
            continue                                  # top-right corner of THIS dialog
        # NEAREST THE CORNER, not right-most. Right-most picked a candidate beyond the card's
        # own edge, which `_refuse_if_blocked` then correctly refused as outside the modal —
        # a tap there would have dismissed the dialog rather than pressed its control.
        d = (b[0] - x2) ** 2 + (b[1] - y1) ** 2
        if best is None or d < best[0]:
            best = (d, b)
    best = best[1] if best else None
    if best is None:
        logger.warning("[invest] no close X on this dialog — leaving it open")
        return False
    el = types.SimpleNamespace(label="close X", x1=best[0], y1=best[1], x2=best[2], y2=best[3])
    return ui.tap_element(el, why=why, dwell="dialog", frame=frame)


def _category_button(frame, elements, name: str):
    """The gold `Invest` belonging to a NAMED category, not the topmost one.

    Live 2026-10-07 taking the first button by position opened Commerce while the log said
    Industry: in this rotation the panel sits at different heights. Identify by association —
    what the row says — never by where it happens to be (`identify-by-association`).
    """
    # THE MEASURED BAND WINS OVER THE PARSE. OmniParser is generic about BOUNDARIES
    # (docs/game_element_detection.md), and live 2026-10-07 it offered an `Invest` box centred
    # at y383 while the button ran y398-458 — the tap landed on the row's `>` chevron and
    # opened `Development LV Perks` instead. The gold band is the button itself.
    #
    # ONLY WHEN ALL THREE ARE VISIBLE, because that is what makes their order mean anything:
    # two bands could be Industry+Commerce or Commerce+Military, and taking the first is the
    # guess that silently opened Commerce when Industry was asked for.
    bands = _gold_bands(frame)
    if len(bands) != len(_CATEGORIES) or name not in _CATEGORIES:
        return None
    b = bands[_CATEGORIES.index(name)]
    return b, types.SimpleNamespace(label=f"{name} Invest", x1=b[0], y1=b[1], x2=b[2], y2=b[3])


def _front_card(frame):
    """The dialog card in front, or None when nothing dims the screen. A brown title bar
    alone is not enough — the Invest panel's own header is one — so the dim decides."""
    from actions.ui import chrome_is_dimmed
    from vision.region_detectors.dialog import card_from_bar, find_title_bars
    if not chrome_is_dimmed(frame):
        return None
    cards = [c for c in (card_from_bar(frame, b) for b in find_title_bars(frame)) if c]
    w, h = frame.size
    mid = [c for c in cards if c[0] <= w // 2 <= c[2] and c[1] <= h // 2 <= c[3]]
    return min(mid, key=lambda c: (c[2] - c[0]) * (c[3] - c[1])) if mid else None


def _min_button(elements, field_box):
    """The `Min` belonging to THIS row: on the field's own line, left of it. Every row has
    one, so it is identified by the row it sits on, never by being the first `Min` found."""
    fy1, fy2 = field_box[1], field_box[3]
    best = None
    for e in elements:
        if (getattr(e, "label", "") or "").strip().lower() != "min":
            continue
        try:
            b = (int(e.x1), int(e.y1), int(e.x2), int(e.y2))
        except (TypeError, ValueError):
            continue
        cy = (b[1] + b[3]) // 2
        if fy1 <= cy <= fy2 and b[2] <= field_box[0] + 20:
            if best is None or b[2] > best[0][2]:       # the one nearest the field
                best = (b, e)
    return best[1] if best else None


def _read_ducats(elements, frame=None):
    """The top bar's ducat balance. Unreadable means DO NOT SPEND DUCATS — the reserve is
    returned, so `plan_payment` finds nothing spendable above it and reaches for certificates
    only. A guess here would size an irreversible payment."""
    best = _ducats_seen(elements, frame)
    return best if best and best > DUCAT_RESERVE else DUCAT_RESERVE


def _ducats_seen(elements, frame=None):
    """The top bar's ducat balance as read, or None — the success check's reading.

    THE FIRST OF FOUR NUMBERS: ducats, blue gems, red gems, contribution. With one missing nobody
    can say which is which, so the bar is read again on its own. It used to be the largest number,
    and at Elmina, where the parse dropped the ducats, that was the 112,017 blue gems (live
    2026-12-13): 99.8M paid, reported as deeds.
    """
    values = _bar_numbers(elements)
    if len(values) < _BAR_NUMBERS and frame is not None:
        values = _bar_numbers(parse_fast_cached(
            frame.crop((frame.width // 2, 0, frame.width, 96))))
    return values[0] if len(values) >= _BAR_NUMBERS else None


def _bar_numbers(elements):
    """The numbers in the top bar, left to right."""
    found = []
    for e in elements:
        lab = (getattr(e, "label", "") or "").strip()
        try:
            x1, y1 = int(e.x1), int(e.y1)
        except (TypeError, ValueError):
            continue
        if y1 > 90 or not _DIGITS.match(lab):
            continue
        found.append((x1, int(re.sub(r"[^\d]", "", lab) or 0)))
    return [v for _, v in sorted(found)]


def _invest_menu_item(frame, elements):
    """The Bureau's left-menu `Invest`, or None.

    FOUND, NOT REMEMBERED: the left column is clustered by `detect_left_menu`, so the
    `Invest` on a category row or the dialog's commit cannot be taken for it. Measured on the
    2026-12-08 Manila recording: the Bureau's landing page lists `Invest` at (199,160); on the
    Invest page itself the lit item is not returned, and the holding reads instead.

    When no row reads `Invest`, each is read again without its star, which can be taken for a
    letter (`AInvest`, Makassar 2026-12-26).
    """
    from vision.region_detectors.left_menu import detect_left_menu, text_after_the_star
    try:
        menu = detect_left_menu(elements, frame.width, frame.height, frame=frame)
    except Exception as exc:                       # noqa: BLE001 — a miss is a refusal
        logger.debug(f"[invest] left-menu read failed: {exc}")
        return None
    rows = [item if isinstance(item, dict) else vars(item)
            for item in (getattr(menu, "items", None) or [])]
    rows = [d for d in rows if not d.get("is_selected")]
    found = next((d for d in rows if (d.get("label") or "").strip().lower() == "invest"), None)
    if found is None:
        found = next((d for d in rows
                      if text_after_the_star(frame, d["bbox"]).strip().lower() == "invest"), None)
        if found is not None:
            logger.info(f"[invest] the menu's {found['label']!r} is `Invest` without its star")
    if found is None:
        return None
    x1, y1, x2, y2 = found["bbox"]
    return types.SimpleNamespace(label="Invest (menu)", x1=x1, y1=y1, x2=x2, y2=y2)


class BureauActivity:
    """The Bureau's Invest page. One step toward `Invest`, then back to the dispatcher."""

    name = "bureau"
    SERVES = screens_of("bureau")
    CAN_START = ("EXIT_BUILDING",)
    LEADS_TO = {"EXIT_BUILDING": "port_overworld"}
    GOALS: tuple = (Invest,)

    def __init__(self) -> None:
        self._goal: Optional[Invest] = None
        self._s: dict = {}                       # see `_start`
        self._tick_frame = None

    # ── the two entry points ─────────────────────────────────────────────────
    def work(self, goal: Invest, state: Any) -> ActivityResult:
        where = getattr(state, "state", None) or getattr(state, "location", None)
        if where not in self.SERVES:
            return ActivityResult(UNRECOGNISED, {"state": where},
                                  detail=f"not in the Bureau ({where!r})")
        self._tick_frame = getattr(state, "frame", None)
        return self._step(goal)

    def on_tick_frame(self, frame) -> None:
        """This step's frame, handed over before `on_dialog`."""
        self._tick_frame = frame

    def on_dialog(self, dialog: Any, goal: Any) -> Optional[ActivityResult]:
        """The invest dialog and its keypad are ours; anything else is the dispatcher's."""
        if not isinstance(goal, Invest) or self._tick_frame is None:
            return None
        from actions.market_actions import detect_keypad_grid
        frame = self._tick_frame
        els = list(parse_fast_cached(frame))
        if not (read_invest_dialog(els, frame=frame).rows
                or detect_keypad_grid(frame, els).get("enter")):
            return None
        return self._step(goal)

    # ── one step ─────────────────────────────────────────────────────────────
    def _start(self, goal: Invest) -> None:
        if goal != self._goal:
            self._goal, self._s = goal, {}

    def _forget_the_page(self) -> None:
        """What was read off the Invest page, dropped. `need` above all: without it a dialog
        is closed and the holding read again, so nothing is paid on an old reading. What to
        aim for and the readings the run is judged by are about the PORT, and stay."""
        for stale in ("last_step", "need", "held", "stuck"):
            self._s.pop(stale, None)

    def _did(self, what: str, **seen) -> ActivityResult:
        return ActivityResult(WORKING, {"did": what, **seen}, detail=str(self._goal))

    def _unread(self, why: str) -> ActivityResult:
        return ActivityResult(UNREAD, {}, detail=why)

    def _blocked(self, why: str) -> ActivityResult:
        return ActivityResult(BLOCKED, {"stopped_because": why, **self._outcome()}, detail=why)

    def _outcome(self) -> dict:
        """What this port's goal came to, for whoever asked for it."""
        before, after = self._s.get("before"), self._s.get("after")
        if before is None or after is None:
            return {}
        spent = (None if None in (before.ducats, after.ducats)
                 else max(0, before.ducats - after.ducats))
        return {"verdict": self.verdict(), "before": before.points, "points": after.points,
                "ducats_spent": spent}

    def _step(self, goal: Invest) -> ActivityResult:
        self._start(goal)
        s, frame = self._s, self._tick_frame
        els = list(parse_fast_cached(frame))
        overlay = detect_overlay(frame, els)
        modal = overlay.kind == "modal" and overlay.bbox is not None
        if not modal:
            # THE SCRIM IS THE EVIDENCE (docs/dialogs_are_windows.md). Live 2026-12-11 the
            # invest dialog with a keypad over it read as `dark`, not `modal`; the panel behind
            # stayed legible through the dim, so the leg read 1,000 points and hunted for a
            # category button under the dialog. A dimmed screen with a dialog card IS a dialog.
            card = _front_card(frame)
            if card is not None:
                overlay, modal = types.SimpleNamespace(kind="modal", bbox=card), True

        # A KEYPAD AT THE START OF A STEP WAS LEFT OPEN — a SET_AMOUNT types and presses Enter
        # within its own step. It is the bot's own dialog, so it is completed, not dismissed:
        # Enter only fills the row, which the next step re-reads and retypes if wrong. Nothing
        # is spent until the dialog's own Invest, which stays gated on the resulting total.
        from actions.market_actions import detect_keypad_grid
        keypad = detect_keypad_grid(frame, els)
        if keypad.get("enter"):
            x, y = keypad["enter"]
            ui.tap_element(types.SimpleNamespace(label="keypad Enter", x1=x - 30, y1=y - 30,
                                                 x2=x + 30, y2=y + 30),
                           why="invest: complete a keypad left open", dwell="dialog",
                           frame=frame)
            s["last_step"] = None
            return self._did("completed a keypad left open")

        held, _goal = read_point_goal(els)
        dialog = read_invest_dialog(els, frame=frame) if modal else None
        drop = None if modal else read_weekly_drop(els, held)

        if not modal and held is None:
            # THE BUREAU'S LANDING PAGE does not show the holding; the Invest page is one menu
            # tap away. Standing here means we have just come in, so what was read before is
            # from another visit.
            item = _invest_menu_item(frame, els)
            if item is None:
                return self._unread("cannot see what this port holds")
            self._forget_the_page()
            ui.tap_element(item, why="invest: open the Bureau's Invest page", frame=frame)
            return self._did("opened the Invest page")
        if modal and not dialog.rows:
            return self._unread("a dialog is up and it does not read as the invest dialog")

        # HOLD THE LAST ACTION TO WHAT IT PROMISED (Guiding Principle #9).
        last = s.get("last_step")
        if last is not None:
            verdict, why = verify(last, Seen(in_game=the_game_is_in_front(), modal=modal,
                                             held=held, dialog=dialog),
                                  target=s.get("aim", goal.target))
            logger.info(f"[verify] {last.action} -> {verdict}: {why}")
            if verdict == LOST:
                self._forget_the_page()
                return self._unread(why)
            s["stuck"] = s.get("stuck", 0) + 1 if verdict == NO_CHANGE else 0
            if s["stuck"] >= _MAX_NO_CHANGE:
                return self._blocked(f"{last.action} changed nothing {_MAX_NO_CHANGE} times: "
                                     f"{why}")

        # THE DIALOG COVERS THE PANEL THAT HOLDS THIS NUMBER, so the need is measured while
        # nothing is over it and carried through the dialog. After a commit it is dropped:
        # acting is what makes a reading stale, so the next read is the verification.
        if not modal:
            s["held"] = held
            s.pop("committed", None)          # this reading IS the look a payment asks for
            # WHAT TO REACH IS SETTLED ONCE, at the first look that can say. Settled again
            # after a commit, a drop that did not move would ask for one more point forever.
            aim = s.get("aim") or points_to_aim_for(held, goal.target, drop)
            seen = Reading(points=held, ducats=_ducats_seen(els, frame), drop=drop)
            s["after"] = seen
            if aim is not None:
                s["aim"], s["need"] = aim, max(0, aim - held)
                # The success check's readings: the first clean look is BEFORE, the latest AFTER.
                s.setdefault("before", seen)
        elif s.pop("committed", False) or s.get("need") is None:
            # PAID, so the port has to be looked at — or a dialog NOBODY MEASURED FOR, left
            # open by an earlier run. Either way: close it and read the panel it covers.
            s["need"] = None
            if not _close_dialog(frame, els, overlay, "invest: close the dialog to read what "
                                                      "the port holds"):
                return self._unread("no close X on the invest dialog")
            s["last_step"] = Step(CLOSE_DIALOG)
            return self._did("closed the invest dialog")

        before = s.get("before")
        if before is not None and before.ducats is None and not s.get("ever_committed"):
            # THE BALANCE WAS NOT IN THAT FIRST PARSE, and nothing has been paid since, so this one
            # is the same. Without it Odesa, 4 -> 2,004, was reported as unreadable and counted as a
            # failure (live 2026-12-17).
            s["before"] = replace(before, ducats=_ducats_seen(els, frame))

        inventory = {}
        for key, name in (("bronze", "Bronze"), ("silver", "Silver"), ("gold", "Gold")):
            row = dialog.row(name) if dialog else None
            if row and row.available is not None:
                inventory[key] = row.available
                if not s.get("ever_committed"):
                    # Every look before the commit adds what it read: a row one parse drops
                    # another one returns.
                    s.setdefault("deeds_before", {}).setdefault(key, row.available)

        # Size the payment from the last holding read with NOTHING covering the panel. Inside
        # the dialog that number is not visible, and 0 would over-buy by the whole holding.
        aim = s.get("aim", goal.target)
        payment = plan_payment(held if held is not None else s.get("held", 0), inventory,
                               ducats=_read_ducats(els, frame), target=aim)
        step = next_step(held=held, payment=payment, dialog=dialog, target=aim, drop=drop,
                         need=s.get("need"), deeds_known=bool(dialog), held_before=s.get("held"))
        logger.info(f"[invest] held={held} drop={drop}% modal={modal} → {step.action}: "
                    f"{step.why}")

        if step.action == UNREADABLE:
            return self._unread(step.why)
        if step.action == DONE:
            return ActivityResult(FINISHED, {**self._outcome(), "points": held, "drop": drop,
                                             "stopped_because": step.why}, detail=str(goal))
        if step.action == OPEN_DIALOG:
            el = _category_button(frame, els, "Industry")
            if el is None:
                # A FAILED LOOK IS NOT A CONCLUSION: guessing the topmost button instead is
                # what silently opened Commerce on 2026-10-07.
                return self._unread("Industry's Invest button was not in this parse")
            ui.tap_element(el[1], why="invest: open the category dialog", dwell="dialog",
                           frame=frame)
            s["last_step"] = step
            return self._did("opened the invest dialog", points=held)
        if step.action == SET_MIN:
            btn = _min_button(els, dialog.row(step.row).field_box)
            if btn is None:
                return self._unread(f"no Min on the {step.row} row in this parse")
            ui.tap_element(btn, why=f"invest: {step.why}", dwell="dialog", frame=frame)
            s["last_step"] = step
            return self._did(f"set {step.row} to its minimum")
        if step.action == SET_AMOUNT:
            return self._type_amount(step, dialog.row(step.row).field_box, frame)
        if step.action == COMMIT:
            return self._commit(step, frame, els, overlay)
        return self._blocked(step.why)

    def _type_amount(self, step: Step, box, frame) -> ActivityResult:
        field = types.SimpleNamespace(label=step.row, x1=box[0], y1=box[1], x2=box[2],
                                      y2=box[3])
        from actions.market_actions import type_quantity_on_keypad
        # Reads the display back and presses Enter ONLY when it matches, which otherwise
        # leaves nothing committed. A SWALLOWED TAP, usually: `verify` reads the row on the
        # next step and bounds the retries.
        if not (ui.tap_element(field, why=f"invest: open the keypad for {step.row}",
                               dwell="dialog", frame=frame)
                and type_quantity_on_keypad(step.amount)):
            logger.warning(f"[invest] could not type {step.amount} — nothing committed")
        self._s["last_step"] = step
        return self._did(f"set {step.row} to {step.amount}")

    def _commit(self, step: Step, frame, els, overlay) -> ActivityResult:
        # THE COMMIT IS THE LOWEST GOLD BAND INSIDE THE DIALOG — at its foot, under the
        # totals. Found by pixels because the parse does not reliably emit it, with a lower
        # floor because the button is narrower than the card (25% of its width).
        x1, y1, x2, y2 = overlay.bbox
        bands = [b for b in _gold_bands(frame, x_lo=x1, x_hi=x2, min_frac=0.15)
                 if b[1] >= y1 and b[3] <= y2]
        if not bands:
            return self._unread("no Invest button inside the invest dialog")
        if self._goal.dry_run:
            logger.info(f"[invest] DRY RUN — would commit {step.expect:,} points by tapping "
                        f"{bands[-1]}")
            # Never leave a filled-in dialog behind: one tap on it spends what was staged.
            if not _close_dialog(frame, els, overlay,
                                 "invest: dry run over — close without paying"):
                return self._unread("no close X on the invest dialog")
            return ActivityResult(FINISHED, {"would_hold": step.expect,
                                             "stopped_because": "dry run — nothing paid"},
                                  detail=str(self._goal))
        b = bands[-1]
        ui.tap_element(types.SimpleNamespace(label="Invest (commit)", x1=b[0], y1=b[1],
                                             x2=b[2], y2=b[3]),
                       why=f"invest: commit {step.expect:,} points", dwell="dialog",
                       frame=frame)
        self._s.update(committed=True, ever_committed=True, last_step=step)
        self._s.pop("after", None)            # what the port holds now has to be LOOKED at
        return self._did(f"committed {step.expect:,} points")

    # ── was it worth it ──────────────────────────────────────────────────────
    def verdict(self) -> Optional[str]:
        """THE RUN IS JUDGED BY THE WORLD, not by how the goal ended (Principle #8): what the
        port and the purse held before and hold now, and whether the rules were kept. None
        when there is no clean reading to judge by."""
        before, after = self._s.get("before"), self._s.get("after")
        if before is None or after is None:
            logger.error("[invest] RESULT unreadable — no clean reading "
                         + ("before the run" if before is None else "since the commit"))
            return None
        before = Reading(before.points, before.ducats, self._s.get("deeds_before"),
                         before.drop)
        j = judge(before, after, target=self._goal.target, reserve=DUCAT_RESERVE)
        (logger.success if j.verdict == SUCCESS else logger.error)(
            f"[invest] RESULT {j.verdict}: {j.why}")
        for u in j.unchecked:
            logger.warning(f"[invest] not checked: {u}")
        return j.verdict
