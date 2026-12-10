#!/usr/bin/env python
"""Learn mode: record the user playing a use case. Observes only — never taps.

    python run_learn.py investment                          # new use case, or a new session
    python run_learn.py investment --branch payment=ducats  # a session that takes one option

Every touch the user makes on the phone is saved with the settled frame before it and after
it. While recording, the terminal takes:

    b   mark a BRANCH POINT here — a choice the bot will have to make (what is chosen, which
        option this session takes, and the rule for taking it)
    n   add a note           x   the last touch was a mistake     q   end the session

Captures go to `data/learn/<usecase>/sessions/<session>/` (frames + `events.jsonl`); the use
case itself — goal, branch points, sessions — to
`memory/knowledge/usecases/<usecase>/usecase.json`. See `docs/learn_mode.md`.
"""
from __future__ import annotations

import argparse
import json
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

import numpy as np
from PIL import Image

from capture.adb_capture import capture_screen
from capture.touch_recorder import (Touch, TouchDevice, TouchDown, TouchParser,
                                    find_touch_device, gesture, input_rotation, to_display)
from config.settings import ADB_DEVICE_ID
from memory import usecase_kb as kb

SETTLE_DIFF = 2.0            # mean abs grey difference (0-255) at 160x72 — "the same screen"
SETTLE_TIMEOUT = 6.0         # seconds; an animated screen never settles, take the latest


def _adb(*args: str) -> List[str]:
    return ["adb"] + (["-s", ADB_DEVICE_ID] if ADB_DEVICE_ID else []) + list(args)


def same_screen(a: Image.Image, b: Image.Image, limit: float = SETTLE_DIFF) -> bool:
    """Whether two frames show the same screen — a COARSE question, so downscaled is right."""
    ga = np.asarray(a.convert("L").resize((160, 72)), dtype=np.float32)
    gb = np.asarray(b.convert("L").resize((160, 72)), dtype=np.float32)
    return float(np.abs(ga - gb).mean()) < limit


@dataclass
class Frame:
    n: int
    img: Image.Image
    t_start: float           # host monotonic, when the capture began
    t_end: float             # ... and when it finished


