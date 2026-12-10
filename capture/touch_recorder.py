"""The USER'S touches, read off the phone's touchscreen — for learn mode (`docs/learn_mode.md`).

Learn mode watches the user play a use case and never taps. What it needs from the phone is
the one thing `capture_screen` cannot give it: WHERE the user touched, and when. Android
reports that through `getevent`, from the touchscreen's own input device, so a recorded
touch is the user's finger and never something the bot injected (`input tap` goes through a
different, virtual device).

The touchscreen speaks in its NATURAL orientation — portrait on this phone, X 0..1079 and
Y 0..2399 — while the game is landscape. `to_display` turns a raw point into the frame the
bot sees (2400x1080), the same transform Android's InputReader applies for the display
rotation.

Only the first finger (slot 0) is followed: every use case here is played with one.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Iterator, Optional, Tuple, Union

# `[   21542.553201] /dev/input/event2: EV_ABS  ABS_MT_POSITION_X  0000021c` — the device
# path is present only when getevent watches every device; `-tt` may end lines with \r.
_LINE = re.compile(
    r"^\[\s*(?P<ts>\d+\.\d+)\]\s+(?:(?P<dev>/dev/input/event\d+):\s+)?"
    r"(?P<type>EV_\w+)\s+(?P<code>\w+)\s+(?P<value>\w+)\s*$")

_ADD_DEVICE = re.compile(r"^add device \d+:\s+(?P<path>/dev/input/event\d+)")
_ABS_MAX = re.compile(r"(?P<code>ABS_MT_POSITION_[XY])\s*:.*?max (?P<max>\d+)")

TAP_MAX_TRAVEL = 30          # px in the display frame; more is a swipe
LONG_PRESS_SECONDS = 0.5


@dataclass(frozen=True)
class TouchDevice:
    path: str
    max_x: int               # natural-orientation extents, from `getevent -lp`
    max_y: int


@dataclass(frozen=True)
class TouchDown:
    t: float                 # kernel timestamp, seconds
    x: int                   # raw, natural orientation
    y: int


@dataclass(frozen=True)
class Touch:
    t_down: float
    t_up: float
    x: int                   # raw, natural orientation
    y: int
    x2: int
    y2: int

    @property
    def duration(self) -> float:
        return max(0.0, self.t_up - self.t_down)


def find_touch_device(getevent_lp: str) -> Optional[TouchDevice]:
    """The multi-touch screen among `getevent -lp`'s devices, or None.

    Picked by what it REPORTS (multi-touch X and Y positions), not by its name, which differs
    between phones.
    """
    path, maxes = None, {}
    found = []
    for line in getevent_lp.splitlines():
        m = _ADD_DEVICE.match(line.strip())
        if m:
            if path and len(maxes) == 2:
                found.append(TouchDevice(path, maxes["ABS_MT_POSITION_X"],
                                         maxes["ABS_MT_POSITION_Y"]))
            path, maxes = m.group("path"), {}
            continue
        a = _ABS_MAX.search(line)
        if a and path:
            maxes[a.group("code")] = int(a.group("max"))
    if path and len(maxes) == 2:
        found.append(TouchDevice(path, maxes["ABS_MT_POSITION_X"], maxes["ABS_MT_POSITION_Y"]))
    return found[0] if found else None


_VIEWPORT = re.compile(r"Viewport INTERNAL: displayId=0\b.*?\borientation=(?P<o>[0-3])\b")


def input_rotation(dumpsys_input: str) -> Optional[int]:
    """The rotation Android ITSELF applies to this touchscreen, in degrees — read from the
    input viewport in `dumpsys input`.

    Not `dumpsys window displays`: its first `mDisplayRotation=` is often an overrideConfig
    line, and on 2026-12-09 it said ROTATION_0 while the game sat at 90 — every touch of the
    deed-only session was saved rotated a quarter turn off its control. The viewport is the
    mapping the framework uses to deliver the touch, so it cannot disagree with it."""
    m = _VIEWPORT.search(dumpsys_input)
    return int(m.group("o")) * 90 if m else None


def to_display(x: int, y: int, rotation: int, dev: TouchDevice) -> Tuple[int, int]:
    """A raw touch point in the coordinates of the frame `capture_screen` returns.

    `rotation` is the display rotation in degrees (`actions.orientation.get_display_rotation`).
    The transforms are Android InputReader's: at 90 the natural Y becomes the display X and
    the natural X runs backwards down the display.
    """
    w, h = dev.max_x + 1, dev.max_y + 1
    if rotation == 90:
        return y, w - 1 - x
    if rotation == 270:
        return h - 1 - y, x
    if rotation == 180:
        return w - 1 - x, h - 1 - y
    return x, y


def gesture(touch: Touch, rotation: int, dev: TouchDevice) -> str:
    """'tap', 'long_press' or 'swipe', judged in display pixels."""
    x1, y1 = to_display(touch.x, touch.y, rotation, dev)
    x2, y2 = to_display(touch.x2, touch.y2, rotation, dev)
    travel = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    if travel > TAP_MAX_TRAVEL:
        return "swipe"
    return "long_press" if touch.duration >= LONG_PRESS_SECONDS else "tap"


class TouchParser:
    """Turns `getevent -lt` lines into TouchDown and Touch events, one finger.

    A finger lands when slot 0 gets a tracking id, and lifts when that id becomes ffffffff.
    The position at the first SYN_REPORT after landing is where it went down — the X and Y
    of a landing can arrive in either order, so neither alone is the point.
    """

    def __init__(self) -> None:
        self._slot = 0
        self._x: Optional[int] = None
        self._y: Optional[int] = None
        self._down: Optional[TouchDown] = None
        self._landing = False          # finger down, first SYN_REPORT not seen yet
        self._lifting = False

    def feed(self, line: str) -> Optional[Union[TouchDown, Touch]]:
        m = _LINE.match(line.strip())
        if not m:
            return None
        ts, code, value = float(m.group("ts")), m.group("code"), m.group("value")

        if code == "ABS_MT_SLOT":
            self._slot = int(value, 16)
            return None
        if self._slot != 0:
            return None                # a second finger: not part of any use case here
        if code == "ABS_MT_TRACKING_ID":
            if value.lower() == "ffffffff":
                self._lifting = self._down is not None
            else:
                self._landing, self._down = True, None
            return None
        if code == "ABS_MT_POSITION_X":
            self._x = int(value, 16)
            return None
        if code == "ABS_MT_POSITION_Y":
            self._y = int(value, 16)
            return None
        if code != "SYN_REPORT":
            return None

        if self._landing and self._x is not None and self._y is not None:
            self._landing = False
            self._down = TouchDown(ts, self._x, self._y)
            return self._down
        if self._lifting and self._down is not None:
            d, self._down, self._lifting = self._down, None, False
            return Touch(d.t, ts, d.x, d.y, self._x if self._x is not None else d.x,
                         self._y if self._y is not None else d.y)
        return None

    def feed_all(self, lines: Iterable[str]) -> Iterator[Union[TouchDown, Touch]]:
        for line in lines:
            ev = self.feed(line)
            if ev is not None:
                yield ev
