"""A boom as the world map tells it: the notice at the top, and the port's card it opens.

The notice reads "Valhomas Boom occurred in Jeju." and stays up while the boom is on. Tapping it
opens City Info, whose Prices section says "Booming", the good, the price range it sells at, and how
much of the amount the port will buy is left (user, 2026-12-27).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

_NOTICE = re.compile(r"^\W*(.+?)\s+boom occurred in\s+(.+?)\W*$", re.I)
_RANGE = re.compile(r"^\D*(\d[\d,.]*)\s*%\s*[~\-]\s*(\d[\d,.]*)\s*%\D*$")
_LEFT = re.compile(r"^\D*(\d{1,3})\s*%\D*$")


@dataclass(frozen=True)
class Notice:
    good: str
    port: str
    cx: int
    cy: int


@dataclass(frozen=True)
class Boom:
    good: str
    low: int                # the price index the good sells at, in percent
    high: int
    left: Optional[int]     # percent of what the port will buy still to be bought; None if unread


@dataclass(frozen=True)
class Offer:
    low: int                # what one unit sells for, in ducats
    high: int
    pin: tuple              # (cx, cy) of the pin that opens where the good comes from


def _label(e) -> str:
    return (e.label or "").strip()


def read_notice(elements) -> Optional[Notice]:
    for e in elements:
        m = _NOTICE.match(_label(e))
        if m:
            return Notice(m[1].strip(), m[2].strip(), int(e.cx), int(e.cy))
    return None


def read_boom(elements) -> Optional[Boom]:
    """The boom on the open City Info card, or None: a card without "Booming" has none."""
    if not any(_label(e).lower() == "booming" for e in elements):
        return None
    for e in elements:
        m = _RANGE.match(_label(e))
        if not m:
            continue
        # The good is named on the range's own row, to its left; "left to buy" is just below it.
        row = [x for x in elements if x is not e and abs(x.cy - e.cy) < 25 and x.cx < e.cx
               and _label(x).lower() not in ("", "icon")]
        if not row:
            continue
        below = [(x.cy, int(_LEFT.match(_label(x))[1])) for x in elements
                 if _LEFT.match(_label(x)) and 25 < x.cy - e.cy < 130 and x.cx > row[0].cx]
        low, high = (int(re.sub(r"\D", "", g)) for g in m.groups())
        left = min(below)[1] if below else None
        return Boom(_label(max(row, key=lambda x: x.cx)), low, high,
                    left if left is not None and left <= 100 else None)
    return None


def read_left(frame, elements) -> Optional[int]:
    """What is left, read up close: the whole-frame read lost "100%" (live 2026-12-28).

    Only the right end of the row under the price range: with the "?" beside it in the crop, the
    number comes back as "?/100"."""
    from vision.region_read import read_region
    e = next((x for x in elements if _RANGE.match(_label(x))), None)
    if e is None:
        return None
    w, h = e.x2 - e.x1, e.y2 - e.y1
    box = tuple(int(v) for v in (e.x2 - 0.4 * w, e.y2 + 0.35 * h, e.x2 + 0.17 * w, e.y2 + 2.25 * h))
    found = [int(m[1]) for m in map(_LEFT.match, map(_label, read_region(frame, box))) if m]
    return found[0] if len(found) == 1 and found[0] <= 100 else None


def _icon_right_of(elements, e, within: int = 10_000):
    icons = [x for x in elements if _label(x).lower() == "icon" and abs(x.cy - e.cy) < 25
             and 0 < x.cx - e.cx < within]
    return min(icons, key=lambda x: x.cx) if icons else None


def notice_arrow(elements):
    """The ">" beside "Booming Notice" on the map's Trade tab, or None."""
    head = next((e for e in elements if _label(e).lower() == "booming notice"), None)
    return _icon_right_of(elements, head) if head is not None else None


def window_open(elements) -> Optional[str]:
    """"source" or "notice": which of the two windows is in front. Source opens over the other."""
    names = {_label(e).lower() for e in elements}
    if "source" in names:
        return "source"
    return "notice" if {"booming notice", "unit sales cost"} <= names else None


def close_x(elements, window: str):
    """The X at the right end of that window's title row."""
    title = {"source": "source", "notice": "booming notice"}[window]
    head = next((e for e in elements if _label(e).lower() == title), None)
    return _icon_right_of(elements, head) if head is not None else None


def read_offer(elements, good: str) -> Optional[Offer]:
    """The good's row in the Booming Notice window: its price under "Unit Sales Cost", and its pin."""
    from memory.places import fold_name
    head = next((e for e in elements if _label(e).lower() == "unit sales cost"), None)
    rows = [e for e in elements if fold_name(_label(e)) == fold_name(good)]
    if head is None or not rows:
        return None
    # The port's own card, at the left, names the good too: the row is the one nearest the column.
    row = max((e for e in rows if e.cx < head.cx), key=lambda e: e.cx, default=None)
    pin = _icon_right_of(elements, row, within=300) if row is not None else None
    prices = [int(re.sub(r"\D", "", _label(e))) for e in elements if row is not None
              and re.fullmatch(r"\d[\d,.]*", _label(e))
              and abs(e.cx - head.cx) < 120 and abs(e.cy - row.cy) < 90]
    if pin is None or not prices:
        return None
    return Offer(min(prices), max(prices), (int(pin.cx), int(pin.cy)))
