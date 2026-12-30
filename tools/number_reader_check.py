"""How `vision/number_reader.py` does, beside the bot's own readers.

    python -m tools.number_reader_check          # on the two check sets
    python -m tools.number_reader_check all      # every thumbnail of the held-back runs; those where it is sure
                                                 # and the saved text says otherwise go on a page to look at

    python -m tools.number_reader_check lines    # the days left at sea and the menu's water and food, both of these
    python -m tools.number_reader_check materials    # the 91 px tiles of the Trade List, both of these

The tile a number stands on is found on the frame: a goods card by `detect_goods_tiles`, any other tile by the
box saved from the parse, or on the discard card and the barter panel by `thumbnails`. `python -m tools.number_today` must have run first; its readings are the other column.
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Optional

for _library in ("OMP_NUM", "OPENBLAS_NUM", "VECLIB_MAXIMUM"):    # read when the library is loaded, so before it
    os.environ[f"{_library}_THREADS"] = "2"

import numpy as np
from PIL import Image, ImageDraw

from tools.frame_index import rows
from tools.number_check_set import PAGE, SPOON, frame_path, truth
from tools.number_today import OUT as TODAY, wanted
from vision.line_number_reader import read_days, read_supply
from vision.number_reader import Reading, picture_of_card, picture_of_tile, read_number, thumbnails
from vision.region_detectors.goods_tiles import detect_goods_tiles

KINDS = ("stock", "cargo", "good")                    # what stands on a 121 px thumbnail
SIDE = (95, 160)                                      # a tile's box from the parse: 131x127, or cut short
SHOWN = 150


def tiles(image: Image.Image, elements: list[dict]) -> list[tuple[str, tuple]]:
    """Every thumbnail on the frame: what kind of tile it is on, and the picture's box."""
    cards = [("card", picture_of_card(c)) for c in detect_goods_tiles(image) if c.w < 600]
    boxes = [(e["x1"], e["y1"], e["x2"], e["y2"]) for e in elements
             if SIDE[0] < e["x2"] - e["x1"] < SIDE[1] and SIDE[0] < e["y2"] - e["y1"] < SIDE[1]]
    return cards + [("tile", picture_of_tile(b)) for b in boxes
                    if not any(abs(b[0] - c[0]) < 40 and abs(b[1] - c[1]) < 40 for _k, c in cards)]


def tile_of(row: dict, found: list[tuple[str, tuple]]) -> Optional[tuple]:
    """The picture whose lower right corner holds the number."""
    x, y = (row["box"][0] + row["box"][2]) / 2, (row["box"][1] + row["box"][3]) / 2
    return next((b for _k, b in found if b[0] - 5 <= x <= b[2] + 5 and b[1] + 70 <= y <= b[3] + 8), None)


def check(name: str, those: list[dict], took: list[float]) -> list[dict]:
    """The reader on the numbers of one set that stand on a 121 px thumbnail."""
    today = {r["n"]: r["verdict"] for r in map(json.loads, TODAY.read_text().splitlines()) if r["set"] == name}
    out, seen = [], {}
    for row in those:
        if row["kind"] not in KINDS:
            continue
        if row["frame"] not in seen:
            path = frame_path(row["frame"])
            image = Image.open(path).convert("RGB")
            saved = path.with_suffix(".json")
            elements = json.loads(saved.read_text())["omni"] if saved.exists() else []
            seen[row["frame"]] = np.asarray(image), tiles(image, elements)
        frame, found = seen[row["frame"]]
        box = tile_of(row, found) or tile_of(row, [("light card", b) for b in thumbnails(frame)])
        start = time.perf_counter()
        read = read_number(frame, box) if box else Reading(None, "no tile was found here")
        took.append(time.perf_counter() - start)
        want = wanted(row).replace(",", "")
        verdict = "unsure" if read.value is None else "right" if str(read.value) == want else "wrong"
        out.append({**row, "set": name, "verdict": verdict, "read": read.value, "why": read.why,
                    "today": today[row["n"]]})
    return out


