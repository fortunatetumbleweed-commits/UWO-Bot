"""The world map's Trade tab: where the game would sell a good the fleet carries, and for how much.

"Owned Trade Goods Recommendation" names one good aboard with its cost, and one port with its index and price.
Nothing is tapped to read it: THE ARROW BESIDE THE PORT SETS SAIL FOR IT AT ONCE (2027-01-01)."""
from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Optional

_PRICE = re.compile(r"(\d[\d,.]*)\s*\(([+-])(\d[\d,.]*)\)?")


def _label(e) -> str:
    return (e.label or "").strip()


def _number(text: str) -> int:
    return int(re.sub(r"\D", "", text))


def read_recommendation(elements) -> Optional[SimpleNamespace]:
    """`good`, `port`, `price`, `index`; all None when the game names no port. None when it was not read, or
    when the price less the gain beside it is not the cost."""
    head = next((e for e in elements if _label(e).lower().startswith("owned trade goods")), None)
    if head is None:
        return None
    below = next((e.cy for e in elements if _label(e).lower() == "booming notice" and e.cy > head.cy), 10_000)
    rows = sorted((e for e in elements if head.cy + 20 < e.cy < below - 20 and abs(e.cx - head.cx) < 300
                   and _label(e).lower() not in ("", "icon")), key=lambda e: e.cy)
    texts = [_label(e) for e in rows]
    if any(t.lower().startswith(("no trade goods", "no cities")) for t in texts):
        return SimpleNamespace(good=None, port=None, price=None, index=None)
    names = [t for t in texts if not re.search(r"\d", t)]
    cost = next((_number(t) for t in texts if re.fullmatch(r"\d[\d,.]*", t)), None)
    price = next((m for m in map(_PRICE.match, texts) if m), None)
    index = next((int(m[1]) for m in (re.match(r"(\d{2,4})%", t) for t in texts) if m), None)
    if len(names) != 2 or cost is None or price is None or index is None:
        return None
    sells, gain = _number(price[1]), _number(price[3]) * (1 if price[2] == "+" else -1)
    return SimpleNamespace(good=names[0], port=names[1], price=sells, index=index) if sells - gain == cost else None
