#!/usr/bin/env python
"""Look for a boom on the world map, and record what is there. With --catch, go and sell into it.

    python run_boom.py            # look now
    python run_boom.py --timed    # for a timer: only at the boom hours, at a varied minute, and
                                  # twice more later if nothing was there
    python run_boom.py --list     # what was seen so far
    python run_boom.py --plan     # look, then price it and say whether it is worth sailing for
    python run_boom.py --catch    # the same, and if it is worth it, SPEND: buy or barter, sail, sell

It stays off the phone when a run is going, when the game is not in front, and, with --timed, when
somebody touched the phone in the last 10 minutes.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from loguru import logger

from brain import boom_watch

_IN_USE_S = 600
_LAST_TOUCH = re.compile(r"lastUserActivityTime=\d+ \((\d+) ms ago\)")
_OTHER_RUNS = r"run_(barter|event_sell|invest|investment|learn|route|step|task|boom)\.py|pytest"


def why_not(timed: bool, quiet_s: float = _IN_USE_S) -> Optional[str]:
    """Why the phone is not free, or None. What cannot be read counts as not free. `quiet_s`: a touch
    longer ago than this is nobody's, or the bot's own from its last look."""
    import os
    from actions.adb_actions import focused_window, shell_out
    from config.settings import GAME_PACKAGE
    # Interpreters only: a shell that merely names a script is not driving the phone.
    out = subprocess.run(["pgrep", "-fl", _OTHER_RUNS], capture_output=True, text=True).stdout
    others = [l for l in out.splitlines()
              if re.match(r"\d+ \S*python", l, re.I) and l.split()[0] != str(os.getpid())]
    if others:
        return f"a run is going: {others[0][:80]}"
    if GAME_PACKAGE not in (focused_window() or ""):
        return "the game is not in front"
    if timed:
        m = _LAST_TOUCH.search(shell_out(["shell", "dumpsys", "power"]) or "")
        if m is None or int(m[1]) < quiet_s * 1000:
            return "somebody is using the phone"
    return None


def look(timed: bool, catch: bool = False, plan: bool = False,
         quiet_s: float = _IN_USE_S) -> Optional[bool]:
    """True if a boom was there, False if not, None if nobody could look."""
    from actions import action_trace
    from brain.activities.sea import ArriveAshore
    from brain.activities.world_map import CheckForBoom
    from brain.dispatcher import FINISHED
    from brain.run_goal import run_goal
    now = datetime.now(timezone.utc)
    entry = {"at": now.astimezone(boom_watch.KST).isoformat(timespec="seconds")}
    reason = why_not(timed, quiet_s)
    if reason is None:
        trace = action_trace.start("boom")
        try:
            # This closes the map: one left open may not show a boom that came since. Two steps, for
            # it need not finish: at sea it would wait out the voyage.
            run_goal(ArriveAshore("a fresh map for the boom"), max_ticks=2)
            res = run_goal(CheckForBoom(), max_ticks=12)
            boom = (getattr(res, "observed", None) or {}).get("boom")
            if boom and (catch or plan):
                entry["catch"] = _catch(boom, dry_run=not catch)
        finally:
            action_trace.stop()
            logger.info(f"[boom] trace: {trace}")
        if res is None or res.status != FINISHED:
            reason = f"could not read the map: {getattr(res, 'detail', 'stalled')}"
    if reason is not None:
        logger.warning(f"[boom] not looked — {reason}")
        boom_watch.record({**entry, "not_looked": reason})
        return None
    entry["boom"] = boom
    logger.info(f"[boom] {entry}")
    boom_watch.record(entry)
    return bool(boom)


def _catch(boom: dict, dry_run: bool) -> dict:
    """Price the boom, then sail for it if that is worth it. `dry_run` buys and sails nothing."""
    from brain.activities.world_map import ReadBoomOffer
    from brain.boom_catch import catch
    from brain.dispatcher import FINISHED
    from brain.observation import _SETTLEMENT_PATH, current
    from brain.run_goal import run_goal
    res = run_goal(ReadBoomOffer(boom["good"]), max_ticks=14)
    if res is None or res.status != FINISHED:
        return {"ok": False, "sailed": False,
                "reason": f"its price could not be read: {getattr(res, 'detail', 'stalled')}"}
    offer = res.observed["offer"]
    at = json.loads(_SETTLEMENT_PATH.read_text()).get("name") if _SETTLEMENT_PATH.exists() else None
    if current() is not None and current().departed_from:
        at = None               # at sea: the file still names the port the fleet has left
    return {**catch(boom, offer, at, dry_run=dry_run), "offer": offer, "fleet_at": at}


def timed(catch: bool = False, plan: bool = False) -> int:
    slot = boom_watch.slot_of(datetime.now(timezone.utc))
    if slot is None:
        return 0
    ended = None                                    # when the bot itself last touched the phone
    for low, high in ((3, 8), (11, 14), (17, 24)):  # minutes past the hour
        at = slot + timedelta(minutes=random.uniform(low, high))
        time.sleep(max(0.0, (at - datetime.now(timezone.utc)).total_seconds()))
        quiet_s = _IN_USE_S if ended is None else min(_IN_USE_S, time.monotonic() - ended)
        found = look(timed=True, catch=catch, plan=plan, quiet_s=quiet_s)
        if found:
            break
        if found is False:
            ended = time.monotonic()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--timed", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--catch", action="store_true")
    a = ap.parse_args()
    if a.list:
        print(boom_watch.RECORD.read_text() if boom_watch.RECORD.exists() else "nothing seen yet")
        return 0
    if a.timed:
        return timed(a.catch, a.plan)
    return 1 if look(timed=False, catch=a.catch, plan=a.plan) is None else 0


if __name__ == "__main__":
    sys.exit(main())
