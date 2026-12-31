"""The amount printed on a goods thumbnail, read by comparing it with the game's own ten digits.

    read_number(frame, picture_of_card(card))    ->  Reading(value=1181, why="")
    read_number(frame, picture_of_tile(box))     ->  Reading(value=None, why="a digit of 181 fits badly")

It takes the box of the picture itself, a square of 121 px. `picture_of_card` gives it for a goods card and
`picture_of_tile` for a tile in the hold, the cart or a dialog. The box may be 12 px off either way.

The game sets every such number the same way: one font, one size, one spacing, white, green, red or dimmed,
with a black outline. So nothing is learned here. Each shape is laid on the picture and must be light where
the digit is and BLACK where its outline is. The outline is what tells a 1 from the bright handle of a spoon,
which the text reader took for one (Silverware's 142 as 1,142).

UNSURE IS AN ANSWER. No number is given when a digit fits badly, when a second digit fits nearly as well, or
when anything beside the number might be one more digit. The limits were set on training runs only: see
docs/number_reader_plan.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

_KEPT = Path(__file__).resolve().parents[1] / "data" / "reference"
_SHAPES = "0123456789,"
_PICTURE = 121                        # a thumbnail's side


@dataclass(frozen=True)
class _Size:
    """How the number is set on a tile of one size, in px."""
    shapes: str                       # the file with the shapes
    high: int                         # a shape's own cut
    wide: int
    round: int                        # how far the outline reaches, squared
    digit: float                      # how much room each takes in the line; the comma 6.4 on the overflow card
    comma: float                      # and 8.4 on a market page, so a thousand is looked for `give` round it
    give: int
    beside: tuple[int, int]           # a neighbour stands this far off, with a comma between or without
    last_at: tuple[int, int]          # where the last digit's cut begins, x and y from the picture's corner
    reach: tuple[int, int]            # and how far round there it is looked for
    empty: float = 0.85               # no digit is there; between this and `_FITS` nobody knows
    white: bool = False               # always white, so gold and red behind it are as good as black


_LARGE = _Size("number_glyphs.npz", 29, 18, 6, 14.6, 7.6, 2, (12, 26), (100, 93), (16, 14))
_SMALL = _Size("number_glyphs_small.npz", 22, 14, 4, 11.2, 5.7, 2, (9, 20), (72, 67), (11, 10), 0.90, True)    # 91 px

_LIGHT = 165                          # the least a card's own ground has in any colour: 196 and 236, dimmed 98
_SIDE_OFF = 4                         # px a picture's measured side may differ from 121

_FITS = 0.93                          # a digit is there
_CLEARER = 0.05                       # by how much the best digit beats the next
_LIKE_BRIGHT = 0.25                   # all digits of a number are as bright as each other


@dataclass(frozen=True)
class Reading:
    value: Optional[int]
    why: str = ""                     # why there is no value
    fit: float = 0.0                  # the worst digit's fit
    clearer: float = 0.0              # the least by which a digit beat the next best
    left: float = 0.0                 # how well anything fits left of the number
    at: tuple = ()                    # where the last digit was, from where it was looked for


@lru_cache(None)
def _shapes(size: _Size) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For every shape, at each of its steps: its light scaled to length 1, the pixels that count, digit and
    outline, and its length."""
    with np.load(_KEPT / size.shapes) as kept:
        light = np.stack([kept[f"c{ord(c)}"].reshape(-1, size.high, size.wide) for c in _SHAPES]).astype(np.float32)
    counts = np.zeros(light.shape, bool)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            if dy * dy + dx * dx <= size.round:
                counts |= np.roll(light > 0.5, (dy, dx), (2, 3))
    light = np.where(counts, light, 0)
    length = np.sqrt((light ** 2).sum(axis=(2, 3)))
    flat = light.reshape(*light.shape[:2], -1)
    return flat / length[..., None], counts.reshape(*light.shape[:2], -1).astype(np.float32), length


def picture_of_card(card) -> tuple[int, int, int, int]:
    """The thumbnail of a goods card, from the card's top left corner: its bottom is what gets cut short."""
    x, y = int(card.x1) + 9, int(card.y1) + 9
    return x, y, x + _PICTURE, y + _PICTURE


