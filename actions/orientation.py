# actions/orientation.py
# Orientation guard.
#
# The game is landscape-locked but follows the sensor, so it sits in ROTATION_90 or
# ROTATION_270 depending on how the phone is held. THE BOT RUNS IN EITHER (user, 2026-12-13):
# the components and the layout are the same, only the camera margin (~118px) changes sides,
# and controls are found on the frame instead of remembered
# (tests/test_no_fixed_tap_points.py).
#
# What it cannot have is a flip IN THE MIDDLE of a run: each screen takes its margin when it
# is opened, so screens opened before and after a flip disagree. This guard therefore turns
# auto-rotate off in whichever landscape the phone is in.

from __future__ import annotations

import logging
import re
import subprocess
import time
from typing import Optional

from config.settings import ADB_DEVICE_ID, ADB_TIMEOUT

logger = logging.getLogger(__name__)

LANDSCAPES = (90, 270)

_ROTATION_RE = re.compile(r"mDisplayRotation=ROTATION_(\d+)")


class OrientationError(RuntimeError):
    """Raised when the display is not in landscape."""


def _adb_out(args: list[str]) -> str:
    """Run an ADB command and return its stdout as text ('' on failure)."""
    cmd = ["adb"]
    if ADB_DEVICE_ID:
        cmd += ["-s", ADB_DEVICE_ID]
    cmd += args
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=ADB_TIMEOUT)
    except Exception as e:  # noqa: BLE001 — device may be unplugged mid-run
        logger.warning(f"[orientation] adb {args[:2]} failed: {e}")
        return ""
    return result.stdout.decode(errors="replace")


def _parse_rotation(dumpsys_output: str) -> Optional[int]:
    """Extract the game-surface rotation in degrees (0/90/180/270) from
    `dumpsys window displays` output.  Returns None if not present.

    THE PHONE'S OWN DISPLAY IS NUMBER 0, and it is not always listed first: scrcpy adds a
    virtual one that never turns, and reading that answered ROTATION_0 for a phone in
    landscape (live 2026-12-12)."""
    own = re.search(r"mDisplayId=0\b", dumpsys_output)
    m = _ROTATION_RE.search(dumpsys_output, own.start() if own else 0)
    return int(m.group(1)) if m else None


def get_display_rotation() -> Optional[int]:
    """Current game-surface rotation in degrees, or None if unreadable."""
    return _parse_rotation(_adb_out(["shell", "dumpsys", "window", "displays"]))


def is_autorotate_on() -> bool:
    """True if Android auto-rotate (accelerometer_rotation) is enabled."""
    return _adb_out(
        ["shell", "settings", "get", "system", "accelerometer_rotation"]
    ).strip() == "1"


def unlock_autorotate() -> None:
    """Hand rotation back to the sensor, so a physical position can take effect."""
    _adb_out(["shell", "settings", "put", "system",
              "accelerometer_rotation", "1"])


def lock_autorotate() -> None:
    """Disable Android auto-rotate so the game can't flip orientation."""
    _adb_out(["shell", "settings", "put", "system",
              "accelerometer_rotation", "0"])


def hold_landscape(raise_on_mismatch: bool = True) -> bool:
    """Keep the display in the landscape it is in, so the game cannot flip mid-run.

    Either landscape will do. Portrait or an unreadable rotation will not: the game is not on
    screen, so raise OrientationError (default) or log and return False.
    """
    rot = get_display_rotation()
    if rot not in LANDSCAPES and not is_autorotate_on():
        # LOCK ONLY ONCE IN LANDSCAPE. The game follows the sensor, and with auto-rotate off
        # there is nothing for it to follow (live 2026-08-25).
        logger.warning(f"[orientation] display is ROTATION_{rot} with auto-rotate OFF — "
                       "handing rotation back to the sensor")
        unlock_autorotate()
        time.sleep(1.5)
        rot = get_display_rotation()

    if rot in LANDSCAPES:
        if is_autorotate_on():
            logger.info(f"[orientation] landscape, ROTATION_{rot} — locking auto-rotate off "
                        "so the game cannot flip mid-session")
            lock_autorotate()
        return True

    msg = (f"[orientation] display is ROTATION_{rot}, not a landscape — the game is not on "
           "screen. Bring it to the front, then rerun.")
    if raise_on_mismatch:
        raise OrientationError(msg)
    logger.error(msg)
    return False
