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
                              NO_CHANGE, OPEN_DIALOG, SET_AMOUNT, Seen, Step, next_step,
                              verify)
from brain.investment import DEFAULT_TARGET, DUCAT_RESERVE, plan_payment
from vision.omniparser import parse_fast_cached
from vision.overlay import detect_overlay
from vision.region_detectors.invest_dialog import read_invest_dialog, read_point_goal

_GOLD_MIN = 0.15          # a gold control; the category buttons measure 35%, the commit 28%
_DIGITS = re.compile(r"^[\d,.]+$")


def _capture():
    return Image.open(io.BytesIO(subprocess.run(
        ["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout))


def _gold_fraction(arr, box):
    x1, y1, x2, y2 = box
    p = arr[y1:y2, x1:x2].reshape(-1, 3)
    if not p.size:
        return 0.0
    return float(((p[:, 0] > 200) & (p[:, 1] > 150) & (p[:, 2] < 120)).mean())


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
        if not (x2 - 140 <= b[0] <= x2 and y1 - 20 <= b[1] <= y1 + 90):
            continue                                  # top-right corner of THIS dialog
        if best is None or b[0] > best[0]:
            best = b
    if best is None:
        logger.warning("[invest] no close X on this dialog — leaving it open")
        return False
    import types
    el = types.SimpleNamespace(label="close X", x1=best[0], y1=best[1], x2=best[2], y2=best[3])
    return ui.tap_element(el, why=why, dwell="dialog", frame=frame)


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
    dialog = read_invest_dialog(els) if modal else None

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

    payment = plan_payment(held or 0, inventory, ducats=_read_ducats(els), target=target)
    step = next_step(held=held, payment=payment, dialog=dialog, target=target,
                     need=state.get("need"))
    logger.info(f"[invest] held={held} modal={modal} → {step.action}: {step.why}")

    if step.action in (DONE, BLOCKED):
        return step.action

    if step.action == OPEN_DIALOG:
        if modal:
            logger.warning("[invest] a modal is up but no invest dialog was read — waiting")
            return "wait"
        buttons = _invest_buttons(frame, els)
        if not buttons:
            logger.warning("[invest] no gold Invest button on this screen")
            return BLOCKED
        box, el = buttons[0]                      # topmost category: Industry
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
        buttons = [(b, e) for b, e in _invest_buttons(frame, els)
                   if overlay.bbox[0] <= b[0] and b[2] <= overlay.bbox[2]
                   and overlay.bbox[1] <= b[1] and b[3] <= overlay.bbox[3]]
        if not buttons:
            logger.error("[invest] no commit button INSIDE the dialog — refusing")
            return BLOCKED
        box, el = buttons[-1]                     # the dialog's own action, at its foot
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
    for n in range(a.max_ticks):
        logger.info(f"--- tick {n + 1} ---")
        r = tick(a.target, a.dry_run, state)
        if r == DONE:
            logger.success("[invest] done")
            return 0
        if r == BLOCKED:
            logger.error("[invest] blocked")
            return 1
    logger.error("[invest] out of ticks")
    return 1


if __name__ == "__main__":
    sys.exit(main())