class FrameWatcher(threading.Thread):
    """Captures continuously, keeping the last few frames, so the frame BEFORE a touch exists
    when the touch arrives — a touch cannot be predicted, so it cannot be captured for."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self._frames: List[Frame] = []
        self._cv = threading.Condition()
        self._stop = threading.Event()
        self._n = 0
        self.error: Optional[str] = None

    def run(self) -> None:
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                img = capture_screen()
            except Exception as exc:          # unplugged, adb restart: say so, keep trying
                self.error = str(exc)
                time.sleep(1.0)
                continue
            with self._cv:
                self._n += 1
                self._frames = (self._frames + [Frame(self._n, img, t0, time.monotonic())])[-8:]
                self._cv.notify_all()
            time.sleep(0.15)

    def stop(self) -> None:
        self._stop.set()

    def latest(self, timeout: float = 10.0) -> Optional[Frame]:
        with self._cv:
            self._cv.wait_for(lambda: bool(self._frames), timeout=timeout)
            return self._frames[-1] if self._frames else None

    def before(self, t: float) -> Optional[Frame]:
        """The newest frame whose capture FINISHED before `t` — the screen the user touched."""
        with self._cv:
            done = [f for f in self._frames if f.t_end <= t]
            return done[-1] if done else (self._frames[0] if self._frames else None)

    def settled_after(self, t: float, next_down: Callable[[], Optional[float]] = lambda: None,
                      timeout: float = SETTLE_TIMEOUT) -> Optional[Frame]:
        """The first frame begun after `t` that the next frame agrees with; the latest one if
        the screen never stops moving within `timeout`.

        NEVER A FRAME FROM AFTER THE NEXT TOUCH. `next_down()` is when the next touch landed,
        or None while it has not. A screen still animating when the user taps again has no
        settled frame of its own, and the honest after-frame is the last one before that tap
        — the first live session took touch 2's "after" from behind touch 3, and so recorded
        touch 3's effect as touch 2's.
        """
        deadline = time.monotonic() + timeout
        with self._cv:
            while True:
                cut = next_down()
                after = [f for f in self._frames
                         if f.t_start > t and (cut is None or f.t_end <= cut)]
                for a, b in zip(after, after[1:]):
                    if same_screen(a.img, b.img):
                        return b
                if cut is not None or deadline - time.monotonic() <= 0:
                    if after:
                        return after[-1]
                    return self.before(cut) if cut is not None else (
                        self._frames[-1] if self._frames else None)
                self._cv.wait(timeout=max(0.0, min(0.5, deadline - time.monotonic())))


class Session:
    """One recording: writes frames and events, and owns the touch numbering."""

    def __init__(self, uc: kb.UseCase, info: kb.SessionInfo, out: Path) -> None:
        self.uc, self.info, self.out = uc, info, out
        self.t0 = time.monotonic()
        self._lock = threading.Lock()
        self._saved: Dict[int, str] = {}
        self._next_file = 0
        self.last_touch: Optional[int] = None
        self.touch_seq = 0
        self.down_at: Dict[int, float] = {}   # touch seq -> host time it landed
        self.run_n = 1                        # the run touches belong to; `r` ends it
        # WHILE A QUESTION IS OPEN, TOUCH MESSAGES WAIT. On the first investment session they
        # printed into the middle of "which option this session takes:", and the answer that
        # got typed there was `n`.
        self.quiet = threading.Event()
        self._held: List[str] = []
        out.mkdir(parents=True, exist_ok=True)

    def say(self, msg: str) -> None:
        with self._lock:
            if self.quiet.is_set():
                self._held.append(msg)
                return
        print(msg)

    def speak_again(self) -> None:
        with self._lock:
            self.quiet.clear()
            held, self._held = self._held, []
        for m in held:
            print(m)

    def save_frame(self, f: Frame) -> str:
        with self._lock:
            if f.n not in self._saved:
                name = f"frame_{self._next_file:04d}.png"
                self._next_file += 1
                f.img.save(self.out / name)
                self._saved[f.n] = name
            return self._saved[f.n]

    def event(self, kind: str, t: Optional[float] = None, **fields) -> None:
        rec = {"kind": kind, "t": round((t if t is not None else time.monotonic()) - self.t0, 3),
               **fields}
        with self._lock:
            with open(self.out / "events.jsonl", "a") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _record_touches(proc: subprocess.Popen, watcher: FrameWatcher, sess: Session,
                    work: "queue.Queue") -> None:
    """getevent reader: number each touch as it LANDS and take its before-frame then."""
    parser = TouchParser()
    pending: Dict[int, tuple] = {}
    for line in proc.stdout:
        host_t = time.monotonic()
        ev = parser.feed(line)
        if isinstance(ev, TouchDown):
            sess.touch_seq += 1
            sess.down_at[sess.touch_seq] = host_t
            pending[sess.touch_seq] = (host_t, watcher.before(host_t), sess.run_n)
        elif isinstance(ev, Touch) and pending:
            seq = max(pending)
            down_t, before, run = pending.pop(seq)
            sess.last_touch = seq
            work.put((seq, ev, down_t, before, host_t, run))


def _save_touches(watcher: FrameWatcher, sess: Session, rotation: int, dev: TouchDevice,
                  work: "queue.Queue") -> None:
    """Waits for each touch's screen to settle, then writes the touch with both frames."""
    while True:
        item = work.get()
        if item is None:
            return
        seq, touch, down_t, before, up_t, run = item
        after = watcher.settled_after(up_t, lambda: sess.down_at.get(seq + 1))
        x, y = to_display(touch.x, touch.y, rotation, dev)
        x2, y2 = to_display(touch.x2, touch.y2, rotation, dev)
        g = gesture(touch, rotation, dev)
        sess.event("touch", t=down_t, seq=seq, run=run, gesture=g, x=x, y=y, x2=x2, y2=y2,
                   duration=round(touch.duration, 3),
                   before=sess.save_frame(before) if before else None,
                   after=sess.save_frame(after) if after else None)
        sess.info.touches += 1
        sess.say(f"  touch {seq}: {g} at ({x},{y})" + (f" -> ({x2},{y2})" if g == "swipe" else ""))


