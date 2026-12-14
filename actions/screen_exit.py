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
from pathlib import Path
from typing import Optional, Literal

from loguru import logger
from PIL import Image

ExitMethod = Literal["dialog_close", "home_or_menu_x", "back_arrow", "press_back", "refused"]


@dataclass(frozen=True)
class ExitResult:
    ok:     bool
    method: ExitMethod
    note:   str = ""


# Over 700 recorded frames a Home that is there scores 0.90 or more and one that is not 0.51 or
# less; the `<` 0.89 or more against 0.37.
_SHAPE_MATCH = 0.8


def find_exit_icon(frame: Image.Image, name: str) -> Optional[tuple]:
    """Centre of the white Home (`home`) or `<` (`back_arrow`) in the top bar, or None."""
    import cv2
    import numpy as np
    from config.settings import CHROME_BACK_ARROW_REGION, CHROME_HOME_REGION
    x1, y1, x2, y2 = CHROME_HOME_REGION if name == "home" else CHROME_BACK_ARROW_REGION
    shape = cv2.imread(str(Path(__file__).resolve().parents[1]
                           / "vision" / "assets" / "chrome" / f"{name}_shape.png"), 0)
    white = (np.asarray(frame.convert("RGB").crop((x1, y1, x2, y2))).min(axis=2) > 235)
    _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(white.astype(np.uint8) * 255, shape,
                                                      cv2.TM_CCOEFF_NORMED))
    if score < _SHAPE_MATCH:
        return None
    return x1 + at[0] + shape.shape[1] // 2, y1 + at[1] + shape.shape[0] // 2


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
    # Each icon is tapped WHERE IT WAS DETECTED, or that rung is skipped. There used to be a
    # calibrated slot behind each one; the game re-bakes its camera-cutout offset per screen
    # (on Jakarta's Market the Home icon was at (2219,44), the slot said (2300,45) — 81px
    # away, on nothing), and the margin changes side with the way the phone is held.
    pos = (chrome.positions or {}) if chrome is not None else {}
    if chrome is not None and chrome.has_home and not chrome.has_hamburger and pos.get("home"):
        xy = pos["home"]
        logger.info(
            f"[exit_current_screen] Home (or main-menu X) at {xy}"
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

    if chrome is not None and chrome.has_back_arrow and pos.get("back_arrow"):
        xy = pos["back_arrow"]
        logger.info(
            f"[exit_current_screen] in-game back arrow at {xy}"
            f" — {'would tap' if dry_run else 'tapping'}"
        )
        if not dry_run:
            tap(*xy)
        return ExitResult(True, "back_arrow")

    # 2b) THE SAME TWO ICONS BY THEIR WHITE SHAPE. The templates above carry a dark background,
    # so on the world map a port's plate or pale land behind the icon spoils the match: Home
    # scored 0.69 against 0.75 with a `7,0..` plate beside it, and the run stood on the map
    # unable to leave (live 2026-12-12 at Pegu). Asked only here, where a way out is wanted.
    if chrome is None or not chrome.has_hamburger:
        for name in ("home", "back_arrow"):
            xy = find_exit_icon(frame, name)
            if xy is None:
                continue
            logger.info(f"[exit_current_screen] {name} by its white shape at {xy}"
                        f" — {'would tap' if dry_run else 'tapping'}")
            if not dry_run:
                tap(*xy)
            return ExitResult(True, "home_or_menu_x" if name == "home" else "back_arrow")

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
