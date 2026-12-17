"""Which ports in sight hold fewer than 1,000 (or 2,000) of our investment points?

In `Invest` mode each investable port on the world map carries a light plate with our points.
This reads the PLATE, not the number:

    red digits                        below 500
    dark digits, plate 3 digits wide  500 to 999
    plate wide enough for a comma     1,000 or more

WHY NOT THE NUMBER. OmniParser does not see a lone red `5` at all (Lopburi and Pegu, live
2026-12-12), which is exactly the port that needs investing, and it cuts long numbers short
(`60,109` read as `109`). The width has neither problem: over 1,007 numbers read in 350 recorded
maps it separated three digits from four without one error, and in each of the 23 places the two
disagreed, the parser was the one that was wrong.

    digits   1    2    3    4 (with comma)   5     6
    width    44   60   77   105              120   140

BELOW 2,000 (user, 2026-12-13) the width cannot say: `1,904` is as wide as `2,000`. There the first
digit decides, and a `1` is told by its shape: 13 or 14 px wide with one unbroken upright, where
every other digit is 15 to 18 px. A first digit that fits neither is unsure.

PLATES OVERLAP, so a plate is found by its EDGES. Where two touch they are one blob, but the row
just inside a plate's own top or bottom edge still has its full width. What is left unsure (both
edges partly covered) is reported as unsure. It is never called fine.

A COVERED PLATE CAN ALSO BE WRONG ABOUT BEING LOW: under Ceuta's name, Seville's `102,902` shows 66 px
and reads as three digits. So each plate says whether it is WHOLE. Against 142 plates the run tapped
(2026-12-13 to 16), leaving out the port the fleet was in: a whole one that read low was the right
port 87 times in 91, a covered one 7 in 19, and none of the 4 was an overlap.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence, Tuple

import numpy as np

LOW = "low"            # below the line asked for
FINE = "fine"          # at it or above
UNSURE = "unsure"      # a plate is there and cannot be judged

_PLATE_RGB = (219, 211, 206)
_TOLERANCE = 7
_HEIGHT = 43
_HEIGHT_FROM_AFAR = 30
_FOUR_DIGITS_FROM = 95          # between 77 (three digits) and 105 (four and a comma)
_THREE_DIGITS = (72, 84)
_MIN_WIDTH = 22                  # what the ship leaves of a three-digit plate, each side
_MAX_WIDTH = 180
_SHIP_GAP = 26
_WIDEST_NUMBER = 145            # six digits; two plates side by side are wider than this
_FIVE_DIGITS_FROM = 113         # between 105 and 120
_RED_PIXELS_MIN = 50            # measured 236-436 in a red number, 0 in a dark one


@dataclass(frozen=True)
class Plate:
    box: Tuple[int, int, int, int]
    verdict: str
    whole: bool = True           # nothing lies over its edge, so the verdict can be relied on

    @property
    def centre(self) -> Tuple[int, int]:
        x1, y1, x2, y2 = self.box
        return (x1 + x2) // 2, (y1 + y2) // 2


def _runs(row) -> List[Tuple[int, int]]:
    """[start, end) of each stretch of plate colour in one row, bridging hairline gaps."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], row.view(np.int8), [0]))))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2])]


def _edges(mask, step: int) -> List[Tuple[int, int, int]]:
    """(x1, x2, y) of every plate edge: the top ones for step 1, the bottom ones for step -1."""
    h, w = mask.shape
    found: List[Tuple[int, int, int]] = []
    rows = range(6, h - 6) if step == 1 else range(h - 7, 5, -1)
    for y in rows:
        for x1, x2 in _runs(mask[y]):
            if not _MIN_WIDTH <= x2 - x1 <= _MAX_WIDTH:
                continue
            if mask[y - 5 * step, x1 + 6:x2 - 6].mean() > 0.1:
                continue                                   # inside a plate, not at its edge
            if mask[y + 3 * step, x1 + 4:x2 - 4].mean() < 0.9:
                continue                                   # a line, not the start of a plate
            # THE CORNERS ARE ROUND, so the first row is short. Keep the widest of the first few.
            for i, (a1, a2, ay) in enumerate(found):
                if abs(ay - y) <= 5 and a1 < x2 and x1 < a2:
                    if x2 - x1 > a2 - a1:
                        found[i] = (x1, x2, ay)
                    break
            else:
                found.append((x1, x2, y))
    return found