def _ask(prompt: str, default: Optional[str] = None) -> str:
    got = input(f"{prompt}" + (f" [{default}]" if default else "") + ": ").strip()
    return got or (default or "")


def _ask_option(prompt: str, default: Optional[str]) -> str:
    """An option NAME. A single letter is refused: it is an answer to a yes/no question
    nobody asked — which is how the first investment session recorded option `n`."""
    while True:
        got = kb.check_name(_ask(prompt, default), "option")
        if len(got) > 1:
            return got
        print("  name the option itself, e.g. ducats or deed — not y/n")


def _mark_branch(sess: Session, preset: Dict[str, str]) -> None:
    uc = sess.uc
    t = time.monotonic()                     # the mark belongs to NOW, not to when typing ends
    if uc.branch_points:
        print("  branch points so far: " + ", ".join(
            f"{p} ({'/'.join(bp.options)})" for p, bp in uc.branch_points.items()))
    default_point = next(iter(preset), None)
    try:
        point = kb.check_name(_ask("  what is being chosen (e.g. payment)", default_point),
                              "branch point")
        option = _ask_option("  which option THIS run takes (e.g. ducats, deed)",
                             preset.get(point))
    except ValueError as exc:
        print(f"  not marked: {exc}")
        return
    known = uc.branch_points.get(point, kb.BranchPoint(point)).options.get(option)
    rule = _ask("  when should the bot take this option (blank = decide later)", known) or None
    uc.mark_branch(point, option, rule)
    sess.info.run(sess.run_n).branch[point] = option
    kb.save(uc)
    sess.event("branch", t=t, run=sess.run_n, point=point, option=option, rule=rule)
    print(f"  run {sess.run_n}: '{point}' = '{option}' marked; your NEXT touch is the choice")


def _end_run(sess: Session) -> None:
    """`r`: this run is finished. What the user SAW that shows it worked is the raw material
    of the use case's success criterion (`docs/learn_mode.md` §6) — on the first session it
    had nowhere to go, and was typed in as a branch rule."""
    t = time.monotonic()
    result = _ask(f"  run {sess.run_n} finished — what do you see that shows it worked?")
    sess.info.run(sess.run_n).result = result or None
    kb.save(sess.uc)
    sess.event("result", t=t, run=sess.run_n, text=result or None)
    sess.run_n += 1
    print(f"  run {sess.run_n - 1} closed; touches now belong to run {sess.run_n}")


def _ask_goal(name: str) -> str:
    """The goal, READ BACK before it is saved — the first session's goal came out of the
    terminal different from what was typed, and nothing showed it."""
    goal = _ask(f"use case '{name}' is new. What should it achieve?")
    while goal:
        if _ask(f"  goal: \"{goal}\" — keep it? (y/n)", "y").lower().startswith("y"):
            return goal
        goal = _ask("  what should it achieve?")
    return goal


