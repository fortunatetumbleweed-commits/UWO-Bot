#!/usr/bin/env python
"""Invest at the port the fleet is standing in, until it holds the target.

    python run_invest.py --dry-run     # everything except the commit
    python run_invest.py               # commits, gated on the dialog's own total

ONE ACTION PER TICK, re-perceiving in between (Guiding Principle #8 / #5). The sequence is
never written down: `brain.invest_leg.next_step` is asked the same three questions every tick
and answers with a single move, so a dialog that was already open, a swallowed tap or an
unexpected screen costs one tick rather than wedging a plan.

The commit is gated on what the DIALOG says it will buy, not on what this script computed.
"""
from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys

import numpy as np
from loguru import logger
from PIL import Image

from actions import ui
from actions.adb_actions import the_game_is_in_front
from brain.invest_leg import (BLOCKED, CLOSE_DIALOG, COMMIT, DONE, ELSEWHERE, LANDED, LOST,
                              NO_CHANGE, OPEN_DIALOG, SET_AMOUNT, UNREADABLE, Seen, Step,
                              next_step, verify)
from brain.investment import DEFAULT_TARGET, DUCAT_RESERVE, plan_payment
from vision.omniparser import parse_fast_cached
from vision.overlay import detect_overlay
from vision.region_detectors.invest_dialog import read_invest_dialog, read_point_goal

_GOLD_MIN = 0.15          # a gold control; the category buttons measure 35%, the commit 28%
_CATEGORIES = ("Industry", "Commerce", "Military")   # the panel's order, top to bottom
_DIGITS = re.compile(r"^[\d,.]+$")