def _is_whole(mask, box) -> bool:
    """Is the plate's colour unbroken just inside all four of its sides?"""
    x1, y1, x2, y2 = box
    h, w = mask.shape
    if x1 < 0 or y1 < 0 or x2 > w or y2 > h:
        return False
    sides = (mask[y1 + 1:y1 + 5, x1 + 6:x2 - 6].mean(axis=1),
             mask[y2 - 5:y2 - 1, x1 + 6:x2 - 6].mean(axis=1),
             mask[y1 + 6:y2 - 6, x1 + 1:x1 + 6].mean(axis=0),
             mask[y1 + 6:y2 - 6, x2 - 6:x2 - 1].mean(axis=0))
    return all(side.max() >= 0.95 for side in sides)


def _is_centred(rgb, box) -> bool:
    """Does the number stand in the middle of the plate? Something over one end of a plate leaves a
    clean edge of its own, and the rest looks whole: `2,801` behind a button read as `801`, and
    `2,011` behind a castle as `011` (live 2026-12-17). The two margins of a number in the open
    differ by 3 px at the most (66 measured), and of those two by 5."""
    x1, y1, x2, y2 = box
    inside = rgb[max(0, y1) + 8:y2 - 8, max(0, x1) + 3:x2 - 3]
    ink = (inside.sum(axis=2) < 520) | ((inside[..., 0] > 170) & (inside[..., 1] < 110))
    columns = np.flatnonzero(ink.sum(axis=0) >= 2)
    return not len(columns) or abs(columns[0] - (ink.shape[1] - 1 - columns[-1])) <= 3


def _starts_with_one(rgb, box):
    """Is the first digit on this plate a `1`? None when it cannot be told."""
    import cv2
    x1, y1, x2, y2 = box
    dark = (rgb[max(0, y1):y2, max(0, x1):x2].sum(axis=2) < 480).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    tall = [(int(x), int(w), i) for i, (x, _, w, h, area) in enumerate(stats)
            if i and 22 <= h <= 28 and area >= 20]
    if not tall:
        return None
    x, w, i = min(tall)
    if not 9 <= x <= 14:
        return None                           # something lies over where the first digit starts
    glyph = labels == i
    upright = glyph.sum(axis=0).max() / stats[i][3]
    if 12 <= w <= 14 and upright >= 0.9:
        return True
    return False if 15 <= w <= 18 else None


