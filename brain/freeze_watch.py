"""Start the run again when the Mac's graphics chip never answers.

Live 2026-12-31: a screen read asked the graphics chip for its result and waited 20 minutes for it,
with the fleet at sea. A read takes 2-3 seconds. The call cannot be cancelled from inside, so the
program replaces itself: the same command, the same process number and output, and the mission picks
up from its saved progress.

A PLANNED WAIT IS NOT A FREEZE. What is looked for is the main thread standing on one line INSIDE THE
VISION LIBRARIES for `LIMIT_S`; the wait at sea and the one in a village stand elsewhere.
"""
from __future__ import annotations

import os
import sys
import threading
import time
import traceback

from loguru import logger

LIMIT_S = 60.0
_LOOK_EVERY_S = 5.0
_LIBRARIES = ("torch", "easyocr", "ultralytics", "torchvision")
_COUNT = "UWO_FREEZE_RESTARTS"
_MAX_RESTARTS = 5                       # a chip that freezes every time needs a person


def _stuck_on(thread_id: int) -> tuple:
    """The exact place the thread stands on; empty when no part of it is in a vision library."""
    stack = [(f, line) for f, line in traceback.walk_stack(sys._current_frames().get(thread_id))]
    if not any(lib in f.f_code.co_filename.split(os.sep) for f, _line in stack for lib in _LIBRARIES):
        return ()
    return tuple((id(f), f.f_code.co_filename, line, f.f_lasti) for f, line in stack)


def _restart() -> None:
    os.environ[_COUNT] = str(int(os.environ.get(_COUNT, 0)) + 1)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(sys.executable, [sys.executable] + sys.argv)


def _watch(thread_id: int, limit_s: float, look_every_s: float) -> None:
    place, since = (), time.monotonic()
    while True:
        time.sleep(look_every_s)
        now = _stuck_on(thread_id)
        if not now or now != place:
            place, since = now, time.monotonic()
        elif time.monotonic() - since > limit_s:
            _id, name, line, _at = place[0]
            tries = int(os.environ.get(_COUNT, 0))
            if tries >= _MAX_RESTARTS:
                logger.error(f"[freeze] stuck again at {os.path.basename(name)}:{line}, after "
                             f"{tries} restarts — leaving it for a person")
                return
            logger.error(f"[freeze] no answer from the graphics chip for {limit_s:.0f}s "
                         f"({os.path.basename(name)}:{line}) — starting the same command again")
            logger.complete()                   # the session's log is written by a queue
            _restart()


def start(limit_s: float = LIMIT_S, look_every_s: float = _LOOK_EVERY_S) -> None:
    """Watch the calling thread for the rest of the run."""
    threading.Thread(target=_watch, args=(threading.get_ident(), limit_s, look_every_s),
                     name="freeze-watch", daemon=True).start()
