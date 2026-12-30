"""The harbour's Supply page: which saved ratio is picked, and what it loads.

Custom, Adventure, Trade and Combat each share the hold out between water, food and goods. The game
remembers the tab, and every departure loads what it says. Under each kind stands `have/target`, with
the difference in brackets when there is more than the target: `811(+378)/433`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Tuple

import numpy as np

_TABS = ("custom", "adventure", "trade", "combat")
_AMOUNT = re.compile(r"(\d[\d,.]*)(?:\([^)]*\))?\s*/\s*(\d[\d,.]*)")


@dataclass(frozen=True)
class SupplyPage:
    lit: str                              # the tab that is picked
    capacity: int
    goods: int
    water: Tuple[int, int]                # aboard, and what the lit tab loads
    food: Tuple[int, int]
    tabs: dict = field(default_factory=dict)
    sell_overload: Optional[object] = None

    @property
    def overloaded(self) -> bool:
        """More supply aboard than the tab allows, which `Sell Overload` sells."""
        return self.water[0] > self.water[1] or self.food[0] > self.food[1]


def _amount(text: str) -> Optional[Tuple[int, int]]:
    m = _AMOUNT.search(text or "")
    return tuple(int(re.sub(r"\D", "", g)) for g in m.groups()) if m else None


def read_supply_page(frame, elements) -> Optional[SupplyPage]:
    """The page, or None when any part of it a decision is made from is not read."""
    named = [(e, (e.label or "").strip().lower()) for e in elements]
    title = next((e for e, t in named if t == "set ratio"), None)
    if title is None:
        return None
    tabs = {t: e for e, t in named if t in _TABS and abs(e.cy - title.cy) < (title.y2 - title.y1)}
    if len(tabs) < len(_TABS):
        return None
    rgb = np.asarray(frame.convert("RGB"), dtype=float)
    # The lit tab is the pale one. Its brightness and not its hue: the others are the same brown.
    lit = max(tabs, key=lambda t: rgb[tabs[t].y1:tabs[t].y2, tabs[t].x1:tabs[t].x2].mean())

    amounts = [(e, a) for e, t in named for a in [_amount(t)] if a]

    def under(kind: str) -> Optional[Tuple[int, int]]:
        head = next((e for e, t in named if t == kind), None)
        below = [(e.cy, a) for e, a in amounts
                 if head is not None and e.cy > head.cy and e.x1 <= head.cx <= e.x2]
        return min(below)[1] if below else None

    water, food, goods = under("water"), under("food"), under("trade goods")
    load = min(((e.cy, a) for e, a in amounts), default=(0, None))[1]      # the topmost one
    if None in (water, food, goods, load):
        return None
    button = next((e for e, t in named if t.startswith("sell overload")), None)
    return SupplyPage(lit=lit, capacity=load[1], goods=goods[0], water=water, food=food, tabs=tabs,
                      sell_overload=button)
