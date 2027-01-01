"""What goods sell for, port by port, kept from every Sell page the bot has open anyway.

One unit aboard is enough to read a price (user, 2027-01-01), so whatever the hold carries is a sample
for every market on the way. A row is the tile as it was read; the price at an index of 100% is worked
out when it is asked for."""
from __future__ import annotations

import time
from typing import Optional

from brain.experience import Experience

_LATEST = 5                  # of a port's rows: prices move with the season and the trend


def _apart(row: dict, asked: dict) -> float:
    return 0.0 if (row["good"], row["port"]) == (_key(asked["good"]), _key(asked["port"])) else 1.0


PRICES = Experience("prices", _apart)


def _key(name) -> str:
    return " ".join(str(name or "").lower().split())


def keep(goods, port: Optional[str]) -> None:
    """`goods`: the tiles of a Sell page, as `vision.market_reader` gives them. A page read twice in one
    visit is kept once, and a tile whose price was not read, or is 0, says nothing."""
    for g in goods or ():
        name, price, index = (getattr(g, a, None) for a in ("name", "sell_price", "index_pct"))
        if not port or not name or not price or not index:
            continue
        row = {"good": _key(name), "port": _key(port), "price": int(price), "index": int(index)}
        last = [r for r in PRICES.rows()[-60:] if _apart(r, row) == 0]
        if not last or (last[-1]["price"], last[-1]["index"]) != (row["price"], row["index"]):
            PRICES.record(**row, at=round(time.time()))


def _usual(rows) -> int:
    """The middle one of the latest, at an index of 100%."""
    worth = sorted(r["price"] * 100 / r["index"] for r in rows[-_LATEST:])
    return round(worth[len(worth) // 2])


def expected(good: str, port: str) -> Optional[int]:
    """What a unit brings at the port. Never seen there: the least it brings at any port it was seen at,
    so that a guess never beats a price that is known. None when it was never seen on sale."""
    rows = [r for r in PRICES.rows() if r["good"] == _key(good)]
    here = [r for r in rows if r["port"] == _key(port)]
    if here:
        return _usual(here)
    return min((_usual([r for r in rows if r["port"] == p]) for p in {r["port"] for r in rows}), default=None)


def seen_at(good: str, port: str, since: float = 0.0) -> bool:
    """Was it ever, or since this `time.time()`, seen on sale there?"""
    return any(r["at"] >= since for r in PRICES.rows() if (r["good"], r["port"]) == (_key(good), _key(port)))
