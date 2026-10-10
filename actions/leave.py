"""Leave the current screen by ITS OWN control.

A shim with no module-level imports, so any module can point its old `press_back` name here
without risking an import cycle.

WHY THIS EXISTS. Android Back used to be this bot's universal "get out of here". It is not
available any more: measured 2026-10-10 on four screen kinds — world map, port overworld, a
full-screen event popup and a chromed sub_menu — a single Back KILLS the game process inside
a second, with no `Exit Game?` confirmation. That confirmation existed before the 2026-10-08
client patch and is gone, and nothing restarts the game by itself, so every stray Back ends
the run. It ended the Box of Nutmeg mission on 2026-10-09 with the recipe read and a 7-round
plan already built.

`actions.adb_actions.press_back` now RAISES. Call sites that meant "leave this screen" point
here instead, and get the screen's own exit — a dialog's X, the Home slot, the chromed title's
back arrow — or a refusal when none can be found.

See docs/back_is_no_longer_survivable.md.
"""
from __future__ import annotations


def leave_screen(frame=None, *, why: str = "", dwell: str = "panel") -> bool:
    """Tap the current screen's own exit. False when there is none to tap.

    A FALSE IS INFORMATION, not a failure to paper over: a screen whose exit cannot be found
    is one the bot does not understand, and the caller is the only thing that knows what it
    was trying to do. Reporting beats an action that ends the session.
    """
    from actions.ui import back
    return back(frame, why=why or "leave the current screen", dwell=dwell)
