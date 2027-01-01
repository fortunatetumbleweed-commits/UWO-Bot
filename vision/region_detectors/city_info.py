"""City Info's `Invest` tab: which port is this, and do WE hold fewer than 1,000 points there?

Tapping a port on the world map opens City Info on the right. Its `Invest` tab ranks the
investors, and our own row is pinned at the foot on a cream background no other row has.

OUR POINTS ARE JUDGED BY COUNTING GLYPHS, not by reading them: a lone `5` is not returned by the
parse at all (Lopburi, live 2026-12-12). A number with no comma is below 1,000.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

import numpy as np

_OUR_ROW_RGB = (251, 240, 222)
_TOLERANCE = 5


@dataclass(frozen=True)
class CityInfo:
    port: Optional[str] = None               # the catalogue's spelling
    invest_tab: Optional[Tuple[int, int]] = None
    invest_lit: bool = False
    below_1000: Optional[bool] = None        # None: our row is not on screen, or unreadable
    points: Optional[int] = None             # only when the parse agrees with the glyph count
    close: Optional[Tuple[int, int]] = None

    def below(self, line: int) -> Optional[bool]:
        """Do we hold fewer than `line` points here? None when our row does not say."""
        if self.below_1000 or line <= 1000:
            return self.below_1000
        return None if self.points is None else self.points < line


# What the header prints beside the name: the port's standing on the left, its waters on the right.
_TAGS = re.compile(r"\b(free port|allied port|capital|territory|occupied|(\w+ )?waters|port)\b")


def _port_named(text: str) -> Optional[str]:
    """The port this header names, in the catalogue's spelling where it has one."""
    from actions.world_map_nav import load_port_catalogue
    from memory.places import fold_name
    folded = " ".join(fold_name(text).split())
    ports = {" ".join(fold_name(k).split()): v["name"] for k, v in load_port_catalogue().items()}
    hits = [n for n in ports if f" {n} " in f" {folded} "]
    if hits:
        return ports[max(hits, key=len)]
    # The catalogue has `Malaca` where the game writes `Malacca`, and OCR drops a letter.
    bare = " ".join(_TAGS.sub(" ", folded).split())
    near = difflib.get_close_matches(bare, ports, n=1, cutoff=0.8) if bare else []
    return ports[near[0]] if near else None


def _text(elements) -> str:
    """What these say, left to right. An `icon` is a box with no text, and the word joined the name:
    `ICape Verde … icon` was no port we know (live 2026-12-13)."""
    return " ".join(e.label for e in sorted(elements, key=lambda e: e.x1)
                    if e.label and e.label.lower() != "icon")


def _our_row(rgb, x1: int, x2: int):
    """(top, bottom) of the cream row, or None."""
    cream = (np.abs(rgb[:, x1:x2] - np.array(_OUR_ROW_RGB)) <= _TOLERANCE).all(axis=2)
    ys = np.flatnonzero(cream.mean(axis=1) > 0.5)
    return (int(ys[0]), int(ys[-1])) if len(ys) >= 40 else None


def _glyphs(rgb, box):
    """Widths-apart dark blobs in the right end of our row: (digits, commas), or None."""
    import cv2
    x1, y1, x2, y2 = box
    dark = (rgb[y1:y2, x1:x2].sum(axis=2) < 480).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(dark)
    blobs = sorted((int(x), int(y), int(w), int(h)) for x, y, w, h, a in stats[1:] if a >= 6)
    # THE NUMBER IS THE LAST GROUP. The player's name ends well short of it.
    run = []
    for b in reversed(blobs):
        if run and run[-1][0] - (b[0] + b[2]) > 25:
            break
        run.append(b)
    tall = max((b[3] for b in run), default=0)
    if tall < 14:
        return None
    digits = sum(1 for b in run if b[3] > tall * 0.7)
    commas = sum(1 for b in run if b[3] <= tall * 0.55 and b[1] + b[3] / 2 > max(
        c[1] for c in run if c[3] > tall * 0.7) + tall * 0.6)
    return digits, commas