HELP = ("  b = branch point   r = this run is finished (say what shows it worked)\n"
        "  n = note   x = last touch was a mistake   q = end session")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("usecase")
    ap.add_argument("--session", help="session name (asked if omitted)")
    ap.add_argument("--goal", help="what the use case should achieve (asked if new)")
    ap.add_argument("--branch", action="append", default=[], metavar="POINT=OPTION",
                    help="the option this session takes at a branch point (repeatable)")
    a = ap.parse_args()

    name = kb.check_name(a.usecase, "use case")
    uc = kb.load(name)
    if uc is None:
        goal = a.goal or _ask_goal(name)
        if not goal:
            print("a new use case needs its goal")
            return 2
        uc = kb.create(name, goal)
    else:
        print(f"use case '{name}': {uc.goal}")
        print(f"  sessions: {', '.join(s.name for s in uc.sessions) or 'none'}")
        for p, bp in uc.branch_points.items():
            print(f"  branch point '{p}': " + "; ".join(
                f"{o} ({r or 'no rule yet'})" for o, r in bp.options.items()))

    preset: Dict[str, str] = {}
    for b in a.branch:
        if "=" not in b:
            print(f"--branch {b!r}: expected POINT=OPTION")
            return 2
        p, o = (kb.check_name(s, "branch") for s in b.split("=", 1))
        if p not in uc.branch_points:
            print(f"  note: '{p}' is not a branch point yet — it will be created when marked")
        preset[p] = o

    session = a.session or _ask("session name", "main" if not uc.sessions else None)
    session = kb.check_name(session, "session")
    if uc.session(session) is not None or kb.session_dir(name, session).exists():
        print(f"session '{session}' already exists for '{name}' — pick another name")
        return 2

    rotation = input_rotation(subprocess.run(_adb("shell", "dumpsys", "input"),
                                             capture_output=True, text=True, timeout=15).stdout)
    lp = subprocess.run(_adb("shell", "getevent", "-lp"), capture_output=True, text=True,
                        timeout=15).stdout
    dev = find_touch_device(lp)
    if rotation is None or dev is None:
        print(f"cannot record: rotation={rotation}, touchscreen={dev} — is the phone connected?")
        return 1

    info = kb.SessionInfo(name=session, started=kb.now())
    uc.sessions.append(info)
    kb.save(uc)
    sess = Session(uc, info, kb.session_dir(name, session))

    watcher = FrameWatcher()
    watcher.start()
    first = watcher.latest()
    if first is None:
        print(f"no frame from the phone: {watcher.error}")
        return 1
    sess.event("session_start", rotation=rotation, touch_device=dev.path,
               branch=preset, start_frame=sess.save_frame(first))

    # `-tt` forces a pty on the phone so getevent writes each line as it happens. adb then
    # forwards THIS terminal's keyboard to that pty — it swallowed the user's `q` on the first
    # live session — so adb gets no stdin; the terminal belongs to the commands.
    proc = subprocess.Popen(_adb("shell", "-tt", "getevent", "-lt", dev.path),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True)
    work: "queue.Queue" = queue.Queue()
    reader = threading.Thread(target=_record_touches, args=(proc, watcher, sess, work),
                              daemon=True)
    saver = threading.Thread(target=_save_touches, args=(watcher, sess, rotation, dev, work),
                             daemon=True)
    reader.start()
    saver.start()

    print(f"recording '{name}' / '{session}' (rotation {rotation}) — play on the phone.")
    print(HELP)
    try:
        while True:
            cmd = input("> ").strip().lower()
            if cmd == "q":
                break
            if cmd in ("b", "r", "n"):
                sess.quiet.set()
                try:
                    if cmd == "b":
                        _mark_branch(sess, preset)
                    elif cmd == "r":
                        _end_run(sess)
                    else:
                        text = _ask("  note")
                        if text:
                            sess.event("note", run=sess.run_n, text=text)
                finally:
                    sess.speak_again()
            elif cmd == "x":
                if sess.last_touch is None:
                    print("  no touch recorded yet")
                else:
                    sess.event("mistake", touch_seq=sess.last_touch)
                    info.mistakes += 1
                    print(f"  touch {sess.last_touch} marked as a mistake")
            else:
                print(f"  {sess.touch_seq} touch(es) so far" +
                      (f"; capture error: {watcher.error}" if watcher.error else ""))
                print(HELP)
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        proc.terminate()
        reader.join(timeout=2)
        work.put(None)
        saver.join(timeout=SETTLE_TIMEOUT + 2)    # let the last touch find its after-frame
        watcher.stop()
        sess.event("session_end")
        info.ended = kb.now()
        kb.save(uc)
    print(f"saved {info.touches} touch(es) to {sess.out.relative_to(kb.CAPTURE_ROOT.parent.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