def report(name: str, found: list[dict]) -> str:
    lines = [f"\n== {name}: today's reader, then the matcher"]
    for kind in dict.fromkeys(r["kind"] for r in found):
        its = [r for r in found if r["kind"] == kind]
        old = Counter({"right": "right", "missing": "nothing", "no reader": "no reader"}.get(r["today"], "wrong")
                      for r in its)
        new = Counter(r["verdict"] for r in its)
        lines.append(f"{kind:8} {len(its):3}   right {old['right']:3} nothing {old['nothing']:2} wrong {old['wrong']:2}"
                     f" no reader {old['no reader']:2}   |   right {new['right']:3} unsure {new['unsure']:2}"
                     f" wrong {new['wrong']:2}")
    lines += [f"{r['n']:4} {r['kind']:6} {r['colour']:14} {r['value']!r} {r['verdict']} {r['read']} {r['why']}"
              for r in found if r["verdict"] != "right"]
    return "\n".join(lines)


def said_at(box: tuple, elements: list[dict]) -> set[str]:
    """The numbers the saved parse has in the picture's lower right: a text there, or the tile's own label."""
    out = set()
    for e in elements:
        x, y = (e["x1"] + e["x2"]) / 2, (e["y1"] + e["y2"]) / 2
        text = re.fullmatch(r"[\d,.]+", e["label"].strip())
        there = box[0] - 5 < x < box[2] + 14 and box[1] + 75 < y < box[1] + 128
        own = picture_of_tile((e["x1"], e["y1"], e["x2"], e["y2"])) == box
        if text and (own or there and e["element_type"] == "text"):
            out.add(re.sub(r"\D", "", e["label"]))
    return out


def sweep() -> None:
    """Every thumbnail of the held-back runs, those where the reader is sure and the saved text differs shown."""
    paths = [p for row, p in rows() if row["held_back"] and row["elements"]]
    count, why, differ, silent = Counter(), Counter(), [], []
    for i, path in enumerate(paths):
        elements = json.loads(path.with_suffix(".json").read_text())["omni"]
        words = " ".join(e["label"].lower() for e in elements)
        if not ("purchase" in words and "sell" in words or "cargo" in words or "received trade goods" in words):
            continue
        image = Image.open(path).convert("RGB")
        frame = np.asarray(image)
        count["frames"] += 1
        for kind, box in tiles(image, elements):
            read, said = read_number(frame, box), said_at(box, elements)
            if read.value is None:
                count[f"{kind} unsure" if said else f"{kind} unsure, no number saved either"] += 1
                why[re.sub(r"\d+", "#", read.why) + (" (a number was saved)" if said else "")] += 1
                continue
            same = str(read.value) in {str(int(s)) for s in said if s}
            count[f"{kind} sure, " + ("as saved" if same else "saved differs" if said else "none saved")] += 1
            if not same:
                (differ if said else silent).append((str(path), box, read.value, sorted(said)))
        if i % 50 == 0:
            print(f"{i}/{len(paths)}", end="\r", file=sys.stderr, flush=True)
    print(dict(count), dict(why), sep="\n")
    for name, them in (("differs", differ), ("none_saved", silent)):
        some = random.Random(0).sample(them, min(SHOWN, len(them)))
        PAGE.with_name(f"{name}.json").write_text(json.dumps(them))
        _page(some).save(PAGE.with_name(f"{name}.png"))
        print(f"{name}: {len(them)}, {len(some)} of them on {name}.png")


def lines(elements: list[dict]) -> list[tuple[str, dict]]:
    """The lines of the frame that `line_number_reader` reads: what kind, and the element to start from."""
    menu = any("total load capacity" in e["label"].lower() for e in elements)
    out = []
    for e in elements:
        word = e["label"].strip().lower()
        if re.search(r"days of sailing", word):
            out.append(("days left", e))
        elif menu and word in ("water", "food") and e["x1"] < 650:
            out.append(("water/food", e))
    return out


def read_line(frame: np.ndarray, kind: str, e: dict) -> Reading:
    return (read_days if kind == "days left" else read_supply)(frame, (e["x1"], e["y1"], e["x2"], e["y2"]))


