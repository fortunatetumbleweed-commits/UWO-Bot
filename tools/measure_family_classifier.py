#!/usr/bin/env python
"""How often the family classifier is wrong, on the runs nobody trains on.

    nice python -m tools.measure_family_classifier look      # the model's verdict on every held-back frame
    python -m tools.measure_family_classifier report         # the table
    python -m tools.measure_family_classifier mistakes       # every mistake, with its path

`look` runs on the CPU with two threads, so it can go beside a bot run, and picks up where it stopped.
A model's file name after any of these measures that one instead of the model in use:
`look family_classifier.new.pt`. Each model has its own verdicts; delete them if the file is replaced.

What a frame really shows never comes from the classifier. It is read from `family_truth.jsonl`, where
a person or Claude looked at the picture, and otherwise from the words OmniParser saved beside it.
A frame neither can settle is counted as unknown, not guessed.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterator, Optional

from tools.frame_index import HERE, rows

MODEL = Path("data/models") / (sys.argv[2] if len(sys.argv) > 2 and __name__ == "__main__"
                               else "family_classifier.pt")
VERDICTS = Path("data/models") / MODEL.name.replace("classifier", "verdicts").replace(".pt", ".jsonl")   # gitignored
TRUTH = HERE / "data/reference/family_truth.jsonl"
SET = Path("data/models/family_classifier_set.npz")
FLOORS = (0.7, 0.8)      # brain.perceive: _FAMILY_TRUST_FLOOR and _FAMILY_TRUSTED_MIN

BUILDINGS = {"Harbor", "Market", "Shipyard", "Bank", "Inn", "Union", "Bureau", "Cathedral", "Item Shop",
             "Tavern", "Immigration Office", "Item", "Mosque"}
VILLAGE = {"Barter", "Gifting", "Loot"}
HARBOUR = {"Supply", "Repair", "Departure"}
OFFICE = {"Invest", "Industry Investment", "Investments", "Manage Mark"}
MARKET = {"Purchase", "Purchasc", "Sell", "Trade Info", "Trade Points"}
MENU = VILLAGE | HARBOUR | OFFICE | MARKET | {"Recruit Crew", "Base"}
ANSWERS = {"ok", "cancel", "confirm", "close", "yes", "no", "receive", "claim"}
CARDS = {"result", "notice", "attempt negotiation", "negotiation success rate", "use 1 chance",
         "use all remaining chances", "enter number", "insufficient empty space", "total amount",
         "trade event schedule", "location info"}


# ── What the frame really shows ────────────────────────────────────────────

def screen_from_words(elements: list[dict]) -> Optional[tuple[str, str]]:
    """(family, screen) by the words on a 2400x1080 frame, or None when they do not settle it."""
    words = [(e["label"].strip(), (e["x1"] + e["x2"]) / 2, (e["y1"] + e["y2"]) / 2)
             for e in elements if e["label"] != "icon"]
    if any((w.lower() in ANSWERS and 700 < x < 1750 and 350 < y < 1000)
           or (w.lower() in CARDS and 500 < x < 1800) for w, x, y in words):
        return "transient", "dialog or notice"
    tabs = {w for w, x, y in words if y < 110 and x > 700 and w in ("Port", "Explore", "Route", "Trade", "Village")}
    title = {w for w, x, y in words if y < 130 and x < 700 and w in ("World", "Map", "World Map")}
    if len(tabs) >= 3 or title >= {"World", "Map"} or "World Map" in title:
        return "world_map", "world map"
    if len({w for w, x, y in words if x > 1750 and w in BUILDINGS}) >= 3:
        return "port_overworld", "port"
    if any("Waters" in w and x < 900 and y < 200 for w, x, y in words):
        return "sea", "sea"
    menu = {w for w, x, y in words if x < 420 and 90 < y < 960 and w in MENU}
    if len(menu) >= 2:
        for names, screen in ((VILLAGE, "village"), (HARBOUR, "harbour"), (MARKET, "market")):
            if menu & names:
                return "chromed", screen
        return "chromed", "other building"
    return None


def seen_by_eye() -> dict[str, tuple[Optional[str], str]]:
    """Frame -> (family, screen). The family is None where no answer would be wrong."""
    return {f"data/sessions/{t['run']}/{name}": (t["family"], t["screen"])
            for t in map(json.loads, TRUTH.open()) for name in t["frames"]}


def judged() -> Iterator[dict]:
    """Every held-back frame that has a verdict, in order, with what it really shows."""
    verdicts = {v["frame"]: v for v in map(json.loads, VERDICTS.open())}
    eye = seen_by_eye()
    visit, last = 0, None
    for row, path in rows():
        verdict = verdicts.get(row["frame"])
        if not row["held_back"] or verdict is None:
            continue
        how, truth = "eye", eye.get(row["frame"])
        if truth is None and row["elements"]:
            how = "words"
            truth = screen_from_words(json.loads(path.with_suffix(".json").read_text()).get("omni") or [])
        family, screen = truth or (None, "unknown")
        visit += (row["run"], screen) != last
        last = (row["run"], screen)
        yield {"run": row["run"], "visit": visit, "frame": row["frame"], "how": how, "truth": family, "screen": screen,
               "said": verdict["family"], "confidence": verdict["confidence"]}


# ── Counting ───────────────────────────────────────────────────────────────

def wrong(j: dict) -> bool:
    """A lock screen has no class of its own; `transient` is where this model was taught to put it."""
    truth = "transient" if j["truth"] == "lock" else j["truth"]
    return truth is not None and truth != j["said"]


def _count(judgements: list[dict]) -> str:
    """Frames, visits and runs. A visit is one stay on one screen: twenty still frames of the same
    mistake are one mistake."""
    return f"{len(judgements)}/{len({j['visit'] for j in judgements})}/{len({j['run'] for j in judgements})}"


def table(judgements: list[dict]) -> str:
    by = defaultdict(list)
    for j in judgements:
        by[j["screen"]].append(j)
    lines = ["| Screen | Should be | Seen | Wrong | Wrong, sure 0.7+ | Wrong, sure 0.8+ | Called |",
             "|---|---|---|---|---|---|---|"]
    for screen, group in sorted(by.items(), key=lambda kv: (str(kv[1][0]["truth"]), -len(kv[1]))):
        bad = [j for j in group if wrong(j)]
        said = Counter(j["said"] for j in (bad if group[0]["truth"] else group))
        lines.append(f"| {screen} | {group[0]['truth'] or 'not judged'} | {_count(group)} | {_count(bad)} | "
                     + " | ".join(_count([j for j in bad if j["confidence"] >= f]) for f in FLOORS)
                     + f" | {', '.join(f'{k} {n}' for k, n in said.most_common())} |")
    known = [j for j in judgements if j["truth"]]
    bad = [j for j in known if wrong(j)]
    lines.append(f"| **all judged** | | {_count(known)} | {_count(bad)} | "
                 + " | ".join(_count([j for j in bad if j["confidence"] >= f]) for f in FLOORS) + " | |")
    return "\n".join(lines)


def report() -> None:
    import numpy as np
    everything = list(judged())
    used = {str(r) for r in np.load(SET)["runs"]}
    print("Each count is frames/visits/runs.")
    for name, part in (("Runs with no picture in the training set", [j for j in everything if j["run"] not in used]),
                       ("Runs with some pictures in it", [j for j in everything if j["run"] in used])):
        print(f"\n## {name}: {len(part)} frames, {len({j['run'] for j in part})} runs, truth by "
              + ", ".join(f"{how} {n}" for how, n in Counter(j["how"] for j in part).items())
              + f"\n\n{table(part)}")


def mistakes() -> None:
    for j in judged():
        if wrong(j):
            print(f"{j['visit']:5} {j['screen']:26} called {j['said']:15} {j['confidence']:.2f}  {j['frame']}")


# ── The model's verdicts ───────────────────────────────────────────────────

def look() -> None:
    from concurrent.futures import ThreadPoolExecutor

    import torch
    from PIL import Image
    from vision import family_classifier as fc

    fc._MODEL_PATH = MODEL
    torch.set_num_threads(1)                       # one for each of the two workers below
    if not fc._ensure_loaded():
        raise SystemExit("no model in data/models")
    fc._model.to("cpu")
    fc._device = "cpu"
    done = {json.loads(line)["frame"] for line in VERDICTS.open()} if VERDICTS.exists() else set()
    todo = [(r["frame"], path) for r, path in rows() if r["held_back"] and r["frame"] not in done]

    def verdict(item) -> Optional[dict]:
        frame, path = item
        try:
            v = fc._run_inference(Image.open(path))
        except OSError as exc:                     # a frame cut off when its run was stopped
            print(f"unreadable: {frame} ({exc})")
            return None
        return {"frame": frame, "family": v.family, "confidence": round(v.confidence, 4)}

    with VERDICTS.open("a") as out, ThreadPoolExecutor(2) as pool:
        for found in pool.map(verdict, todo):
            if found:
                out.write(json.dumps(found) + "\n")
                out.flush()


if __name__ == "__main__":
    {"look": look, "report": report, "mistakes": mistakes}[sys.argv[1]]()
