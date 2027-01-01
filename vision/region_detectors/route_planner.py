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
from types import SimpleNamespace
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
    """Is the leg's chip beside it? Mostly dark, round the white of its text and the green ship.

    THE CHIP IS SEE-THROUGH. Live 2026-12-18 at Kochi it lay over two light investment plates and
    read 37% dark against a bar of 40%, so the stop the tap had added was judged missing, twice,
    until the route could not be planned. Open sea is about 77 bright and never counts, so 30%
    still asks for the chip and not for the water."""
    row = rgb[max(0, cy - 4):cy + 5, cx + 20:cx + 110]
    if row.size == 0:
        return False
    dark = row.mean(axis=2) < 60
    # THE STOP BEFORE CAN COVER IT. Its resupply cost, a light tag, is drawn just above it, and
    # when the new stop is a day away the tag lies over the new chip from the flag on (Ceylon to
    # Kochi, live 2026-12-20: 0.14 dark overall, the flag's own 30 px 0.43). So the flag, right
    # beside the disc, answers for the chip: dark round a WHITE flag. Dark alone is not enough,
    # one level in the gold scales of a market have a dark-rimmed icon beside them (0.31-0.37
    # dark, 0.00 white; a chip's flag is 0.26-0.30 white).
    flag = row[:, :30]
    return float(dark.mean()) > 0.3 or (float(dark[:, :30].mean()) > 0.3
                                       and float((flag.min(axis=2) > 200).mean()) > 0.1)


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