def picture_of_tile(box: Sequence[int]) -> tuple[int, int, int, int]:
    """The thumbnail of a tile in the hold, the cart or a dialog, from the box the parser gives it. From the
    RIGHT edge: a tile half slid under the panel's rim keeps that one, and the number stands beside it."""
    x, y = int(box[2]) - 128, int(box[1]) - 1
    return x, y, x + _PICTURE, y + _PICTURE


def _fits(light: np.ndarray, size: _Size) -> tuple[np.ndarray, np.ndarray]:
    """How well every shape fits at every place, 0 to 1 whatever the brightness, and how bright it is there."""
    shapes, counts, length = _shapes(size)
    places = np.lib.stride_tricks.sliding_window_view(light, (size.high, size.wide))
    rows, cols = places.shape[:2]
    flat = places.reshape(rows * cols, -1)
    squares, fits, bright = flat ** 2, 0, 0
    for step in range(shapes.shape[1]):
        along = flat @ shapes[:, step].T
        fit = along / (np.sqrt(squares @ counts[:, step].T) + 1e-3)
        bright = np.where(fit > fits, along / length[:, step], bright)
        fits = np.maximum(fits, fit)
    return fits.T.reshape(-1, rows, cols), bright.T.reshape(-1, rows, cols)


def read_number(frame, tile: Sequence[int]) -> Reading:
    """The number at the lower right of the thumbnail `tile` (x1, y1, x2, y2) of `frame` (a picture or array).
    A tile of about 91 px is a material's on a village's Trade List, any other is taken for one of 121."""
    size = _SMALL if len(tile) > 2 and tile[2] - tile[0] < 106 else _LARGE
    digit, comma_room, beside, reach_x, reach_y = size.digit, size.comma, size.beside, *size.reach
    x0 = int(tile[0]) + size.last_at[0]
    y0 = int(tile[1]) + size.last_at[1]
    top, right = y0 - reach_y, x0 + reach_x + size.wide + round(digit + comma_room) + 2   # and a comma and a digit on
    left = x0 - reach_x - round(5 * digit + comma_room) - 8
    if hasattr(frame, "crop"):
        strip = np.asarray(frame.convert("RGB").crop((left, top, right, y0 + reach_y + size.high)))
    else:
        inside = np.asarray(frame)[max(top, 0):y0 + reach_y + size.high, max(left, 0):right]
        strip = np.zeros((y0 + reach_y + size.high - top, right - left, 3), np.uint8)
        dy, dx = max(-top, 0), max(-left, 0)
        strip[dy:dy + inside.shape[0], dx:dx + inside.shape[1]] = inside
    fits, bright = _fits((strip.min(axis=2) if size.white else strip.max(axis=2)).astype(np.float32), size)
    digits, comma = fits[:10], fits[10]

    # The row is where a digit fits best; the last digit is the rightmost that fits in it.
    near = digits[:, :, x0 - reach_x - left:][:, :, :2 * reach_x + 1].max(axis=0)
    row = int(np.unravel_index(near.argmax(), near.shape)[0])
    there = np.nonzero(near[row] >= _FITS)[0]
    if not len(there):
        return Reading(None, "no digit fits", fit=float(near.max()))
    end = there[-1]
    end = end - 3 + int(near[row, max(end - 3, 0):end + 1].argmax()) if end >= 3 else int(near[row, :end + 1].argmax())
    at = (end - reach_x, row - reach_y)
    x = float(end + x0 - reach_x - left)

    def best(place: float, reach: int = 1) -> tuple[float, float, int, int]:
        """The digit that fits best about `place`: its fit, its lead over the next, itself, and where."""
        found = []
        for d in range(10):
            mid = round(place) - (d == 1)
            lo = max(mid - reach, 0)
            part = digits[d, row, lo:mid + reach + 1]
            found.append((float(part.max()), d, lo + int(part.argmax())) if part.size else (0.0, d, 0))
        found.sort(reverse=True)
        return found[0][0], found[0][0] - found[1][0], found[0][1], found[0][2]

    def anything(first: float, last: float) -> float:
        """How well any digit or comma fits anywhere between the two places."""
        return float(fits[:, row, max(round(first), 0):round(last) + 1].max(initial=0))

    # A box too far to one side shows part of the number, and a part reads as well as the whole.
    if row in (0, near.shape[0] - 1) or end in (0, near.shape[1] - 1):
        return Reading(None, "the number is at the edge of where it was looked for", at=at)
    if anything(x + beside[0], x + beside[1]) > size.empty:
        return Reading(None, "there may be one more digit on the right", at=at)

    text, fit, clearer, lights = "", 1.0, 1.0, []
    x += int(digits[:, row, round(x)].argmax()) == 1
    while True:
        f, lead, d, col = best(x, size.give if len(text) == 3 else 1)
        fit, clearer, text = min(fit, f), min(clearer, lead), str(d) + text
        lights.append(float(bright[d, row, col]))
        middle = col + (d == 1)
        x = middle if len(text) == 4 else 0.5 * (x + middle)       # follow the line, without jumping about
        if len(text) == 5:
            return Reading(None, f"more digits than an amount has: {text}", fit, clearer, 1.0, at)
        # The next digit stands beside this one; the fourth beyond a comma, except on the barter panel.
        step, spot = digit, round(x - digit / 2 - comma_room / 2)
        if len(text) == 3 and comma[row, spot - 2:spot + 3].max() >= _FITS:
            step += comma_room
        if best(x - step, size.give if len(text) == 3 else 1)[0] >= _FITS:
            x -= step
            continue
        rest = anything(x - beside[1], x - beside[0])
        break

    def unsure(why: str) -> Reading:
        return Reading(None, why, fit, clearer, rest, at)

    if fit < _FITS:
        return unsure(f"a digit of {text} fits badly")
    if clearer < _CLEARER:
        return unsure(f"a digit of {text} could be another")
    if rest > size.empty:
        return unsure(f"there may be one more digit left of {text}")
    if min(lights) < (1 - _LIKE_BRIGHT) * max(lights):
        return unsure(f"the digits of {text} are not equally bright")
    if len(text) > 1 and text[0] == "0":
        return unsure(f"{text} begins with a 0")
    return Reading(int(text), "", fit, clearer, rest, at)