def saved_on(kind: str, e: dict, elements: list[dict]) -> Optional[str]:
    if kind == "days left":
        found = re.search(r"(\d+)\s*days of", e["label"], re.I)
        return found and found[1]
    y = (e["y1"] + e["y2"]) / 2
    beside = [z["label"] for z in elements if re.fullmatch(r"[\d,.]+", z["label"])
              and abs((z["y1"] + z["y2"]) / 2 - y) < 14 and 0 < z["x1"] - e["x1"] < 290]
    return re.sub(r"\D", "", beside[0]) if beside else None


def check_lines() -> None:
    """On the check set, only the numbers today's bot has a reader for; then on every held-back frame."""
    today = {r["n"]: r["verdict"] for r in map(json.loads, TODAY.read_text().splitlines()) if r["set"] == "the 293"}
    old, new, took = {}, {}, []
    for row in truth():
        kind = row["kind"]
        if kind not in ("days left", "water/food") or today[row["n"]] == "no reader":
            continue
        path = frame_path(row["frame"])
        frame, elements = np.asarray(Image.open(path).convert("RGB")), json.loads(path.with_suffix(".json").read_text())["omni"]
        y = (row["box"][1] + row["box"][3]) / 2
        e = next((e for k, e in lines(elements) if k == kind and e["y1"] - 5 < y < e["y2"] + 5
                  and -60 < row["box"][0] - e["x1"] < 320), None)
        start = time.perf_counter()
        read = read_line(frame, kind, e) if e else Reading(None, "the line was not found")
        took.append(time.perf_counter() - start)
        verdict = "unsure" if read.value is None else "right" if str(read.value) == wanted(row).replace(",", "") else "wrong"
        old.setdefault(kind, Counter())[today[row["n"]]] += 1
        new.setdefault(kind, Counter())[verdict] += 1
        if verdict != "right" or today[row["n"]] != "right":
            print(row["n"], kind, row["value"], "| today", today[row["n"]], "| new", read.value, verdict, read.why)
    for kind in old:
        print(kind, "| today", dict(old[kind]), "| new", dict(new[kind]))
    print(f"{1000 * np.median(took):.1f} ms, the slowest {1000 * max(took):.0f}")

    count, why, differ = Counter(), Counter(), []
    for row, path in rows():
        if not (row["held_back"] and row["elements"]):
            continue
        elements = json.loads(path.with_suffix(".json").read_text())["omni"]
        found = lines(elements)
        frame = np.asarray(Image.open(path).convert("RGB")) if found else None
        for kind, e in found:
            read, said = read_line(frame, kind, e), saved_on(kind, e, elements)
            what = ("unsure" if read.value is None else "none saved" if said is None
                    else "as saved" if str(read.value) == said else "saved differs")
            count[kind, what] += 1
            if read.value is None:
                why[kind, re.sub(r"\d+", "#", read.why)] += 1
            if what != "as saved":
                x = e["x1"] if kind == "water/food" else max(e["x2"] - 335, 0)
                differ.append((str(path), (x, e["y1"] - 5, x + 325, e["y2"] + 5), read.value, said))
    print(*count.items(), *why.items(), sep="\n")
    kinds = list({(Path(d[0]).parent.name, d[2], d[3]): d for d in differ}.values())
    some = random.Random(0).sample(kinds, min(SHOWN, len(kinds)))
    page = Image.new("RGB", (4 * 400, max(1, -(-len(some) // 4)) * 64), "white")
    draw = ImageDraw.Draw(page)
    for i, (path, box, value, said) in enumerate(some):
        x, y = i % 4 * 400, i // 4 * 64
        page.paste(Image.open(path).convert("RGB").crop(box), (x, y))
        draw.text((x + 328, y + 4), str(value), fill="black", font_size=22)
        draw.text((x + 328, y + 34), str(said), fill="red", font_size=14)
    page.save(PAGE.with_name("lines.png"))
    print(f"not as saved: {len(differ)}, {len(kinds)} different, {len(some)} of them on lines.png")


def check_materials() -> None:
    """On both check sets, then every 91 px tile of the held-back Trade Lists."""
    today = {(r["set"], r["n"]): r["verdict"] for r in map(json.loads, TODAY.read_text().splitlines())}
    took = []
    for name, those in (("the 293", truth()), ("spoon", truth(SPOON))):
        old, new = Counter(), Counter()
        for row in (r for r in those if r["kind"] == "material"):
            frame = np.asarray(Image.open(frame_path(row["frame"])).convert("RGB"))
            x, y = (row["box"][0] + row["box"][2]) / 2, (row["box"][1] + row["box"][3]) / 2
            box = next((b for b in thumbnails(frame, side=91) if b[0] - 5 < x < b[2] + 5 and b[1] < y < b[3] + 5), None)
            start = time.perf_counter()
            read = read_number(frame, box) if box else Reading(None, "no tile was found here")
            took.append(time.perf_counter() - start)
            verdict = "unsure" if read.value is None else "right" if str(read.value) == row["value"].replace(",", "") else "wrong"
            old[today[name, row["n"]]] += 1
            new[verdict] += 1
            if verdict != "right":
                print(name, row["n"], row["value"], verdict, read.value, read.why)
        print(f"{name}: today {dict(old)}, matcher {dict(new)}")
    print(f"{1000 * np.median(took):.1f} ms, the slowest {1000 * max(took):.0f}")

    count, other = Counter(), {}
    for row, path in rows():
        if not (row["held_back"] and row["elements"]):
            continue
        elements = json.loads(path.with_suffix(".json").read_text())["omni"]
        if not any("trade list" in e["label"].lower() for e in elements):
            continue
        frame = np.asarray(Image.open(path).convert("RGB"))
        for box in thumbnails(frame, side=91):
            read = read_number(frame, box)
            said = {re.sub(r"\D", "", e["label"]) for e in elements if re.fullmatch(r"[\d,.]+", e["label"])
                    and box[0] - 3 < (e["x1"] + e["x2"]) / 2 < box[2] + 3 and box[1] + 55 < (e["y1"] + e["y2"]) / 2 < box[3] + 3}
            what = ("unsure" if read.value is None else "none saved" if not said
                    else "as saved" if str(read.value) in said else "saved differs")
            count[what] += 1
            if what != "as saved":
                other.setdefault((path.parent.name, read.value, box[1] // 60), (str(path), box, read.value, sorted(said)))
    some = random.Random(0).sample(list(other.values()), min(SHOWN, len(other)))
    page = Image.new("RGB", (12 * 130, max(1, -(-len(some) // 12)) * 120), "white")
    draw = ImageDraw.Draw(page)
    for i, (path, box, value, said) in enumerate(some):
        x, y = i % 12 * 130, i // 12 * 120
        page.paste(Image.open(path).convert("RGB").crop((box[0], box[1] + 40, box[2] + 2, box[3] + 2)).resize((126, 72)), (x, y))
        draw.text((x + 2, y + 74), str(value), fill="black", font_size=22)
        draw.text((x + 68, y + 80), "/".join(said)[:9], fill="red", font_size=13)
    page.save(PAGE.with_name("materials.png"))
    print(dict(count), f"{len(other)} different ones not as saved, {len(some)} of them on materials.png")


def _page(them: list[tuple]) -> Image.Image:
    page = Image.new("RGB", (12 * 130, max(1, -(-len(them) // 12)) * 100), "white")
    draw = ImageDraw.Draw(page)
    for i, (path, box, value, said) in enumerate(them):
        x, y = i % 12 * 130, i // 12 * 100
        page.paste(Image.open(path).convert("RGB").crop((box[0], box[1] + 72, box[2] + 5, box[1] + 127)), (x, y))
        draw.text((x + 2, y + 57), str(value), fill="black", font_size=22)
        draw.text((x + 68, y + 62), "/".join(said)[:9], fill="red", font_size=13)
    return page


def main() -> None:
    os.nice(19)
    from loguru import logger
    logger.remove()
    if "all" in sys.argv[1:]:
        return sweep()
    if "lines" in sys.argv[1:]:
        return check_lines()
    if "materials" in sys.argv[1:]:
        return check_materials()
    took: list[float] = []
    found = []
    for name, those in (("the 293", truth()), ("spoon", truth(SPOON))):
        its = check(name, those, took)
        print(report(name, its))
        found += its
    print(f"\n{1000 * np.median(took):.1f} ms a tile, the slowest {1000 * max(took):.0f}")
    PAGE.with_name("matcher.jsonl").write_text("".join(json.dumps(r) + "\n" for r in found))


if __name__ == "__main__":
    main()