def read_city_info(frame, elements: Optional[Sequence] = None) -> Optional[CityInfo]:
    """What the open City Info panel says, or None when no such panel is open."""
    if elements is None:
        from vision.omniparser import parse_fast_cached
        elements = parse_fast_cached(frame)
    els = [e for e in elements if e.x1 > frame.width * 0.66]
    by = {}
    for e in els:
        by.setdefault((e.label or "").strip().lower(), []).append(e)
    title = min(by.get("city", []) + by.get("city info", []), key=lambda e: e.y1, default=None)
    tab = min(by.get("invest", []), key=lambda e: e.y1, default=None)
    if title is None or tab is None:
        return None

    cy = (title.y1 + title.y2) // 2
    right = tab.x2                                        # the last tab ends at the panel's edge
    left = min([e.x1 for e in by.get("base", [])], default=tab.x1 - 410)
    close = max((e for e in els if e.y1 < cy < e.y2 and e.x1 > title.x2
                 and abs(e.x2 - right) < 40 and e.x2 - e.x1 < 110),
                key=lambda e: e.x2, default=None)

    header = [e for e in els if title.y2 - 12 <= (e.y1 + e.y2) // 2 <= tab.y1
              and left - 10 <= e.x1 and e.x2 <= right + 10]
    port = _port_named(_text(header))
    if port is None:
        from vision.omniparser import parse_fast_cached
        crop = frame.crop((left, title.y2 - 8, right, tab.y1 + 4))
        crop = crop.resize((crop.width * 2, crop.height * 2))
        port = _port_named(_text(parse_fast_cached(crop)))

    rgb = np.asarray(frame.convert("RGB")).astype(np.int16)
    swatch = rgb[tab.y1 + 12:tab.y1 + 18, tab.x1 + 20:tab.x2 - 20].reshape(-1, 3).mean(axis=0)
    lit = bool(swatch.sum() > 530 and swatch[0] - swatch[2] > 25)

    below = points = None
    row = _our_row(rgb, left + 10, right - 10) if lit else None
    if row is not None:
        got = _glyphs(rgb, (left + (right - left) // 2, row[0] + 3, right - 4, row[1] - 3))
        if got is not None and got[0]:
            below = got[1] == 0 and got[0] <= 3
            for e in els:
                label = (e.label or "").strip()
                if (row[0] <= (e.y1 + e.y2) // 2 <= row[1] and e.x2 > right - 30
                        and label.replace(",", "").isdigit()
                        and len(label.replace(",", "")) == got[0] and e.x1 > left + 150):
                    points = int(label.replace(",", ""))
    return CityInfo(port=port, invest_tab=((tab.x1 + tab.x2) // 2, (tab.y1 + tab.y2) // 2),
                    invest_lit=lit, below_1000=below, points=points,
                    close=((close.x1 + close.x2) // 2, cy) if close is not None else None)


@dataclass(frozen=True)
class CargoPage:
    """City Info's Trade tab: its `Cargo` page lists the goods aboard with their index and price at the port."""
    trade_tab: Optional[Tuple[int, int]] = None
    cargo_tab: Optional[Tuple[int, int]] = None      # shown while the Trade tab is lit
    cargo_lit: bool = False
    rows: tuple = ()                                 # (name, index, price), what is in view


def read_cargo_page(frame, elements, info: CityInfo) -> CargoPage:
    x, y = info.invest_tab
    els = [(e, (e.label or "").strip()) for e in elements if e.cx > frame.width * 0.66]
    at = lambda name, low, high: next(
        ((int(e.cx), int(e.cy)) for e, t in els if t.lower() == name and low < e.cy - y < high), None)
    trade, cargo = at("trade", -20, 20), at("cargo", 40, 110)
    lit = False
    if cargo:
        swatch = np.asarray(frame.convert("RGB")).astype(int)[
            cargo[1] - 20:cargo[1] - 15, cargo[0] - 35:cargo[0] + 35].reshape(-1, 3).mean(axis=0)
        lit = bool(swatch.sum() > 530 and swatch[0] - swatch[2] > 40)
    rows = []
    for e, text in els if lit else ():
        index = re.fullmatch(r"(\d{2,4})\s*%", text)
        if not index or e.cy < cargo[1] + 40:
            continue
        beside = [(o, t) for o, t in els if abs(o.cy - e.cy) < 20 and o is not e]
        name = next((t for o, t in beside if o.cx < e.cx and re.search(r"[A-Za-z]{3}", t)
                     and t.lower() != "icon"), None)
        price = next((t for o, t in beside if o.cx > e.cx and re.fullmatch(r"\d[\d,.]*", t)), None)
        if name and price:
            rows.append((name, int(index[1]), int(re.sub(r"\D", "", price))))
    return CargoPage(trade, cargo, lit, tuple(rows))
