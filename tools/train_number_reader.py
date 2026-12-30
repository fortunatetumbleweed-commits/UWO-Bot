"""The pictures the number reader is trained on: numbers drawn as the game draws them, on its own thumbnails.

    python -m tools.train_number_reader glyphs    # cut the ten digits and the comma out of recorded frames
    python -m tools.train_number_reader small     # and make them 0.74 as large, for the tiles of 91 px
    python -m tools.train_number_reader sheet     # data/reports/number_check/drawn.png: drawn beside real

NOT TRAINED YET: there is no model here. The plan is in docs/number_reader_plan.md.

NEVER FROM THE TEST SETS: not from a held-back run, not from a run a `spoon` number came from, and not from a
run or a day with Silverware in it.
"""
from __future__ import annotations

import json
import random
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Optional

import numpy as np
from PIL import Image
from scipy import ndimage

from tools.frame_index import rows
from tools.number_check_set import PAGE, SPOON, frame_path, truth

GLYPHS = SPOON.with_name("number_glyphs.npz")
CHARACTERS = "0123456789,"
STRIP = (44, 119)                       # a thumbnail's number and the picture beside it: high, wide
_FOOT = 31                              # the line the digits stand on, from the strip's top
# Measured on 500 numbers: every digit takes 14.6 px and stands in the middle of it, a 1 a pixel left of the
# middle, and a comma takes 8.4. The last digit's middle is 18 px from the strip's edge.
_DIGIT, _COMMA, _LAST = 14.6, 8.4, 18
# The days Silverware was carried: a hold shows its picture without its name, so words cannot find it.
_SILVERWARE_DAYS = ("2026-10-10", "2026-10-11", "2026-12-29", "2026-12-30")


@lru_cache(None)
def _tested_runs() -> frozenset:
    return frozenset(Path(r["frame"]).parent.name for r in truth(SPOON))


def may_train_on(row: dict) -> bool:
    """Is this row of the frame index allowed in the training pictures?"""
    return not (row["held_back"] or row["run"] in _tested_runs()
                or any(day in row["run"] for day in _SILVERWARE_DAYS))


def market_frames(seed: int = 0) -> Iterator[tuple[Path, list[dict]]]:
    """Recorded market pages that may be trained on, in a random order, with what was read on them."""
    some = [p for row, p in rows() if may_train_on(row) and row["elements"] and "barter_cmd" in row["run"]]
    random.Random(seed).shuffle(some)
    for path in some:
        elements = json.loads(path.with_suffix(".json").read_text())["omni"]
        words = " ".join(e["label"].lower() for e in elements)
        if "purchase" in words and "sell" in words and "silverware" not in words:
            yield path, elements


def is_outlined(strip: np.ndarray) -> bool:
    """Black all round the light of the digits: a thumbnail's number, and not a price on its brown bar."""
    if strip.shape[:2] != STRIP:
        return False
    last = strip[_FOOT - 22:_FOOT + 5, -29:-7].astype(float)                    # the last digit and round it
    white = last.min(axis=2) > 150
    ring = ndimage.binary_dilation(white, iterations=3) & ~ndimage.binary_dilation(white, iterations=1)
    return bool(ring.any()) and float(np.median(last.max(axis=2)[ring])) < 60


def stock_numbers(frame: np.ndarray, elements: list[dict]) -> list[dict]:
    """The amounts on a page's goods: 30 px high, in the lower left of a tile of 431."""
    return [e for e in elements if e["element_type"] == "text" and re.fullmatch(r"\d[\d,]*", e["label"])
            and e["confidence"] > 0.95 and 27 <= e["y2"] - e["y1"] <= 33 and 280 < e["y1"] < 800
            and 350 < e["x1"] < 1560 and is_outlined(strip_at(frame, e))]


