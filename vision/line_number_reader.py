"""Two numbers on lines of thin text: the days of sailing left at sea, and water and food in the ☰ menu.

    read_days(frame, line)      ->  Reading(value=12, why="")       `line`: a box round "12 Days of Sailing Left"
    read_supply(frame, label)   ->  Reading(value=344, why="")      `label`: the parser's box of "Food" or "Water"

The sibling of `number_reader`, for the game's other lettering: thinner, and with no black outline, on the open
sea or a see-through panel. So a shape must stand out from what is close round it, whatever the light. Both
lines are set in one font, whose digits were cut from the game's frames (`data/reference/line_glyphs.npz`).

AT SEA THE NUMBER STANDS BETWEEN TWO THINGS THAT ARE FOUND: the word `Days` and the ship. The text reader took
the ship for a 4 (12 days as 412). Here the digits must fill the room between them, or there is no answer.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Sequence

import numpy as np

from vision.number_reader import Reading

_SHAPES_FILE = Path(__file__).resolve().parents[1] / "data" / "reference" / "line_glyphs.npz"
_DIGIT, _COMMA = 15.5, 7.5            # room in the line
_MIDDLE, _FOOT = 9, 22                # where a digit's cut has its middle and the line it stands on
_DAYS_AT = 16                         # from the middle of the last digit to the cut of `Days`
_SHIP_AT = 41.5                       # from the cut of the ship to the middle of the first digit
_CELL = 271                           # the menu: from the word's own box to its cell's right edge
_LAST = 21                            # from the cell's right edge to the middle of the last digit
_REACH, _UP = 14, 8                   # and how far from there it may be

_FITS = 0.90                          # a digit in the menu
_FITS_AT_SEA = 0.80                   # and at sea, where a pale sky leaves only the letters' soft dark edge
_EMPTY = 0.80
_CLEARER = 0.10
_WORD_FITS = 0.85
_SHIP_FITS = 0.70
_STANDS_OUT = 12                      # how much lighter than its ground anything must be, of 255


class _Shape:
    """A shape to look for: what is light in it, less its mean, over the pixels on it and close round it."""

    def __init__(self, light: np.ndarray, every: int = 1):
        near = np.zeros(light.shape, bool)
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                near |= np.roll(light > 0.5, (dy, dx), (0, 1))
        light, near = light[::every, ::every], near[::every, ::every]
        self.size, self.every = light.shape, every
        self.near = near.astype(np.float32).ravel()
        own = np.where(near, light - light[near].mean(), 0).astype(np.float32)
        self.length = float(np.sqrt((own ** 2).sum()))
        self.own = own.ravel() / self.length

    def fit(self, seen: np.ndarray) -> np.ndarray:
        """How well it fits at every place of `seen`, 1 at best; 0 where nothing stands out."""
        high, wide = (n * self.every for n in self.size)
        if seen.shape[0] < high or seen.shape[1] < wide:
            return np.zeros((1, 1), np.float32)
        places = np.lib.stride_tricks.sliding_window_view(seen, (high, wide))[..., ::self.every, ::self.every]
        flat = places.reshape(places.shape[0] * places.shape[1], -1)
        along, total = flat @ self.own, flat @ self.near
        spread = np.sqrt(np.maximum((flat ** 2) @ self.near - total ** 2 / self.near.sum(), 1e-3))
        return np.where(along / self.length > _STANDS_OUT, along / spread, 0).reshape(places.shape[:2])


@lru_cache(None)
def _shapes() -> dict:
    with np.load(_SHAPES_FILE) as kept:
        out = {",": _Shape(kept["c44"])}
        for d in range(10):                          # digits stand 15.5 px apart: every other one half a pixel off
            light = kept[f"c{ord(str(d))}"]
            out[str(d)] = _Shape(light), _Shape((light + np.roll(light, 1, 1)) / 2)
        out.update(days_coarse=_Shape(kept["days"], 2), ship=_Shape(kept["ship"]))
    return out


def _piece(frame, x1: int, y1: int, x2: int, y2: int, colour: int = 1) -> np.ndarray:
    """The green of a part of the frame: white and orange letters both stand out in it, red ones only in the red
    (`colour` 0). Black beyond the edge."""
    if hasattr(frame, "crop"):
        return np.asarray(frame.convert("RGB").crop((x1, y1, x2, y2)))[..., colour].astype(np.float32)
    seen = np.asarray(frame)[max(y1, 0):max(y2, 0), max(x1, 0):max(x2, 0), colour]
    out = np.zeros((y2 - y1, x2 - x1), np.float32)
    top, left = max(-y1, 0), max(-x1, 0)
    out[top:top + seen.shape[0], left:left + seen.shape[1]] = seen
    return out


def _digit_fits(d: int, seen: np.ndarray) -> np.ndarray:
    whole, half = _shapes()[str(d)]
    return np.maximum(whole.fit(seen), half.fit(seen))


def _digit_at(frame, middle: float, foot: int, reach: int = 1, up: int = 1,
              colour: int = 1) -> tuple[float, float, int, float, int]:
    """The digit that fits best with its middle about there: fit, lead over the next, itself, middle, foot."""
    x, y = round(middle) - _MIDDLE - reach, foot - _FOOT - up
    seen = _piece(frame, x, y, x + 2 * reach + 18, y + 2 * up + 29, colour)
    found = []
    for d in range(10):
        fit = _digit_fits(d, seen)
        row, col = np.unravel_index(int(fit.argmax()), fit.shape)
        found.append((float(fit[row, col]), d, x + int(col) + _MIDDLE, y + int(row) + _FOOT))
    found.sort(reverse=True)
    return found[0][0], found[0][0] - found[1][0], found[0][1], found[0][2], found[0][3]


def _unsure(text: str, fit: float, clearer: float, least: float) -> str:
    if fit < least:
        return f"a digit of {text} fits badly"
    if clearer < _CLEARER:
        return f"a digit of {text} could be another"
    if len(text) > 1 and text[0] == "0":
        return f"{text} begins with a 0"
    return ""


def read_days(frame, line: Sequence[int]) -> Reading:
    """The days of sailing left. `line` (x1, y1, x2, y2) need only hold the line; it may be the same box all
    voyage long."""
    x1, y1, x2, y2 = int(line[0]) - 40, int(line[1]) - 4, int(line[2]) + 4, int(line[3]) + 8
    shapes = _shapes()
    for colour in (1, 0):                            # the last days are written in red
        coarse = shapes["days_coarse"].fit(_piece(frame, x1, y1, x2, y2, colour))
        row, col = np.unravel_index(int(coarse.argmax()), coarse.shape)
        word = float(coarse[row, col])
        if word >= _WORD_FITS:
            break
    else:
        return Reading(None, "the word Days was not found", word)
    x, foot = float(x1 + col - _DAYS_AT), y1 + int(row) + _FOOT

    text, fit, clearer = "", 1.0, 1.0
    while len(text) < 3:
        f, lead, d, middle, _foot = _digit_at(frame, x, foot, 2 if not text else 1, colour=colour)
        if text and f < _FITS_AT_SEA:
            break
        text, fit, clearer, first = str(d) + text, min(fit, f), min(clearer, lead), middle
        x = middle - _DIGIT
    why = _unsure(text, fit, clearer, _FITS_AT_SEA)
    # The ship stands right before the first digit, so none was lost and none was made up.
    left, top = round(first - _SHIP_AT) - 3, foot - 26 - 2
    ship = float(shapes["ship"].fit(_piece(frame, left, top, left + 35 + 6, top + 33 + 4)).max())
    if not why and ship < _SHIP_FITS:
        why = f"no ship stands before {text}"
    return Reading(None if why else int(text), why, fit, clearer, ship)


def read_supply(frame, label: Sequence[int]) -> Reading:
    """Water or food in the ☰ menu, from the parser's box of the word, which is the word alone or its whole cell."""
    x1, y1, x2, y2 = (int(v) for v in label)
    right = x2 if x2 - x1 > 150 else x1 + _CELL
    # The last digit is the rightmost that fits. It is looked for well beyond its place, because a box too far
    # left would otherwise show a part of the number, and a part reads as well as the whole.
    left, top = right - _LAST - _REACH - _MIDDLE, (y1 + y2) // 2 + 12 - _FOOT - _UP
    seen = _piece(frame, left, top, right + 30, top + 29 + 2 * _UP)
    fits = np.stack([_digit_fits(d, seen) for d in range(10)]).max(0)
    row = int(fits.max(axis=1).argmax())
    there = np.nonzero(fits[row] >= _FITS)[0]
    if not len(there):
        return Reading(None, "no digit fits", float(fits.max()))
    if there[-1] > 2 * _REACH:
        return Reading(None, "the number ends further right than it should")
    f, lead, d, x, foot = _digit_at(frame, left + there[-1] + _MIDDLE - 1, top + row + _FOOT)
    text, fit, clearer = str(d), f, lead
    while len(text) < 5:
        step = _DIGIT
        if len(text) == 3:
            comma = _piece(frame, round(x - 11.5) - 11, foot - _FOOT - 1, round(x - 11.5) + 11, foot + 8)
            if _shapes()[","].fit(comma).max() >= _EMPTY:
                step += _COMMA
        f, lead, d, middle, _foot = _digit_at(frame, x - step, foot, 2 if step > _DIGIT else 1)
        if f < _FITS:
            break
        text, fit, clearer, x = str(d) + text, min(fit, f), min(clearer, lead), middle
    beside = _piece(frame, round(x) - 26 - _MIDDLE, foot - _FOOT - 1, round(x) - 11 + _MIDDLE, foot + 8)
    rest = max(float(_digit_fits(d, beside).max()) for d in range(10))
    why = _unsure(text, fit, clearer, _FITS)
    if not why and rest > _EMPTY:
        why = f"there may be one more digit left of {text}"
    return Reading(None if why else int(text), why, fit, clearer, rest)
