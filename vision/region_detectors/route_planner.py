"""The game's route planner, read: World Map -> Route tab -> `Empty Slot` (2026-12-17).

What is on it, measured on the frames of the first route planned by hand:

  * Cancel, Undo and Save along the bottom; the tabs are gone. Save turns gold at two stops.
  * "Remaining Supply Count: 20(-k) / 20" top right once there are two stops, where k is how
    many resupplies the route makes (stops - 1), of the 20 the game allows a DAY.
  * The stop added last is a YELLOW disc with its number on it; the ones before it turn white.
    A dark chip to its right reads "⚑ Nd": the days of the leg into it. The fleet's own port is
    not a stop: the first disc is the first place sailed to.
  * The leg into it is drawn bright GREEN when the fleet can sail it and CRIMSON when it cannot
    (ice, seaworthiness), and the planner routes through a red leg all the same.

None of it is found by a hardcoded position: the buttons by their words, the disc by its colour
and size, the chip and the leg by where they stand against the disc.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

import numpy as np

# The disc: 28-38 px across at either zoom, of a gold the map's own artwork does not reach.
_DISC_SIZE = (26, 40)
_DISC_FILL = 450
# The chip right of it, and the plate under it, are left out of the ring the leg is read in.
_RING = (22, 90)
_CHIP = (12, 150, -28, 26)        # x from, x to, y from, y to; against the disc's centre
_PLATE = (-50, 50, 14, 62)
_LEG_PX = 25                      # leg pixels in the ring before its colour counts


@dataclass(frozen=True)
class Stop:
    """The last stop as drawn: where its disc is, the leg's days, and whether it can be sailed."""
    at: Tuple[int, int]
    days: Optional[int]
    sailable: Optional[bool]      # None: no leg could be seen round it


def _label(e) -> str:
    return (getattr(e, "label", "") or "").strip()


def _find(els, *words) -> Optional[object]:
    return next((e for e in els if _label(e).lower() in words), None)


def buttons(els) -> dict:
    """The planner's three buttons, those that are there, by name."""
    out = {}
    for name in ("cancel", "undo", "save"):
        e = _find(els, name)
        if e is not None and e.cy > 900:
            out[name] = e
    return out


def is_open(els) -> bool:
    """Is the route planner up? Undo is on no other screen of the map, and with it Save."""
    b = buttons(els)
    return "undo" in b and "save" in b


def resupplies(els) -> Optional[int]:
    """How many times the route resupplies, from "Remaining Supply Count: 20(-k)". 0 with the
    count but no "(-k)"; None when the count is not shown, as with one stop or none."""
    text = " ".join(_label(e) for e in els if "supply count" in _label(e).lower())
    if not text:
        return None
    m = re.search(r"\(\s*-\s*(\d+)\s*\)", text)
    return int(m.group(1)) if m else 0


def _gold(rgb) -> np.ndarray:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return (r > 220) & (g > 175) & (g < 235) & (b < 110) & (r - b > 140)


def _chip_is_dark(rgb, cx, cy) -> bool:
    """Is the leg's chip beside it? Mostly dark, round the white of its text and the green ship."""
    row = rgb[max(0, cy - 4):cy + 5, cx + 20:cx + 110]
    return row.size > 0 and float((row.mean(axis=2) < 60).mean()) > 0.4


def last_disc(frame, ignore: Sequence[Tuple[int, int, int, int]] = ()) -> Optional[Tuple[int, int]]:
    """The centre of the yellow disc of the stop added last, or None when there is none."""
    from scipy import ndimage
    rgb = np.asarray(frame.convert("RGB")).astype(np.int16)
    h = rgb.shape[0]
    mask = _gold(rgb)
    mask[: int(h * 0.09)] = False                 # title and tabs
    mask[int(h * 0.88):] = False                  # the buttons; Save is gold too
    for x1, y1, x2, y2 in ignore:
        mask[y1:y2, x1:x2] = False
    lab, _ = ndimage.label(ndimage.binary_closing(mask, iterations=2))
    found = []
    for i, s in enumerate(ndimage.find_objects(lab)):
        w, ht = s[1].stop - s[1].start, s[0].stop - s[0].start
        fill = int((lab[s] == i + 1).sum())
        if not (_DISC_SIZE[0] <= w <= _DISC_SIZE[1] and _DISC_SIZE[0] <= ht <= _DISC_SIZE[1]
                and fill >= _DISC_FILL):
            continue
        cx, cy = (s[1].start + s[1].stop) // 2, (s[0].start + s[0].stop) // 2
        if _chip_is_dark(rgb, cx, cy):
            found.append((fill, (cx, cy)))
    return max(found)[1] if found else None


