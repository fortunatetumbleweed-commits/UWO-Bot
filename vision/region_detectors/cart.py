"""What is in the market's cart, read from the pictures in the right panel.

The panel shows the cart and the hold in one strip. Goods in the cart are in colour, with a red X in
the tile's top right corner; goods already aboard are grey (user, 2026-12-24: "that should be a
better indicator that the item is in the cart").

It replaces the PRICE as the first witness. Live 2026-12-24 at Bremen `94,770` read as `770 94,`, so
486 Flour in the cart were taken for an empty one, and two refreshes were bought. The X is drawn, not
written, so there is nothing to misread.

Measured on the purchase pages of four runs in December 2026: one X on every page with a price, none
on any page without. The red season ribbon on a shop tile is the only thing like it: it fills 0.56 of
its box against the X's 0.82, and it is outside the panel.
"""
from __future__ import annotations

from typing import Optional, Sequence

from loguru import logger

_X_SIDE = (22, 36)          # the X measured 28x28
_X_MIN_FILL = 0.70          # measured 0.82
_TILE_SIDE = 120            # the X's right edge is the tile's right edge
_MIN_LIKENESS = 0.85        # the good's own tile measured 0.94-1.00, the best other tile 0.61


def cart_tiles(frame, elements, commit=None) -> Optional[list]:
    """The cart's tiles as (x1, y1, x2, y2). [] is an empty cart; None is "could not look"."""
    import cv2
    import numpy as np

    left = getattr(commit, "x1", None)
    if left is None:
        left = next((e.x1 for e in elements or []
                     if (getattr(e, "label", "") or "").strip().lower() == "cargo"), None)
    if left is None or not hasattr(frame, "convert"):
        return None
    bottom = getattr(commit, "y1", None) or frame.height
    a = np.asarray(frame.convert("RGB")).astype(int)[:int(bottom), int(left):]
    red = ((a[..., 0] > 170) & (a[..., 0] - a[..., 1] > 90)
           & (a[..., 0] - a[..., 2] > 90)).astype(np.uint8)
    # The white cross cuts the red square in four; closing joins it again.
    joined = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, _labels, stats, _centres = cv2.connectedComponentsWithStats(joined)
    out = []
    for x, y, w, h, _area in stats[1:count]:
        if not all(_X_SIDE[0] <= side <= _X_SIDE[1] for side in (w, h)):
            continue
        if red[y:y + h, x:x + w].mean() < _X_MIN_FILL:
            continue
        x2 = int(left + x + w)
        out.append((x2 - _TILE_SIDE, int(y), x2, int(y) + _TILE_SIDE))
    return sorted(out, key=lambda t: (t[1] // _TILE_SIDE, t[0]))


def name_of(frame, tile, goods: Sequence) -> Optional[str]:
    """Which of the shop's `goods` this cart tile is, by its picture. None when none matches.

    Both pictures are drawn at the same size, and the match ignores brightness, so a shop tile that
    went grey when its shelf was emptied still matches.
    """
    import cv2
    import numpy as np

    grey = cv2.cvtColor(np.asarray(frame.convert("RGB")), cv2.COLOR_RGB2GRAY)
    x1, y1, x2, y2 = tile
    # The picture alone: below the X, above the count.
    art = grey[y1 + 32:y2 - 32, x1 + 8:x2 - 8]
    shop = grey[:, :x1 - 20]
    if art.size == 0 or shop.shape[0] < art.shape[0] or shop.shape[1] < art.shape[1]:
        return None
    _low, likeness, _at, (mx, my) = cv2.minMaxLoc(
        cv2.matchTemplate(shop, art, cv2.TM_CCOEFF_NORMED))
    if likeness < _MIN_LIKENESS:
        return None
    cx, cy = mx + art.shape[1] // 2, my + art.shape[0] // 2
    # The picture is on the left of its shop tile, whose centre is where the tile is tapped.
    near = [g for g in goods if 0 < (getattr(g, "tap_x", None) or 0) - cx < 260
            and abs((getattr(g, "tap_y", None) or 0) - cy) < 120]
    if not near:
        return None
    return min(near, key=lambda g: abs(g.tap_y - cy) + abs(g.tap_x - cx)).name


def goods_in_cart(frame, elements, goods, commit=None) -> Optional[list]:
    """The cart's goods by name, "?" for a picture that matched nothing; None if it was not read."""
    try:
        tiles = cart_tiles(frame, elements, commit)
        return None if tiles is None else [name_of(frame, t, goods) or "?" for t in tiles]
    except Exception as exc:                  # noqa: BLE001 — the price is still there to read
        logger.debug(f"[market] could not look at the cart's tiles: {exc}")
        return None
