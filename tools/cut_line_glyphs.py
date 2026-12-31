"""Cut the shapes `vision/line_number_reader.py` looks for out of the game's own frames.

    python -m tools.cut_line_glyphs         # writes data/reference/line_glyphs.npz

The ten digits and the comma from the ☰ menu's numbers, the word `Days` and the ship from the sea's own line. Only
from runs that may be trained on, and from every other one of them; the limits were checked on the rest too.
"""
from __future__ import annotations

import json
import random
import re
import zlib
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from tools.frame_index import HERE, rows
from tools.train_number_reader import may_train_on

OUT = HERE / "data" / "reference" / "line_glyphs.npz"
A_RUN = 12                                            # frames from one run


def cut_from(run: str) -> bool:
    return zlib.crc32(run.encode()) % 2 == 0


def _pieces(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
    """left, right, top, bottom of every piece of ink, left to right."""
    labels, _n = ndimage.label(mask, np.ones((3, 3)))
    return sorted((s[1].start, s[1].stop, s[0].start, s[0].stop) for s in ndimage.find_objects(labels))


def _menu(frame: np.ndarray, elements: list[dict], seen: dict) -> None:
    for e in elements:
        if not (re.fullmatch(r"\d[\d,]*", e["label"]) and e["confidence"] > 0.97 and 440 < e["y1"] < 620
                and e["x1"] < 800 and 24 < e["y2"] - e["y1"] < 34):
            continue
        green = frame[e["y1"] - 4:e["y2"] + 6, e["x1"] - 12:e["x2"] + 12, 1]
        ground = np.median(green)
        ink = [p for p in _pieces(green > 140) if p[3] - p[2] >= 17 or (p[3] - p[2] < 12 and p[2] > 15)]
        if ground > 70 or len(ink) != len(e["label"]):
            continue
        foot = max(p[3] for p, c in zip(ink, e["label"]) if c != ",")
        for p, c in zip(ink, e["label"]):
            middle = (p[0] + p[1]) // 2
            cut = green[foot - 22:foot + 7, middle - 9:middle + 9]
            if cut.shape == (29, 18):
                seen[f"c{ord(c)}"].append((cut - ground) / (250 - ground))


def _sea(frame: np.ndarray, elements: list[dict], seen: dict) -> None:
    line = next((e for e in elements if re.match(r"\d{1,2} days of sailing", e["label"], re.I)), None)
    if line is None:
        return
    part = frame[line["y1"] - 4:line["y2"] + 8, max(line["x2"] - 330, 0):line["x2"] + 4]
    ground, count = np.median(part[..., 1]), len(line["label"].split()[0])
    ink = [p for p in _pieces(part.min(axis=2) > 150) if p[3] - p[2] >= 13]
    if ground > 105 or len(ink) < count + 4:
        return
    foot, word, first = ink[0][3], ink[count][0], ink[0][0]
    days, ship = part[foot - 22:foot + 9, word - 3:word + 67, 1], part[foot - 26:foot + 7, first - 36:first - 1, 1]
    if days.shape == (31, 70):
        seen["days"].append((days - ground) / (250 - ground))
    if ship.shape == (33, 35):
        seen["ship"].append(ship / 255)


def main() -> None:
    seen, taken = defaultdict(list), Counter()
    some = [(r["run"], p) for r, p in rows() if may_train_on(r) and r["elements"] and cut_from(r["run"])]
    random.Random(9).shuffle(some)
    for run, path in some:
        text = path.with_suffix(".json").read_text().lower()
        for kind, words, take in (("sea", ("days of sailing",), _sea), ("menu", ("total load capacity", '"water'), _menu)):
            if taken[run, kind] < A_RUN and all(w in text for w in words):
                taken[run, kind] += 1
                frame = np.asarray(Image.open(path).convert("RGB")).astype(float)
                take(frame, json.loads(path.with_suffix(".json").read_text())["omni"], seen)
    shapes = {k: np.clip(np.median(v, axis=0), 0, 1).astype(np.float32) for k, v in seen.items()}
    for name, shape in shapes.items():
        if name.startswith("c"):                      # nothing of the digits beside it
            shape[shape < 0.08] = 0
            shape[:, :2] = shape[:, 16:] = 0
    comma = shapes["c44"]
    comma[:17] = comma[:, :5] = comma[:, 13:] = 0
    np.savez_compressed(OUT, **shapes)
    print({k: len(v) for k, v in sorted(seen.items())})


if __name__ == "__main__":
    main()