_agreed: dict = {}


def compare(what: str, old: Optional[int], frame, tile: Sequence[int], read=None) -> None:
    """Today's reading beside this reader's, in the log and nowhere else: it decides nothing until a live
    run has shown that it is right wherever the two differ (docs/number_reader_plan.md)."""
    from loguru import logger
    try:
        new = (read or read_number)(frame, tile)
    except Exception as exc:              # noqa: BLE001 - a comparison never stops a run
        logger.info(f"[numbers] {what}: not compared: {exc}")
        return
    if new.value is not None and new.value == old:
        _agreed[what] = _agreed.get(what, 0) + 1
        return
    logger.info(f"[numbers] {what}: today {old}, by shape {new.value}"
                + (f" ({new.why})" if new.why else "") + f"; {_agreed.get(what, 0)} agreed before")


def thumbnails(frame, within: Optional[Sequence[int]] = None, side: int = _PICTURE) -> list[tuple[int, int, int, int]]:
    """Every picture of `side` px that stands on a LIGHT card, found by its own edges: what is dark, square and has
    light all round it. For the screens where the parser gives no box for the tile, the discard card and the
    barter panel; and with `side` 91 the materials of a village's Trade List. Whatever lies behind a dialog is dimmed, so nothing there is found.

    `within` (x1, y1, x2, y2) is where to look. Top to bottom, then left to right."""
    import cv2

    x0, y0, x1, y1 = (int(v) for v in within) if within is not None else (0, 0, 10 ** 6, 10 ** 6)
    seen = np.asarray(frame.convert("RGB") if hasattr(frame, "convert") else frame)[max(y0, 0):y1, max(x0, 0):x1]
    dark = (seen.min(axis=2) < _LIGHT).astype(np.uint8)
    _count, _labels, stats, _middles = cv2.connectedComponentsWithStats(dark, connectivity=4)
    out = []
    for x, y, wide, high, _area in stats[1:]:
        if abs(wide - side) <= _SIDE_OFF and abs(high - side) <= _SIDE_OFF:
            left, top = int(x + wide) - side + max(x0, 0), int(y) + max(y0, 0)
            out.append((left, top, left + side, top + side))
    return sorted(out, key=lambda b: (b[1], b[0]))


def picture_beside(pictures: Sequence[tuple], line) -> Optional[tuple[int, int, int, int]]:
    """Of `pictures`, the one left of a line of text (an element), at its height: the good being made on the
    barter panel stands left of `Trade Quantity`. The nearest if there are several."""
    middle = (line.y1 + line.y2) / 2
    level = [b for b in pictures if b[1] - 15 < middle < b[3] + 15 and b[0] < line.x2]
    return max(level, key=lambda b: b[0], default=None)