def _capture():
    return Image.open(io.BytesIO(subprocess.run(
        ["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout))


def _is_gold(p):
    """Gold by RED-MINUS-BLUE, not by an absolute blue ceiling.

    The dialog's commit button fills rgb(243,213,67) and the category buttons a much paler
    rgb(231,204,149) — a `b < 120` test passes the first and rejects the second entirely,
    which is why a pixel scan found no buttons at all on 2026-10-07. Against the panel they
    sit on, r-b is 82 for a pale button and 5 for white and for grey, so one test covers both
    renderings. Same discriminator the investment pills use.
    """
    return (p[:, 0] - p[:, 2] > 40) & (p[:, 0] > 180)


def _gold_fraction(arr, box):
    x1, y1, x2, y2 = box
    p = arr[y1:y2, x1:x2].reshape(-1, 3)
    return float(_is_gold(p).mean()) if p.size else 0.0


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


def _invest_buttons(frame, elements):
    """Every gold control labelled `Invest`, with its box. The panel header is not gold."""
    arr = np.asarray(frame.convert("RGB")).astype(int)
    out = []
    for e in elements:
        if (getattr(e, "label", "") or "").strip().lower() != "invest":
            continue
        try:
            box = (int(e.x1), int(e.y1), int(e.x2), int(e.y2))
        except (TypeError, ValueError):
            continue
        if _gold_fraction(arr, box) >= _GOLD_MIN:
            out.append((box, e))
    return sorted(out, key=lambda b: b[0][1])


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
    import types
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
    import types
    return b, types.SimpleNamespace(label=f"{name} Invest", x1=b[0], y1=b[1], x2=b[2], y2=b[3])


def _read_ducats(elements):
    """The top bar's ducat balance. Unreadable means DO NOT SPEND DUCATS — the reserve is
    returned, so `plan_payment` finds nothing spendable above it and reaches for certificates
    only. A guess here would size an irreversible payment."""
    best = None
    for e in elements:
        lab = (getattr(e, "label", "") or "").strip()
        try:
            x1, y1 = int(e.x1), int(e.y1)
        except (TypeError, ValueError):
            continue
        if y1 > 90 or not _DIGITS.match(lab):
            continue
        v = int(re.sub(r"[^\d]", "", lab) or 0)
        if v > (best or 0):
            best = v
    return best if best and best > DUCAT_RESERVE else DUCAT_RESERVE


def tick(target: int, dry_run: bool, state: dict) -> str:
    frame = _capture()
    els = list(parse_fast_cached(frame))
    overlay = detect_overlay(frame, els)
    modal = overlay.kind == "modal" and overlay.bbox is not None

    held, _goal = read_point_goal(els)
    dialog = read_invest_dialog(els, frame=frame) if modal else None

    # VERIFY LAST TICK'S ACTION BEFORE CHOOSING THIS ONE (Guiding Principle #9). The loop
    # already re-perceived; what this adds is the comparison against what the action
    # promised. Without it, 2026-10-07's Back-out-of-the-game read as an unrelated
    # complaint about an unreadable panel.
    last = state.get("last_step")
    if last is not None:
        verdict, why = verify(last, Seen(in_game=the_game_is_in_front(), modal=modal,
                                         held=held, dialog=dialog), target=target)
        logger.info(f"[verify] {last.action} -> {verdict}: {why}")
        if verdict == LOST:
            logger.error(f"[verify] LOST after {last.action} — not repeating it")
            return BLOCKED
        if verdict == NO_CHANGE:
            state["stuck"] = state.get("stuck", 0) + 1
            if state["stuck"] >= 3:
                logger.error(f"[verify] {last.action} produced no change three times")
                return BLOCKED
        else:
            state["stuck"] = 0

    # THE DIALOG COVERS THE PANEL THAT HOLDS THIS NUMBER, so the need is measured while
    # nothing is over it and carried through the dialog phase. After a commit it is dropped:
    # acting is what makes a reading stale, so the next read is the verification.
    if not modal and held is not None:
        state["held"] = held
        state["need"] = max(0, target - held)
    if modal and state.pop("committed", False):
        _close_dialog(frame, els, overlay,
                      "invest: close the dialog to re-read what the port now holds")
        state["need"] = None
        state["last_step"] = Step(CLOSE_DIALOG)
        return "acted"

    # A dialog nobody measured for — left open by an earlier run, or opened by someone else.
    # Back out and read the panel rather than refusing: the condition is still answerable,
    # just not from in here.
    if modal and state.get("need") is None:
        if not _close_dialog(frame, els, overlay,
                             "invest: a dialog nobody measured for — close it and read "
                             "the panel"):
            return BLOCKED
        state["last_step"] = Step(CLOSE_DIALOG)
        return "acted"
    inventory = {}
    if dialog:
        for key, name in (("bronze", "Bronze"), ("silver", "Silver"), ("gold", "Gold")):
            row = dialog.row(name)
            if row and row.available is not None:
                inventory[key] = row.available

    # Size the payment from the last holding read with NOTHING covering the panel. Inside the
    # dialog that number is not visible, and `0` would over-buy by the port's whole holding.
    sizing = held if held is not None else state.get("held", 0)
    payment = plan_payment(sizing, inventory, ducats=_read_ducats(els), target=target)
    step = next_step(held=held, payment=payment, dialog=dialog, target=target,
                     need=state.get("need"))
    logger.info(f"[invest] held={held} modal={modal} → {step.action}: {step.why}")

    if step.action == UNREADABLE:
        logger.warning(f"[invest] {step.why} — looking again")
        return "wait"

    if step.action in (DONE, BLOCKED):
        return step.action

    if step.action == OPEN_DIALOG:
        if modal:
            logger.warning("[invest] a modal is up but no invest dialog was read — waiting")
            return "wait"
        found = _category_button(frame, els, "Industry")
        if found is None:
            # A FAILED LOOK IS NOT A CONCLUSION. OmniParser returns the three category rows
            # inconsistently — one tick had all of them, the next had none while the holding
            # read fine — so "no Industry button" means look again, not "there isn't one".
            # Guessing the topmost instead is what silently opened Commerce on 2026-10-07.
            logger.warning("[invest] Industry's button was not in this parse — looking again")
            return "wait"
        box, el = found
        ui.tap_element(el, why="invest: open the category dialog", dwell="dialog", frame=frame)
        state["last_step"] = step
        return "acted"

    if step.action == SET_AMOUNT:
        row = dialog.row(step.row)
        import types
        field = types.SimpleNamespace(label=step.row, x1=row.field_box[0], y1=row.field_box[1],
                                      x2=row.field_box[2], y2=row.field_box[3])
        if not ui.tap_element(field, why=f"invest: open the keypad for {step.row}",
                              dwell="dialog", frame=frame):
            return BLOCKED
        from actions.market_actions import type_quantity_on_keypad
        # Reads the display back and presses enter ONLY when it matches; returns False
        # without pressing enter otherwise, which leaves nothing committed.
        if not type_quantity_on_keypad(step.amount):
            logger.error(f"[invest] could not type {step.amount} — nothing committed")
            return BLOCKED
        state["last_step"] = step
        return "acted"

    if step.action == COMMIT:
        # INSIDE THE DIALOG, ALWAYS — the rule being that while a dialog is up the bot
        # operates its controls and nothing else. Found by pixels for the same reason the
        # category buttons are: the parse does not reliably emit it.
        x1, y1, x2, y2 = overlay.bbox
        # A lower coverage floor here: measured on this card the `Total Investment` strip
        # fills 48% of the dialog's width and the commit button only 25%, because the button
        # is narrower than the card. The commit is the LOWEST gold band — it sits at the
        # foot, under the totals, which is structural and does not depend on the threshold.
        bands = [b for b in _gold_bands(frame, x_lo=x1, x_hi=x2, min_frac=0.15)
                 if b[1] >= y1 and b[3] <= y2]
        if not bands:
            logger.error("[invest] no commit button INSIDE the dialog — refusing")
            return BLOCKED
        box = bands[-1]                           # the dialog's own action, at its foot
        import types
        el = types.SimpleNamespace(label="Invest (commit)", x1=box[0], y1=box[1],
                                   x2=box[2], y2=box[3])
        if dry_run:
            logger.info(f"[invest] DRY RUN — would commit {step.expect:,} points "
                        f"by tapping {box}")
            return DONE
        ui.tap_element(el, why=f"invest: commit {step.expect:,} points",
                       dwell="dialog", frame=frame)
        state["committed"] = True
        state["last_step"] = step
        return "acted"
    return "wait"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=DEFAULT_TARGET)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-ticks", type=int, default=12)
    a = ap.parse_args()

    state: dict = {}
    waits = 0
    for n in range(a.max_ticks):
        logger.info(f"--- tick {n + 1} ---")
        r = tick(a.target, a.dry_run, state)
        if r == DONE:
            logger.success("[invest] done")
            return 0
        if r == BLOCKED:
            logger.error("[invest] blocked")
            return 1
        waits = waits + 1 if r == "wait" else 0
        if waits >= 4:
            logger.error("[invest] four ticks in a row could not see what they needed")
            return 1
    logger.error("[invest] out of ticks")
    return 1


if __name__ == "__main__":
    sys.exit(main())