def disc_from_its_edge(frame) -> Optional[Tuple[int, int]]:
    """Where the last stop's disc is when a tag covers most of it: from the gold still showing on
    its right, beside its chip. One level in, Calais's cost tag left a sliver of Antwerp's badge
    and the whole of its `1d` (live 2026-12-21). None when no gold shows beside a chip."""
    from scipy import ndimage
    rgb = np.asarray(frame.convert("RGB")).astype(np.int16)
    h = rgb.shape[0]
    mask = _gold(rgb)
    mask[: int(h * 0.09)] = False
    mask[int(h * 0.88):] = False
    lab, _ = ndimage.label(ndimage.binary_dilation(mask, iterations=8))    # the pieces of one disc
    r = _DISC_SIZE[1] // 2 - 4                    # a disc is 32 px across
    found = []
    for i, s in enumerate(ndimage.find_objects(lab)):
        ys, xs = np.nonzero(mask[s] & (lab[s] == i + 1))
        if len(xs) < _LEG_PX:
            continue
        cx = int(s[1].start + xs.max()) + 1 - r
        cy = int(s[0].start + (ys.min() + ys.max()) // 2)
        if xs.max() - xs.min() < _DISC_SIZE[1] and _chip_is_dark(rgb, cx, cy):
            found.append((len(xs), (cx, cy)))
    return max(found)[1] if found else None


def castle_under(frame, at: Tuple[int, int]) -> float:
    """How much of the spot a stop's badge covers was castle, in the map BEFORE the tap.

    A port's badge is drawn over its castle; a waypoint on the sea covers only water (user,
    2026-12-18). Measured on 13 port stops, 0.17-0.36; the sea point between Santo Domingo and San
    Juan, 0.00.

    A PORT WITH A TRADE EVENT HAS A YELLOW CASTLE: Edinburgh was taken back twice as open sea on the
    way to its own bazaar (2026-12-29). Edinburgh 0.32 yellow and Copenhagen 0.41, with no white;
    the nations' emblems are a purer yellow, with next to no blue."""
    rgb = np.asarray(frame.convert("RGB")).astype(np.int16)
    x, y = int(at[0]), int(at[1])
    spot = rgb[max(0, y - 15):y + 16, max(0, x - 15):x + 16]
    if not spot.size:
        return 0.0
    r, g, b = spot[..., 0], spot[..., 1], spot[..., 2]
    white = spot.min(axis=2) > 200
    yellow = (r > 200) & (g > 180) & (b > 80) & (r - b > 70)
    return float((white | yellow).mean())


def emblem_over(frame, at: Tuple[int, int]) -> bool:
    """Is the spot under a nation's emblem, which hides the castle? Algiers 0.79 emblem yellow (2027-01-01)
    and another 0.65; castles, event castles, sea, ice and desert 0.00."""
    x, y = int(at[0]), int(at[1])
    spot = np.asarray(frame.convert("RGB")).astype(np.int16)[max(0, y - 15):y + 16, max(0, x - 15):x + 16]
    if not spot.size:
        return False
    return float(((spot[..., 0] > 190) & (spot[..., 1] > 170) & (spot[..., 2] <= 80)).mean()) > 0.3


# One level in, a port's number stands under its name, a flag's width to the left of the name's
# middle (San Juan, 2026-12-18: name at (1230, 492), number at (1200, 543)).
_PLATE_UNDER_NAME = (-30, 51)


def name_label(name: str, frame, els):
    """One level in, the element that is `name`'s name, nearest the middle; None when not in view."""
    from difflib import SequenceMatcher
    want = name.lower().strip()

    def names_it(e) -> bool:
        label = (getattr(e, "label", "") or "").lower().strip()
        if len(label) < 3:
            return False
        if label == want or SequenceMatcher(None, label, want).ratio() >= 0.85:
            return True
        # The parse can cut a long name short ('Santo' for Santo Domingo, 2026-12-18).
        return len(label) >= 5 and len(label) >= 0.35 * len(want) and want.startswith(label)

    found = [e for e in els if names_it(e)]
    if not found:
        return None
    return min(found, key=lambda e: abs(e.cx - frame.width / 2) + abs(e.cy - frame.height / 2))


# A village has no number; its name stands over its house. This far under the name is where a number
# would be if the house were a castle (Qashqai and Nubia, 2026-12-25: the house 14 under the name).
_VILLAGE_UNDER_NAME = (0, 48)


def village_plate_of(name: str, frame, els) -> Optional[Tuple[float, float]]:
    """`plate_of` for a village, which is drawn without a flag or a number."""
    label = name_label(name, frame, els)
    if label is None:
        return None
    return float(label.cx + _VILLAGE_UNDER_NAME[0]), float(label.cy + _VILLAGE_UNDER_NAME[1])


def _is_number(e) -> bool:
    return bool(re.fullmatch(r"[\d,.]{3,}", (getattr(e, "label", "") or "").strip()))


def plate_of(name: str, frame, els) -> Optional[Tuple[float, float]]:
    """One level in from where routes are planned, where is `name`'s number? Found by the NAME the
    map draws over it, which the level the route is planned at leaves out. None when the name is
    not in view."""
    label = name_label(name, frame, els)
    if label is None:
        return None
    guess = (label.cx + _PLATE_UNDER_NAME[0], label.cy + _PLATE_UNDER_NAME[1])
    numbers = [e for e in els
               if _is_number(e) and abs(e.cx - guess[0]) < 60 and abs(e.cy - guess[1]) < 25]
    if numbers:
        best = min(numbers, key=lambda e: abs(e.cx - guess[0]) + abs(e.cy - guess[1]))
        return float(best.cx), float(best.cy)
    return float(guess[0]), float(guess[1])


# One level in, another port's number this near the one wanted: from where routes are planned, a
# third as far, the two castles are too close to tell apart by a tap (Kochi and Kozhikode, 120 px
# apart one level in, 42 px from where the route is planned).
_CROWDED = 180


def crowded(at: Tuple[float, float], els) -> bool:
    """One level in: does another port stand within `_CROWDED` of the one whose number is at `at`?

    By its number, or by its NAME: live 2026-12-21 the names of Dover, Calais and Antwerp covered
    each other's numbers, Antwerp was judged to stand alone, and the tap on its castle missed."""
    def away(x, y) -> float:
        return ((x - at[0]) ** 2 + (y - at[1]) ** 2) ** 0.5

    return any((_is_number(e) and 20 < away(e.cx, e.cy) < _CROWDED)
               # its own name puts a number up to 65 px from `at` (see `plate_of`)
               or (re.fullmatch(r"[^\W\d_]{2,}[^\d]*", _label(e))
                   and 66 < away(e.cx + _PLATE_UNDER_NAME[0], e.cy + _PLATE_UNDER_NAME[1]) < _CROWDED)
               for e in els)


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
        # '11d' comes back 'lld' (live 2026-12-17) and '5d' 'Sd' (live 2026-12-20, Kochi and
        # Kozhikode both taken back as unread): before the d, only digits are drawn. The d itself
        # can come back 'c' ('8c' at Natal, the same day).
        m = re.match(r"\W*([0-9lIi|OoSs]{1,2})\s*[dDc]", str(text))
        if m:
            return int(m.group(1).translate(str.maketrans("lIi|OoSs", "11110055")))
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
    name = save_name_field(els)
    ok = next(((e.cx, e.cy) for e in els
               if _label(e).lower() in ("ok", "okay") and e.cy > hint.cy), None)
    if ok is None and frame is not None:
        ok = gold_button(frame, (hint.cx - 350, hint.cy + 120, hint.cx + 350,
                                 min(frame.height, hint.cy + 420)))
    return (_label(name) if name else "", ok)


def route_rows_read_closely(frame, els) -> list:
    """`route_rows`, with the rows the whole-frame parse lost read from a full-resolution crop of
    each place a row can be: above the first, in a gap, below the last until one says nothing.

    The list is see-through, so a label on the map behind is boxed together with a row or splits
    it. Live 2026-12-18 an Empty Slot came back as "451", and at Cayenne three of four rows were
    lost: the one seen was deleted, a kept route, with an unkept one standing above it."""
    rows = route_rows(els)
    if frame is None or not rows:
        return rows
    first = rows[0][1]
    # The rows boxed with no name, the "+" ones among them, and the bins down the right edge, one a
    # row, give the pitch where named rows do not.
    marks = sorted([e.cy for e in els if 40 < e.y2 - e.y1 < 80 and 100 < e.cy < 900
                    and (590 < e.x1 and e.x2 < 690 or e.x1 < 200 and 500 < e.x2 < 720)])
    steps = sorted(b - a for a, b in zip(marks, marks[1:]) if 50 < b - a < 75)
    pitch = steps[len(steps) // 2] if steps else (first.y2 - first.y1) + 4
    known = [e.cy for _, e in rows]
    places = [cy for k in range(1, 10) if (cy := known[0] - k * pitch) > 100]
    for a, b in zip(known, known[1:]):
        places += [a + k * pitch for k in range(1, round((b - a) / pitch))]
    from actions.sail_actions import _ocr_frame
    half = min(31, (first.y2 - first.y1) // 2)

    def read(cy) -> str:
        # A NUMBER THE READER DROPPED IS READ AGAIN, A LITTLE HIGHER AND LOWER, never taken from the
        # orange count of stops beside it. Live 2026-12-29 "Sailing Route 4" with 3 stops came back
        # as "Sailing Route", "3": the route was not found and the run stopped at Hangzhou.
        name = ""
        for at in (cy, cy - 4, cy + 4):
            name = read_at(at)
            if name != "Sailing Route":
                break
        return name

    def read_at(cy) -> str:
        box = (first.x1, max(0, cy - half), first.x2, cy + half)
        crop = frame.convert("RGB").crop(box)
        words = sorted(_ocr_frame(crop, min_conf=0.3), key=lambda w: w[2])
        words = [w for w in words if abs(w[3] - half) < 12]
        level = [str(text).strip() for text, _, _, y in words]
        said = " ".join(str(w[0]).strip() for w in words if not _on_the_count(crop, w[2], w[3]))
        if "empty slot" in said.lower():
            return "Empty Slot"
        game_named = re.search(r"Sailing\b.*?\bRoute (\d+)", said)
        if game_named:
            return f"Sailing Route {game_named.group(1)}"
        if re.fullmatch(r"Sailing Route", said.strip()):
            return "Sailing Route"
        # The name is on the left, up to its count of stops; labels behind follow that.
        end = next((i for i, w in enumerate(level) if w.isdigit()), None)
        return " ".join(level[:end]).strip(" ().,'\"") if end else ""

    # THE BIN SAYS WHICH ROWS ARE ROUTES: every saved one has it, an empty slot and a "+" never do.
    # Live 2026-12-19 at Doha the Empty Slot was read as "70", a port's number behind it, so every
    # slot looked taken and a kept route was deleted.
    read_well = []
    for name, e in rows:
        if not re.fullmatch(r"Sailing Route \d+|Empty Slot", name):
            close = read(e.cy)
            if close == "Empty Slot" or re.fullmatch(r"Sailing Route \d+", close):
                name = close
            elif not _has_a_bin(frame, e):
                continue
        read_well.append((name, e))
    below = known[-1] + pitch
    while (name := read(below)) and below < 900:
        places.append(below)
        below += pitch
    for cy in places:
        name = read(cy)
        if name:
            read_well.append((name, SimpleNamespace(
                label=name, x1=first.x1, y1=max(0, cy - half), x2=first.x2, y2=cy + half,
                cx=(first.x1 + first.x2) // 2, cy=cy, element_type="text")))
    return sorted(read_well, key=lambda r: r[1].cy)


def route_end(els) -> str:
    """Where the chosen route ends, as its panel says: the name beside the "None" menu, above the
    button that sails there. "" when it is not read. Port names on the map stand near it, so it is
    taken by its place in the panel: level with the menu, and the nearest on its left."""
    button = next((e for e in els if e.cy > 900 and re.match(r"(go|move) to", _label(e).lower())), None)
    if button is None:
        return ""
    menu = next((e for e in els if _label(e).lower() == "none" and 40 < button.cy - e.cy < 120), None)
    if menu is None:
        return ""
    names = [e for e in els if abs(e.cy - menu.cy) < 15 and 0 < menu.cx - e.cx < 340
             and _label(e).lower() != "icon"]
    return _label(max(names, key=lambda e: e.cx)) if names else ""


def _on_the_count(crop, x, y) -> bool:
    """Is this word the count of stops? It stands on an orange patch; the route's name never does."""
    spot = np.asarray(crop.crop((x - 14, y - 12, x + 14, y + 12))).astype(np.int16)
    r, g, b = spot[..., 0], spot[..., 1], spot[..., 2]
    return float(((r > 200) & (g > 110) & (b < 110)).mean()) > 0.4


def _has_a_bin(frame, row) -> bool:
    """Is the bin drawn at the row's right end? Measured: 31-37% of the spot is bright, else 0%."""
    spot = np.asarray(frame.convert("L").crop((row.x2 - 56, row.cy - 20, row.x2 - 18, row.cy + 20)))
    return float((spot > 170).mean()) > 0.15


def save_name_field(els) -> Optional[object]:
    """The save card's name field, read by the text in it: the line between the hint and the OK.

    By the hint's TOP, never its centre: live 2026-12-18 the hint came back as one button over
    most of the card (y 328-723), its centre level with the name, and the field was not found."""
    hint = next((e for e in els if "can enter up to" in _label(e).lower()), None)
    if hint is None:
        return None
    ok = next((e for e in els if _label(e).lower() in ("ok", "okay") and e.cy > hint.y1), None)
    below = ok.cy - 40 if ok is not None else hint.y1 + 300
    return next((e for e in els if hint.y1 + 50 < e.cy < below and e.y2 - e.y1 < 90
                 and abs(e.cx - hint.cx) < 300 and _label(e)
                 and "can enter up to" not in _label(e).lower()
                 and _label(e).lower() not in ("icon", "ok", "okay", "cancel")), None)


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
