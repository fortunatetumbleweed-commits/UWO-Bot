"""The globe on a port's mini-map: the control that opens the world map.

FOUND BY ITS PICTURE, because its position is not fixed. It was a remembered point, (2227, 361),
calibrated with the phone in one landscape. In the other landscape the whole right panel is drawn
about 117px further right, the point lands on the mini-map itself, and the tap opens the PORT map
instead (live 2026-12-12 at Jolo).

Measured over 389 recorded port overworlds in both landscapes: 0.97 or better on 381, and at most
0.31 on the rest, where the panel was covered or not drawn. Sea, village: at most 0.35.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

_TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "chrome" / "port_globe.png"
_MIN_SCORE = 0.75


@lru_cache(maxsize=1)
def _template():
    return cv2.imread(str(_TEMPLATE), cv2.IMREAD_GRAYSCALE)


def find_port_globe(frame) -> Optional[Tuple[int, int]]:
    """The globe's centre, or None when it is not on screen."""
    grey = cv2.cvtColor(np.asarray(frame.convert("RGB")), cv2.COLOR_RGB2GRAY)
    h, w = grey.shape
    t = _template()
    x0, y0 = w * 3 // 4, h // 5                  # the right panel's share of the frame
    area = grey[y0:h // 2, x0:]
    if area.shape[0] < t.shape[0] or area.shape[1] < t.shape[1]:
        return None
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))
    if score < _MIN_SCORE:
        return None
    return x0 + x + t.shape[1] // 2, y0 + y + t.shape[0] // 2
