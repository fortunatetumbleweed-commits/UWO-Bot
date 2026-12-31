"""How the bot's own readers do on the numbers of the check sets, each kind read by the function it is read by.

    python -m tools.number_today            # both sets; the readings go to data/reports/number_check/
    python -m tools.number_today --live     # parse every frame again, as today's bot does (25 min)

On the CPU, two threads. A number the bot has no reader for is "no reader", which is not a mistake.
"""
from __future__ import annotations

import json
import os
import sys

for _library in ("OMP", "OPENBLAS", "VECLIB_MAXIMUM", "MKL"):    # read when the library is loaded, so before it
    os.environ[f"{_library}_THREADS" if "MAXIMUM" in _library else f"{_library}_NUM_THREADS"] = "2"

from collections import Counter
from types import SimpleNamespace
from typing import Optional

from PIL import Image

from tools.number_check_set import PAGE, SPOON, frame_path, numbers, truth, verdict

OUT = PAGE.with_name("today.jsonl")
NO_READER = "no reader"


def on_the_cpu() -> None:
    import torch
    import cv2
    torch.set_num_threads(2)
    cv2.setNumThreads(2)
    torch.backends.mps.is_available = lambda: False
    from vision import omniparser
    if not omniparser._DETECT_WEIGHTS.exists():                # a worktree has no models of its own
        omniparser._DETECT_WEIGHTS = frame_path(str(omniparser._DETECT_WEIGHTS))


def _says(e, *words: str) -> bool:
    return any(w in (e.label or "").lower() for w in words)