def leg_days(frame, at: Tuple[int, int], ocr=None) -> Optional[int]:
    """The "Nd" on the chip beside the disc at `at`. Read at full size, with the flag cut off and
    the white text made black on white: the whole chip reads '9d' as 'hgd'."""
    from PIL import Image
    x, y = at
    a = np.asarray(frame.convert("RGB").crop((x + 41, y - 22, x + 115, y + 18)))
    if a.size == 0:
        return None
    # White and grey only: the ship icon after the days is green, and its strokes read as a
    # trailing 'l' ('9dl', live 2026-12-17).
    rgb = a.astype(int)
    white = (rgb.mean(axis=2) > 170) & (rgb.max(axis=2) - rgb.min(axis=2) < 60)
    ink = np.where(white, 0, 255).astype(np.uint8)
    img = Image.fromarray(ink).convert("RGB")
    img = img.resize((img.width * 3, img.height * 3), Image.LANCZOS)
    pad = Image.new("RGB", (img.width + 60, img.height + 40), "white")
    pad.paste(img, (30, 20))
    if ocr is None:
        from actions.sail_actions import _ocr_frame as ocr
    for text, *_ in ocr(pad, min_conf=0.3):
        # '11d' comes back 'lld' (live 2026-12-17): before the d, only digits are drawn.
        m = re.match(r"\W*([0-9lIi|Oo]{1,2})\s*[dD]", str(text))
        if m:
            return int(m.group(1).translate(str.maketrans("lIi|Oo", "111100")))
    return None


def leg_is_sailable(frame, at: Tuple[int, int]) -> Optional[bool]:
    """Green or red, the leg that ends at the disc. None when too little of either shows."""
    rgb = np.asarray(frame.convert("RGB")).astype(np.int16)
    x, y = at
    x1, y1 = max(0, x - _RING[1]), max(0, y - _RING[1])
    box = rgb[y1:y + _RING[1], x1:x + _RING[1]]
    yy, xx = np.mgrid[y1:y1 + box.shape[0], x1:x1 + box.shape[1]]
    d = np.hypot(xx - x, yy - y)
    ring = (d > _RING[0]) & (d < _RING[1])
    for ax1, ax2, ay1, ay2 in (_CHIP, _PLATE):
        ring &= ~((xx > x + ax1) & (xx < x + ax2) & (yy > y + ay1) & (yy < y + ay2))
    r, g, b = box[..., 0], box[..., 1], box[..., 2]
    # The leg's crimson has more blue than green, (215, 12, 56); a low port's red number on its plate
    # has none, (228, 33, 33), and one beside the stop read a green leg as red (live 2026-12-17).
    red = int(((r > 170) & (g < 70) & (b < 100) & (b - g > 25) & ring).sum())
    green = int(((g > 190) & (r < 110) & (b < 150) & ring).sum())
    if max(red, green) < _LEG_PX:
        return None
    return green > red


def read_last_stop(frame, ignore=(), ocr=None) -> Optional[Stop]:
    at = last_disc(frame, ignore)
    if at is None:
        return None
    return Stop(at, leg_days(frame, at, ocr), leg_is_sailable(frame, at))


# ── the screens round it ─────────────────────────────────────────────────────

def gold_button(frame, box: Tuple[int, int, int, int]) -> Optional[Tuple[int, int]]:
    """The centre of the largest gold button inside `box`. The game's positive buttons are told by
    their colour; OmniParser does not always see the save card's OK at all."""
    from scipy import ndimage
    x1, y1, x2, y2 = box
    rgb = np.asarray(frame.convert("RGB").crop(box)).astype(np.int16)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lab, _ = ndimage.label((r > 200) & (g > 150) & (b < 150) & (r - b > 80))
    best = None
    for i, s in enumerate(ndimage.find_objects(lab)):
        w, h = s[1].stop - s[1].start, s[0].stop - s[0].start
        n = int((lab[s] == i + 1).sum())
        if w >= 100 and h >= 35 and (best is None or n > best[0]):
            best = (n, (x1 + (s[1].start + s[1].stop) // 2, y1 + (s[0].start + s[0].stop) // 2))
    return best[1] if best else None


def save_dialog(els, frame=None) -> Optional[Tuple[str, Optional[Tuple[int, int]]]]:
    """The "Save Sailing Route" card: (the name the game filled in, where its OK is). None when
    the card is not up; the OK None when it cannot be found."""
    if not any("can enter up to" in _label(e).lower() for e in els):
        return None
    hint = next(e for e in els if "can enter up to" in _label(e).lower())
    name = next((e for e in els if hint.cy + 20 < e.cy < hint.cy + 140 and e.y2 - e.y1 < 90
                 and abs(e.cx - hint.cx) < 300 and _label(e)
                 and _label(e).lower() not in ("icon", "ok", "okay", "cancel")), None)
    ok = next(((e.cx, e.cy) for e in els
               if _label(e).lower() in ("ok", "okay") and e.cy > hint.cy), None)
    if ok is None and frame is not None:
        ok = gold_button(frame, (hint.cx - 350, hint.cy + 120, hint.cx + 350,
                                 min(frame.height, hint.cy + 420)))
    return (_label(name) if name else "", ok)


def is_expand_dialog(els) -> bool:
    """The card a "+" row raises: another slot, for 1,400 RED GEMS."""
    words = " ".join(_label(e).lower() for e in els)
    return "expand" in words and "currency used" in words


def is_delete_dialog(els) -> bool:
    return any("delete" in _label(e).lower() and "route" in _label(e).lower() for e in els)


def route_rows(els) -> list:
    """The rows of the saved-route list down the left, top first: (name, element)."""
    rows = [e for e in els if e.x1 < 200 and 500 < e.x2 < 720 and 50 < e.y2 - e.y1 < 80
            and 90 < e.cy < 900 and _label(e) and _label(e).lower() != "icon"]
    return [(_label(e), e) for e in sorted(rows, key=lambda e: e.cy)]


def empty_slot(els) -> Optional[object]:
    return next((e for name, e in route_rows(els) if name.lower().startswith("empty slot")), None)
