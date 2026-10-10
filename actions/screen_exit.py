"""Canonical 'exit / close the current screen' helper.

SYSTEM BACK IS NOT A FALLBACK ANY MORE — IT IS NOT USABLE AT ALL.
Measured 2026-10-10 on four screen kinds (world map, port overworld,
full-screen popup, chromed sub_menu): a single Android Back KILLS the
game process inside a second, with no "Exit Game?" confirmation.  The
confirmation existed before the 2026-10-08 client patch; it is gone, and
nothing brings the game back on its own.  See
docs/back_is_no_longer_survivable.md.

So this module's ladder now ends in a REFUSAL rather than a back-press.
An exit we cannot find is a screen we do not understand, and reporting
that is strictly better than an action that ends the session.

This module exposes one function — exit_current_screen() — that
implements the priority order so every caller funnels through the same
decision tree.

Priority order:
  1. Dialog close-X when a DialogModel is detected with a close button.
     (Tightly scoped to the dialog overlay; closes overlays without
     touching the underlying scene.)
  2. Home button when chrome reports it.  The same top-right slot also
     hosts the main-menu X icon (the Home glyph swaps to an X when the
     hamburger menu is open) — see memory/project_main_menu_close_icon.md.
     Tap the slot; the underlying logic is the same.
  3. In-game back arrow (top-left) when chrome reports it.
  4. REFUSE.  There is no fourth rung.

`allow_back_fallback` and `refuse_on_overworld` are kept in the signature
so existing callers still import and run, but neither can re-enable a
back-press: the per-screen gate they implemented is moot now that no
screen survives one.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Literal

from loguru import logger
from PIL import Image

ExitMethod = Literal["dialog_close", "home_or_menu_x", "back_arrow", "press_back", "refused"]


# Stable tap coordinates for the chrome icons (frame is 2400 × 1080).
_HOME_SLOT_XY        = (2300,  45)   # top-right Home / main-menu X
_BACK_ARROW_SLOT_XY  = ( 110,  40)   # top-left in-game back arrow


@dataclass(frozen=True)
class ExitResult:
    ok:     bool
    method: ExitMethod
    note:   str = ""


def exit_current_screen(
    frame: Optional[Image.Image] = None,
    *,
    allow_back_fallback: bool = True,
    refuse_on_overworld: bool = True,
    dry_run: bool = False,
) -> ExitResult:
    """Exit / close the current screen, preferring on-screen indicators
    over system back-press.

    Args:
        frame: optional pre-captured frame.  If None, captures one.
        allow_back_fallback: when False, return ExitResult(ok=False,
            method="refused") instead of firing press_back().  Use when
            the caller wants to know we couldn't find an on-screen exit
            without firing a risky system back.
        refuse_on_overworld: when True, never fire system back if the
            perceived state is port_overworld (would open Exit Game?).
            The on-screen taps are still attempted; only the press_back
            fallback is gated.
        dry_run: when True, decide what to do but do NOT actually tap
            or press_back.  ExitResult.method reports what WOULD have
            fired.  Useful for probe scripts and tests.

    Returns:
        ExitResult describing which method was used.

    Side effects:
        Taps the chosen target via ADB.  Does NOT poll for the resulting
        state — caller is expected to perceive() afterwards.
    """
    from capture.adb_capture import capture_screen
    from actions.adb_actions import tap
    from vision.chrome_detector import get_chrome_detector

    if frame is None:
        frame = capture_screen()

    # 1) Dialog close-X (most specific — operates on the overlay alone).
    try:
        from vision.region_detectors.dialog import detect_dialog
        from vision.omniparser import parse_fast_cached
        elements = parse_fast_cached(frame)
        dlg = detect_dialog(elements, frame.width, frame.height)
        if dlg is not None and dlg.close_button is not None:
            x1, y1, x2, y2 = dlg.close_button
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            logger.info(
                f"[exit_current_screen] dialog close-X at ({cx},{cy}) "
                f"(kind={dlg.kind()!r}) — "
                f"{'would tap' if dry_run else 'tapping'}"
            )
            if not dry_run:
                tap(cx, cy)
            return ExitResult(True, "dialog_close",
                              note=f"dialog kind={dlg.kind()} @ ({cx},{cy})")
    except Exception as e:
        logger.debug(f"[exit_current_screen] dialog probe failed: {e!r}")

    # 2) Chrome detector — Home / Back-arrow flags.
    try:
        chrome = get_chrome_detector().detect(frame)
    except Exception as e:
        logger.warning(f"[exit_current_screen] chrome detect failed: {e!r}")
        chrome = None

    # The Home slot (2300,45) means "back to overworld" ONLY on chromed screens
    # (buildings / sub-menus / world map). On the OVERWORLDS themselves it is the ☰
    # hamburger → tapping it OPENS Company Overview (the bug that stranded the gather
    # run 2026-08-17). has_hamburger flags an overworld → never tap Home there.
    # See memory project_home_button_is_chromed_only_escape.
    if chrome is not None and chrome.has_home and not chrome.has_hamburger:
        # Tap where the icon WAS DETECTED, falling back to the calibrated slot only when
        # the detector could not say. The game re-bakes its camera-cutout offset per
        # screen: on Jakarta's Market the Home icon was at (2219,44) while this slot says
        # (2300,45) — 81px away, on nothing.
        xy = (chrome.positions or {}).get("home") or _HOME_SLOT_XY
        logger.info(
            f"[exit_current_screen] Home (or main-menu X) at {xy}"
            f"{'' if (chrome.positions or {}).get('home') else ' (calibrated slot — not detected)'}"
            f" — {'would tap' if dry_run else 'tapping'}"
        )
        if not dry_run:
            tap(*xy)
        return ExitResult(True, "home_or_menu_x")
    if chrome is not None and chrome.has_home and chrome.has_hamburger:
        logger.info(
            "[exit_current_screen] Home slot is the ☰ hamburger (overworld) — "
            "refusing to tap it (would open Company Overview)"
        )

    if chrome is not None and chrome.has_back_arrow:
        xy = (chrome.positions or {}).get("back_arrow") or _BACK_ARROW_SLOT_XY
        logger.info(
            f"[exit_current_screen] in-game back arrow at {xy}"
            f"{'' if (chrome.positions or {}).get('back_arrow') else ' (calibrated slot — not detected)'}"
            f" — {'would tap' if dry_run else 'tapping'}"
        )
        if not dry_run:
            tap(*xy)
        return ExitResult(True, "back_arrow")

    # 3) THERE IS NO THIRD RUNG. Back would kill the game on every screen tested, so an
    # exit we cannot find is reported, never forced. The caller knows what it was trying to
    # do and can re-perceive, try a different control, or stop; this function cannot.
    logger.warning(
        "[exit_current_screen] no dialog close-X, Home slot or back arrow found — REFUSING. "
        "System back is not a fallback: it kills the game outright (measured 2026-10-10 on "
        "four screen kinds). Usually this means we do not actually understand the current "
        "screen."
    )
    return ExitResult(False, "refused",
                      note="no on-screen exit found; system back is not usable")