def _center(box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _text(value) -> str:
    return "" if value is None else str(value)


def _pair(pair) -> str:
    return f"{pair[0]}/{pair[1]}" if pair and None not in pair else ""


class Screen:
    """One frame, with what the readers share: its parse, and each page read once."""

    def __init__(self, frame: str, live: bool = False):
        from vision import omniparser
        path = frame_path(frame)
        self.image = Image.open(path).convert("RGB")
        self.image.load()
        saved = path.with_suffix(".json")
        if live or not saved.exists():
            self.elements = omniparser.parse_fast_cached(self.image)
        else:
            self.elements = [omniparser.DetectedElement(**{k: e[k] for k in (
                "label", "element_type", "x1", "y1", "x2", "y2", "confidence")})
                for e in json.loads(saved.read_text())["omni"]]
            omniparser._FRAME_CACHE[id(self.image)] = (self.image, self.elements)
        self._read: dict = {}

    def once(self, name: str, read):
        if name not in self._read:
            self._read[name] = read()
        return self._read[name]

    def has(self, *words: str) -> bool:
        return any(_says(e, *words) for e in self.elements)

    def goods(self) -> tuple[str, list]:
        from actions.buy_materials import _on_sell_tab
        from vision.market_reader import read_market_page_omni

        def read():
            tab = "sell" if _on_sell_tab(self.image) else "purchase"
            return tab, read_market_page_omni(self.image, tab=tab, elements=self.elements, claude_fallback=False)
        return self.once("goods", read)


def _market_tile(screen: Screen, row: dict) -> tuple[str, str]:
    """The number of the good whose tile the box is on. A tile is 431x234, the amount at its lower left."""
    tab, goods = screen.goods()
    x, y = _center(row["box"])
    left = {"stock": 160, "percent": 180, "price": 0}[row["kind"]]
    near = [g for g in goods if g.tap_x and abs(g.tap_x - x - left) < 200 and abs(g.tap_y - y) < 120]
    good = min(near, key=lambda g: abs(g.tap_x - x - left) + abs(g.tap_y - y), default=None)
    name = "vision/market_reader.py read_market_page_omni"
    if good is None:
        return "", name
    if row["kind"] == "percent":
        return _text(good.index_pct), name
    if row["kind"] == "price":
        return _text(good.buy_price if tab == "purchase" else good.sell_price), name
    amount = good.available_qty if tab == "purchase" else good.owned_qty
    if amount is None and tab == "purchase" and good.sold_out:
        return "0", name + " (sold out, by the grey picture)"
    return _text(amount), f"{name} ({tab})"


def _at(row: dict, tiles) -> str:
    """The amount of the tile, given as (element, amount), that the box is on."""
    x, y = _center(row["box"])
    return next((str(n) for e, n in tiles if e.x1 - 5 <= x <= e.x2 + 5 and e.y1 - 5 <= y <= e.y2 + 5), "")


def _cargo(screen: Screen, row: dict) -> tuple[str, str]:
    from actions import buy_materials, overflow_dialog
    if overflow_dialog.is_discard_dialog(screen.elements):
        state = overflow_dialog.read_discard(screen.elements)
        return _text(state and state.held), "actions/overflow_dialog.py read_discard"
    if overflow_dialog.is_overflow_dialog(screen.elements):
        name, state = "actions/overflow_dialog.py read_overflow", overflow_dialog.read_overflow(screen.elements)
        header = overflow_dialog._header(screen.elements, "cargo")
        if header is not None and row["box"][3] < header.y1:
            return _text(state.pending), name + " (waiting)"
        return _at(row, [(t.element, t.qty) for t in state.tiles]), name
    x, y = _center(row["box"])
    tiles = screen.once("cargo", lambda: buy_materials._cargo_tiles(screen.image, screen.elements))
    read = next((str(n) for (cx, cy), n in tiles if abs(cx - x) < 60 and abs(cy - y) < 90), "")
    if not read and any(e.x1 <= x <= e.x2 and e.y1 <= y <= e.y2 and e.element_type == "button"
                        and buy_materials._tile_in_cart(screen.image, e) for e in screen.elements):
        return NO_READER, "actions/buy_materials.py _cargo_tiles (left out on purpose: in the cart)"
    return read, "actions/buy_materials.py _cargo_tiles (nothing calls it any more)"


def _trade_list(screen: Screen, row: dict) -> tuple[str, str]:
    from actions import village_check
    rows = screen.once("list", lambda: village_check.parse_trade_rows(village_check.trade_list_elements(screen.image)))
    bottom = row["box"][3]
    above = [r for r in rows if r.name and bottom - 150 <= r.y <= bottom]
    return _text(max(above, key=lambda r: r.y).qty if above else None), "actions/village_check.py trade_list_elements"


def _barter(screen: Screen, row: dict) -> tuple[str, str]:
    from actions import barter_reader
    from actions.sail_actions import _ocr_frame
    name, tokens = "actions/barter_reader.py read_barter_panel", _ocr_frame(screen.image, min_conf=0.3)
    if row["kind"] == "have/need":                      # the reading keeps no place: leave the other tiles out
        x1, _y1, x2, _y2 = row["box"]
        tokens = [t for t in tokens if not 780 <= t[3] <= 835 or x1 - 10 <= t[2] <= x2 + 10]
    panel = barter_reader._parse_barter_panel(tokens)
    if panel is None:
        return "", name
    if row["kind"] == "have/need":
        return _pair((panel.materials[0].have, panel.materials[0].need) if panel.materials else None), name
    return _text(panel.output_quantity), name + " (from the Trade Quantity line)"


def _hold(screen: Screen, row: dict) -> tuple[str, str]:
    from actions import buy_materials, overflow_dialog
    from vision.hud_readers import read_cargo
    if overflow_dialog.is_discard_dialog(screen.elements):
        state = overflow_dialog.read_discard(screen.elements)
        return _pair(state and (state.selected, state.held)), "actions/overflow_dialog.py read_discard"
    if overflow_dialog.is_overflow_dialog(screen.elements):
        state = overflow_dialog.read_overflow(screen.elements)
        return _pair((state.cargo_used, state.cargo_capacity)), "actions/overflow_dialog.py read_overflow"
    if screen.has("total load capacity"):
        return _pair(read_cargo(screen.elements)), "vision/hud_readers.py read_cargo"
    return _pair(buy_materials._read_cargo_used_cap(screen.image)), "actions/buy_materials.py _read_cargo_used_cap"


def _supply(screen: Screen, row: dict) -> tuple[str, str]:
    from vision.hud_readers import read_supply, read_supply_rows
    if not screen.has("total load capacity") or screen.has("harbor"):
        return NO_READER, NO_READER
    both = screen.once("supply", lambda: read_supply_rows(screen.image, screen.elements) or read_supply(screen.elements))
    return _text(both and both[0 if row["box"][0] < 400 else 1]), "vision/hud_readers.py read_supply_rows"


def _days_left(screen: Screen, row: dict) -> tuple[str, str]:
    from actions.sail_actions import read_sea_hud
    if row["box"][0] > 1200:                            # the harbour's "12 d, Ready to sail"
        return NO_READER, NO_READER
    hud = read_sea_hud(screen.image, elements=screen.elements)
    return _text(hud["supply_days"]), "actions/sail_actions.py read_sea_hud"


def _disc_beside(image: Image.Image, box) -> tuple[int, int]:
    """The centre of the stop's disc, just left of its days: gold for the last stop, white for one before
    it. It is the round spot, 32 px across, that is light inside and dark round it."""
    import numpy as np
    x1, y1, _x2, y2 = box
    a = np.asarray(image).astype(int)
    light = a[..., 0] > 180
    yy, xx = np.mgrid[-24:25, -24:25]
    far = np.hypot(xx, yy)
    inside, ring = far < 15, (far > 18) & (far < 23)

    def fit(x: int, y: int) -> float:
        spot = light[y - 24:y + 25, x - 24:x + 25]
        return spot[inside].mean() - spot[ring].mean()
    return max(((x, y) for x in range(x1 - 20, x1 + 13) for y in range((y1 + y2) // 2 - 8, (y1 + y2) // 2 + 9)),
               key=lambda at: fit(*at))


def _route_days(screen: Screen, row: dict) -> tuple[str, str]:
    """The bot reads a stop when it is the last one added, so its disc is where `last_disc` finds it."""
    from vision.region_detectors import route_planner
    at = _disc_beside(screen.image, row["box"])
    for find in (route_planner.last_disc, route_planner.disc_from_its_edge):
        last = find(screen.image)
        if last and abs(last[0] - at[0]) < 28 and abs(last[1] - at[1]) < 12:
            at = last
            break
    return _text(route_planner.leg_days(screen.image, at)), "vision/region_detectors/route_planner.py leg_days"


def _supply_count(screen: Screen, row: dict) -> tuple[str, str]:
    from vision.region_detectors import route_planner
    return _text(route_planner.resupplies(screen.elements)), "vision/region_detectors/route_planner.py resupplies"


def _total(screen: Screen, row: dict) -> tuple[str, str]:
    from actions import market_actions as market
    if screen.has("purchase cost"):
        result = market._parse_buy_result(screen.image, SimpleNamespace())
        return _text(result.total_amount or None), "actions/market_actions.py _parse_buy_result"
    result = market._parse_sell_result(screen.image, "", SimpleNamespace())
    return _text(result.total_amount or None), "actions/market_actions.py _parse_sell_result"


def _typed(screen: Screen, row: dict) -> tuple[str, str]:
    from actions import market_actions as market
    grid = market.detect_keypad_grid(screen.image, screen.elements)
    return _text(market.keypad_display_value(screen.image, grid) if grid else None), \
        "actions/market_actions.py keypad_display_value"


_READERS = {"stock": _market_tile, "price": _market_tile, "percent": _market_tile, "cargo": _cargo,
            "used/capacity": _hold, "water/food": _supply, "have/need": _barter, "trade quantity": _barter,
            "typed amount": _typed, "days left": _days_left, "route days": _route_days,
            "supply count": _supply_count, "total": _total}


def read(screen: Screen, row: dict) -> tuple[str, str]:
    """What the bot reads for this number, and which function does it."""
    if row["kind"] in ("good", "material"):
        return (_barter if screen.has("trade quantity") else _trade_list)(screen, row)
    return _READERS.get(row["kind"], lambda *_: (NO_READER, NO_READER))(screen, row)


def wanted(row: dict) -> str:
    """The part of the printed value that the reader gives back."""
    if row["kind"] == "supply count":                    # "20(-3)/20": how many resupplies the route makes
        inside = numbers(row["value"].partition("(")[2].partition(")")[0])
        return str(inside[0]) if inside else "0"
    return row["value"].partition("(")[0] + ("/" + row["value"].rpartition("/")[2] if "(+" in row["value"]
                                             and "/" in row["value"] else "")


def judge(row: dict, reading: str) -> str:
    return NO_READER if reading == NO_READER else verdict(wanted(row), reading)


def readings(rows: list[dict], live: bool = False) -> list[dict]:
    by_frame: dict[str, list[dict]] = {}
    for row in rows:
        by_frame.setdefault(row["frame"], []).append(row)
    out = []
    for frame, its in by_frame.items():
        screen = Screen(frame, live)
        for row in its:
            got, reader = read(screen, row)
            out.append({**row, "read": got, "reader": reader, "verdict": judge(row, got)})
        print(f"{len(out)}/{len(rows)}", end="\r", file=sys.stderr, flush=True)
    return sorted(out, key=lambda r: r["n"])


def report(found: list[dict]) -> str:
    """Right, nothing and wrong for every kind and reader, and then each one that is not right."""
    table: dict[tuple, Counter] = {}
    for r in found:
        what = r["verdict"] if r["verdict"] in ("right", "missing", NO_READER) else "wrong"
        table.setdefault((r["kind"], r["reader"]), Counter())[what] += 1
    lines = [f"{kind:14} right {c['right']:3}  nothing {c['missing']:3}  wrong {c['wrong']:3}  "
             f"no reader {c[NO_READER]:3}  {reader}" for (kind, reader), c in table.items()]
    lines += [f"{r['n']:4} {r['kind']:14} {r['colour']:16} {r['value']!r:>18} read {r['read']!r}: {r['verdict']}"
              for r in found if r["verdict"] not in ("right", NO_READER)]
    return "\n".join(lines)


def main() -> None:
    from loguru import logger
    logger.remove()
    os.nice(19)
    on_the_cpu()
    live = "--live" in sys.argv[1:]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w") as f:
        for name, rows in (("the 293", truth()), ("spoon", truth(SPOON))):
            found = readings(rows, live)
            f.writelines(json.dumps({"set": name, **r}) + "\n" for r in found)
            f.flush()
            print(f"\n== {name}\n{report(found)}")


if __name__ == "__main__":
    main()