def read_plates(frame, *, ignore: Sequence[Tuple[int, int, int, int]] = (),
                below: int = 1000) -> List[Plate]:
    """Every plate on the map. `ignore` holds boxes the map's own buttons cover. `below` is the line
    a port is low under: 1,000 or 2,000, the two a plate can be judged against."""
    if below not in (1000, 2000):
        raise ValueError(f"a plate cannot be judged against {below:,}")
    rgb = np.asarray(frame.convert("RGB")).astype(np.int16)
    mask = (np.abs(rgb - np.array(_PLATE_RGB)) <= _TOLERANCE).all(axis=2)
    red = (rgb[..., 0] > 200) & (rgb[..., 1] < 70) & (rgb[..., 2] < 70)

    boxes: List[Tuple[int, int, int, int]] = [(a, y, b, y + _HEIGHT) for a, b, y in _edges(mask, 1)]
    for a, b, y in _edges(mask, -1):
        top = y - _HEIGHT
        for i, (x1, y1, x2, y2) in enumerate(boxes):
            if abs(y1 - top) <= 8 and x1 < b and a < x2:
                # The two edges of one plate. Whichever is less covered is the wider.
                boxes[i] = (min(x1, a), y1, max(x2, b), y2)
                break
        else:
            boxes.append((a, top, b, y))

    def red_in(b):
        return int(red[max(0, b[1]):max(0, b[3]), max(0, b[0]):max(0, b[2])].sum())

    def is_red(b):
        return red_in(b) >= _RED_PIXELS_MIN

    def red_is_its_own(b):
        """Red digits inside `b` that do not belong to a narrower plate lying across it."""
        own = red_in(b)
        for c in boxes:
            if c[2] - c[0] < b[2] - b[0] and c[2] - c[0] < _FOUR_DIGITS_FROM:
                both = (max(b[0], c[0]), max(b[1], c[1]), min(b[2], c[2]), min(b[3], c[3]))
                if both[0] < both[2] and both[1] < both[3]:
                    own -= red_in(both)
        return own >= _RED_PIXELS_MIN

    # THE FLEET'S OWN ICON STANDS ON ITS PORT'S PLATE and cuts it in two. The halves are put back
    # together when they make one plate; a red half is left alone, since it is low either way.
    boxes.sort()
    for i in range(len(boxes) - 1, 0, -1):
        for k in range(i - 1, -1, -1):
            a, b = boxes[k], boxes[i]
            if (abs(a[1] - b[1]) <= 3 and 0 < b[0] - a[2] <= _SHIP_GAP
                    and _THREE_DIGITS[0] <= b[2] - a[0] <= _WIDEST_NUMBER
                    and not is_red(a) and not is_red(b)):
                boxes[k] = (a[0], a[1], b[2], a[3])
                del boxes[i]
                break

    out = []
    for x1, y1, x2, y2 in boxes:
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        if any(a <= cx <= c and b <= cy <= d for a, b, c, d in ignore):
            continue
        width = x2 - x1
        if red_is_its_own((x1, y1, x2, y2)):
            verdict = LOW
        elif width >= _FIVE_DIGITS_FROM or (width >= _FOUR_DIGITS_FROM and below == 1000):
            verdict = FINE
        elif width >= _FOUR_DIGITS_FROM:
            verdict = {True: LOW, False: FINE, None: UNSURE}[
                _starts_with_one(rgb, (x1, y1, x2, y2))]
        elif x1 <= 0 or x2 >= frame.width:
            # CUT BY THE SCREEN'S EDGE, so this is not its width: Pasay's `1,000` showed 83 px and
            # passed for three digits (live 2026-12-12 at Kochi).
            verdict = UNSURE
        elif _THREE_DIGITS[0] <= width <= _THREE_DIGITS[1]:
            verdict = LOW
        else:
            verdict = UNSURE
        out.append(Plate((x1, y1, x2, y2), verdict, _is_whole(mask, (x1, y1, x2, y2))
                         and _is_centred(rgb, (x1, y1, x2, y2))))
    return out


def read_plates_from_afar(frame, *, ignore: Sequence[Tuple[int, int, int, int]] = (),
                          below: int = 1000) -> List[Plate]:
    """`read_plates` for the map zoomed out one step, where a plate is 30 px high instead of 43: the
    picture is enlarged to the size the numbers above were measured at. Clouds and coasts make
    plates of their own there, so only a WHOLE one is worth believing."""
    from PIL import Image
    k = _HEIGHT / _HEIGHT_FROM_AFAR
    large = frame.convert("RGB").resize((round(frame.width * k), round(frame.height * k)),
                                        Image.LANCZOS)
    found = read_plates(large, ignore=[tuple(v * k for v in box) for box in ignore], below=below)
    return [Plate(tuple(round(v / k) for v in p.box), p.verdict, p.whole) for p in found]


def is_from_afar(frame) -> bool:
    """Is this the map one step out? Told by the size of its plates; no when it shows too few."""
    afar = sum(p.whole for p in read_plates_from_afar(frame))
    return afar >= 2 and afar > sum(p.whole for p in read_plates(frame))


def plate_under_the_ship(frame) -> bool:
    """Is the fleet, in the middle of the centred map, standing on a port's plate?

    Its edges show round the icon. Measured over 250 recorded maps with the ship there: 384 or
    more plate pixels on a port, 20 or fewer at sea.
    """
    mx, my = frame.width // 2, frame.height // 2
    box = frame.convert("RGB").crop((mx - 26, my - 24, mx + 26, my + 22))
    near = np.abs(np.asarray(box).astype(np.int16) - np.array(_PLATE_RGB)) <= _TOLERANCE
    return int(near.all(axis=2).sum()) >= 250