def _ink(strip: np.ndarray, label: str) -> Optional[list[np.ndarray]]:
    """Each character's own light, cut out about its middle and the line the digits stand on; None unless the
    white pieces are as many as `label` has."""
    light = strip.min(axis=2)
    lab, _ = ndimage.label(light > 150)
    pieces = []
    for i, (y, x) in enumerate(ndimage.find_objects(lab), 1):
        digit = 17 <= y.stop - y.start <= 20 and abs(y.stop - _FOOT) <= 3
        comma = y.start > _FOOT - 7 and y.stop > _FOOT
        if x.stop - x.start < 17 and (digit or comma):
            pieces.append((x.start, x.stop, y.stop, i))
    pieces.sort()
    if len(pieces) != len(label):
        return None
    foot, out = pieces[-1][2], []
    for left, right, _y, i in pieces:
        x = (left + right) // 2
        own = np.where(ndimage.binary_dilation(lab == i, iterations=2), light, 0)
        cut = own[foot - 22:foot + 7, max(0, x - 9):x + 9]
        if cut.shape != (29, 18):
            return None
        out.append(cut)
    return out


def cut_glyphs(enough: int = 40) -> dict[str, np.ndarray]:
    """How much of each pixel is digit, 0 to 1: the middle value over `enough` of each on many pictures. The
    black outline is round every digit, so its soft edge is a mix with black whatever lies behind."""
    seen: dict[str, list] = {c: [] for c in CHARACTERS}
    for path, elements in market_frames():
        frame = np.asarray(Image.open(path).convert("RGB")).astype(float)
        for e in stock_numbers(frame, elements):
            for char, cut in zip(e["label"], _ink(strip_at(frame, e), e["label"]) or ()):
                seen[char].append(cut)
        if all(len(v) >= enough for v in seen.values()):
            break
    return {c: np.clip(np.median(v, axis=0) / 255, 0, 1) for c, v in seen.items()}


def small_glyphs() -> dict[str, np.ndarray]:
    """The shapes as they stand on the 91 px tiles of a Trade List: the same ones, 0.74 as large (against digits cut
    from training frames they fit 0.98 to 0.99). Four of each, half a pixel apart, which matters at this size."""
    high, wide = np.mgrid[0:22, 0:14]
    with np.load(GLYPHS) as kept:
        return {name: np.stack([ndimage.map_coordinates(
            ndimage.gaussian_filter(kept[name].astype(float), 0.5),
            [(high + 0.5 - 17 - down) / 0.74 + 21.5, (wide + 0.5 - 7 - right) / 0.74 + 8.5], order=1)
            for down in (0, 0.5) for right in (0, 0.5)]).astype(np.float32) for name in kept}


def strip_at(frame: np.ndarray, e: dict) -> np.ndarray:
    """The strip a number that was read stands in."""
    right, foot = e["x2"] + 6, e["y2"] + 7
    return frame[foot - STRIP[0]:foot, right - STRIP[1]:right]


def picture_strips(frame: np.ndarray, e: dict) -> list[np.ndarray]:
    """Strips of the same thumbnail with no number on them: the picture above it."""
    right, foot = e["x2"] + 6, e["y2"] + 7 - STRIP[0]
    return [frame[foot - up - STRIP[0]:foot - up, right - STRIP[1]:right] for up in (4, 18, 30)]


@lru_cache(None)
def glyphs() -> dict[str, np.ndarray]:
    with np.load(GLYPHS) as kept:
        return {c: kept[f"c{ord(c)}"] for c in CHARACTERS}


_COLOURS = {"white": (255, 255, 255), "green": (15, 235, 15), "red": (235, 25, 25)}


def number_ink(text: str) -> np.ndarray:
    """`text` as the game sets it, from the strip's right edge leftwards."""
    ink, x = np.zeros((STRIP[0], STRIP[1] + 18)), STRIP[1] + 9 - _LAST + _DIGIT / 2
    for char in reversed(text):
        wide = _COMMA if char == "," else _DIGIT
        left = round(x - wide / 2 - (char == "1")) - 9
        spot = ink[_FOOT - 22:_FOOT + 7, left:left + 18]
        np.maximum(spot, glyphs()[char], out=spot)
        x -= wide
    return ink[:, 9:-9]


