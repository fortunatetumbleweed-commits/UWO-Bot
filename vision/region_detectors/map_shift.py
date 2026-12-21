"""How far the world map moved between two frames, read from the map itself.

A drag is asked for, not granted: the game moves the map about 2.1 px for each px of finger, may
drop the gesture, and stops at the edge of the world. So patches of the old frame are looked for in
the new one, and the movement is the one that several of them agree on.
"""
from __future__ import annotations

from typing import Optional, Tuple

import cv2
import numpy as np

# The part of a 2400x1080 map that never holds one of the map's own controls. A patch of those
# would be found where it was, and vote for "nothing moved". They are looked for EVERYWHERE, though:
# over open sea the one coast both frames show may be the strip under the left-hand buttons.
# The top is below the news banner (y 95-167): live 2026-12-18 it voted "nothing moved" over a map
# that had zoomed, and a second zoom was sent.
_LEFT, _TOP, _RIGHT, _BOTTOM = 0.16, 0.16, 0.86, 0.80
_PATCH = (100, 60)            # half size
_FOUND = 0.80                 # correlation; a patch that is out of view scores under this, or lies
_AGREE = 10                   # px
_TEXTURE = 8.0                # std; open sea matches everywhere


def _grey(frame) -> np.ndarray:
    half = cv2.resize(np.asarray(frame.convert("L")), None, fx=0.5, fy=0.5,
                      interpolation=cv2.INTER_AREA)
    return half


def map_shift(before, after) -> Optional[Tuple[int, int]]:
    """(dx, dy) the map's content moved by, or None when the frames cannot be matched."""
    a, b = _grey(before), _grey(after)
    h, w = a.shape
    x1, y1, x2, y2 = int(w * _LEFT), int(h * _TOP), int(w * _RIGHT), int(h * _BOTTOM)
    px, py = _PATCH[0] // 2, _PATCH[1] // 2
    votes = []
    for cx in range(x1 + px, x2 - px + 1, px):
        for cy in range(y1 + py, y2 - py + 1, py):
            patch = a[cy - py:cy + py, cx - px:cx + px]
            if patch.std() < _TEXTURE:
                continue
            _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(b, patch, cv2.TM_CCOEFF_NORMED))
            if score >= _FOUND:
                votes.append((2 * (at[0] + px - cx), 2 * (at[1] + py - cy)))
    if not votes:
        return None
    v = np.array(votes)
    near = (np.abs(v[:, None] - v[None]) <= _AGREE).all(axis=2)
    best = near[near.sum(axis=1).argmax()]
    if best.sum() < 3:
        return None
    dx, dy = np.median(v[best], axis=0)
    return int(dx), int(dy)
