"""The Immigration Office: the canal card on the right, and the card that asks before crossing.

A FEE IS READ BY WHAT IT IS PAID IN, and only what is recognised counts. Each fee is a brown bar
holding `Free`, or a small picture and an amount. Measured 2026-12-26 on the bars themselves: a
canal ticket is 113-182 px of gold and no red or blue; the top bar's own icons, at the same size,
are 347 gold (ducat), 405 blue (blue gem) and 263 red (red gem).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional, Tuple

import numpy as np

FREE, GOLD, BLUE_GEM, RED_GEM, UNKNOWN = "free", "ticket or ducats", "blue gem", "RED GEM", "unread"

_BAR = (152, 125, 86)                 # the fee bar's brown
_GOLD_PX, _BLUE_PX, _RED_PX = 60, 100, 20


@dataclass(frozen=True)
class CanalCard:
    here: str
    there: str
    ticked: bool                      # Add Trade Goods: unticked, the cargo stays behind
    tick_at: Tuple[int, int]
    use: Any                          # the `Use Canal` element
    cargo: Optional[int] = None       # trade goods aboard; None when a number is not read


@dataclass(frozen=True)
class CanalQuestion:
    fees: Tuple[str, ...]             # one for each bar, top to bottom
    ok: Any
    cancel: Any


def _label(e) -> str:
    return " ".join((getattr(e, "label", "") or "").lower().split())


def _named(elements, *words):
    return next((e for e in elements if any(w in _label(e) for w in words)), None)


def read_canal_card(frame, elements) -> Optional[CanalCard]:
    """The card on the office's landing page, or None when any part of it is not read."""
    from brain.canals import CANALS
    from memory.places import fold_name
    right = [e for e in elements if e.x1 > 0.75 * frame.width]
    use, tick = _named(right, "use canal"), _named(right, "add trade goods")
    uses = _named(right, "remaining usage")
    if use is None or tick is None or uses is None:
        return None
    ends = {fold_name(p): p for pair in CANALS for p in pair}
    # Where the fleet is stands ABOVE where the canal goes. A name can be boxed with the whole
    # card, so it is placed by its top edge.
    names = sorted((e.y1, ends[fold_name(e.label)]) for e in right
                   if fold_name(e.label or "") in ends and e.y1 < uses.y1)
    if len(names) != 2:
        return None
    # The box is left of its words, on their line, and the words may be boxed with the bar below.
    x = int(uses.x1)
    y0, y1 = int(tick.y1), min(int(tick.y1) + 50, frame.height)
    a = np.asarray(frame.convert("RGB").crop((x - 20, y0, x + 24, y1))).astype(int)
    green = (a[..., 1] > 90) & (a[..., 1] > a[..., 0] + 40) & (a[..., 1] > a[..., 2] + 40)
    return CanalCard(names[0][1], names[1][1], bool(green.sum() >= 40), (x + 2, y0 + 32), use,
                     _cargo(right, tick))


def _cargo(right, tick) -> Optional[int]:
    """The load less the four supplies. With no goods aboard the box cannot be ticked, and looks
    just as it does unticked (user, 2026-12-26): the load, 1,137, was then the supplies exactly."""
    def first(e):
        m = re.search(r"(\d[\d,.]*)\s*/", e.label or "")
        return int(re.sub(r"\D", "", m.group(1))) if m else None
    total = _named(right, "total load")
    crew = _named(right, "crew size")
    if total is None or crew is None or first(total) is None:
        return None
    supplies = [first(e) for e in right if total.y1 < e.cy < crew.y1 and e is not total
                and first(e) is not None]
    left = first(total) - sum(supplies)
    return left if len(supplies) == 4 and left >= 0 else None


def read_canal_question(frame, elements) -> Optional[CanalQuestion]:
    """`Use the canal?` and every fee under it, or None when that card is not up."""
    asked = next((e for e in elements if _label(e).startswith("use the canal")
                  and 0.3 * frame.width < e.cx < 0.7 * frame.width), None)
    if asked is None:
        return None
    mid = [e for e in elements if 0.3 * frame.width < e.cx < 0.7 * frame.width and e.cy > asked.y1]
    ok = next((e for e in mid if _label(e) == "ok"), None)
    cancel = next((e for e in mid if _label(e) == "cancel"), None)
    if ok is None or cancel is None:
        return None
    return CanalQuestion(tuple(_fee(frame, b, mid) for b in _bars(frame, cancel, ok)), ok, cancel)


def _bars(frame, cancel, ok) -> list:
    from scipy import ndimage
    x0, y0, x1, y1 = int(cancel.x1), int(0.35 * frame.height), int(ok.x2), int(ok.y1)
    a = np.asarray(frame.convert("RGB").crop((x0, y0, x1, y1))).astype(int)
    marks, _ = ndimage.label(np.abs(a - np.array(_BAR)).max(axis=2) <= 16)
    found = [(s[1].start + x0, s[0].start + y0, s[1].stop + x0, s[0].stop + y0)
             for s in ndimage.find_objects(marks)
             if s[1].stop - s[1].start > 0.6 * (x1 - x0) and s[0].stop - s[0].start > 20]
    return sorted(found, key=lambda b: b[1])


def _fee(frame, bar, elements) -> str:
    a = np.asarray(frame.convert("RGB").crop(bar)).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    if int(((r > 110) & (r > 2.2 * g) & (r > 2.2 * b)).sum()) >= _RED_PX:
        return RED_GEM
    if int(((b > 110) & (b > 1.6 * r) & (b > 1.3 * g)).sum()) >= _BLUE_PX:
        return BLUE_GEM
    if int(((r > 170) & (g > 130) & (b < 130) & (r - b > 70)).sum()) >= _GOLD_PX:
        return GOLD
    if any(_label(e) == "free" and bar[1] <= e.cy <= bar[3] for e in elements):
        return FREE
    return UNKNOWN