def stroke(shape: tuple[int, int], x: float, rng: random.Random) -> np.ndarray:
    """A bright thin upright line about `x`, as a handle or a stem is: slightly leaning, of any length, with a
    soft edge and NO black outline, which is what tells it from a 1."""
    high, wide = shape
    yy, xx = np.mgrid[0:high, 0:wide]
    lean, half = rng.uniform(-0.25, 0.25), rng.uniform(0.8, 3.5)
    line = np.clip(half + 0.5 - np.abs(xx - x - lean * (yy - high / 2)), 0, 1)
    top, bottom = rng.uniform(-10, 18), rng.uniform(28, high + 10)
    return line * np.clip(yy - top, 0, 1) * np.clip(bottom - yy, 0, 1)


def draw(text: str, ground: np.ndarray, rng: random.Random, colour: str = "white", beside: bool = False,
         dim: float = 1.0) -> np.ndarray:
    """One training picture. `beside` puts bright strokes under and just left of the number's first digit."""
    ink, out = number_ink(text), ground.astype(float)
    if beside:
        first = np.nonzero(ink.max(axis=0) > 0.3)[0][0]
        for _ in range(rng.randint(1, 3)):
            line = stroke(STRIP, first - rng.uniform(-6, 16), rng)[..., None]
            shade = np.array([rng.randint(185, 255)] * 3) - np.array([0, rng.randint(0, 12), rng.randint(0, 45)])
            out = out * (1 - line) + shade * line
    # The outline is what lies within 3 px of the ink, soft at its edge.
    near = np.clip(3.6 - ndimage.distance_transform_edt(ink < 0.5), 0, 1)[..., None]
    out = out * (1 - near)
    out = out * (1 - ink[..., None]) + np.array(_COLOURS[colour]) * ink[..., None]
    return np.clip(out * dim, 0, 255).astype(np.uint8)


def an_amount(rng: random.Random) -> str:
    """Every length as often as the others, and a third of them beginning with a 1: that is the digit that gets
    lost and made up."""
    length = rng.choice((1, 2, 3, 4))
    first = "1" if rng.random() < 0.33 else str(rng.randint(0 if length == 1 else 1, 9))
    n = int(first + "".join(str(rng.randint(0, 9)) for _ in range(length - 1)))
    return f"{n:,}" if rng.random() < 0.9 else str(n)


def sheet(count: int = 20, seed: int = 1) -> Image.Image:
    """Real strips above, drawn ones below; the drawn ones on the right half have strokes beside them."""
    rng, real, grounds = random.Random(seed), [], []
    for path, elements in market_frames(seed):
        frame = np.asarray(Image.open(path).convert("RGB"))
        for e in stock_numbers(frame, elements)[:3]:
            real.append(strip_at(frame, e))
            grounds += [g for g in picture_strips(frame, e) if g.shape[:2] == STRIP]
        if len(real) >= count:
            break
    drawn = [draw(an_amount(rng), rng.choice(grounds), rng, rng.choice(("white", "white", "green", "red")),
                  beside=i % 5 > 2, dim=rng.choice((1, 1, 0.5))) for i in range(count * 2)]
    out = Image.new("RGB", (5 * 370, (count // 5 * 3) * 140 + 30), "white")
    for i, strip in enumerate(real[:count] + drawn):
        y = i // 5 * 140 + (30 if i >= count else 0)
        out.paste(Image.fromarray(strip.astype(np.uint8)).resize((STRIP[1] * 3, STRIP[0] * 3), 0), (i % 5 * 370, y))
    return out


def main() -> None:
    if sys.argv[1:] == ["glyphs"]:
        np.savez_compressed(GLYPHS, **{f"c{ord(c)}": g.astype(np.float32) for c, g in cut_glyphs().items()})
    elif sys.argv[1:] == ["small"]:
        np.savez_compressed(GLYPHS.with_name("number_glyphs_small.npz"), **small_glyphs())
    elif sys.argv[1:] == ["sheet"]:
        PAGE.parent.mkdir(parents=True, exist_ok=True)
        sheet().save(PAGE.with_name("drawn.png"))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
