"""A village's Gifting page: the amity it has, and what each gift that can be given is paid in.

    centre   the village's name, its grade and `73,485/100,000`, above a table of every grade
    right    three cards, each with a price bar and a `Gifting` button: grey when it cannot be given

ONLY WHAT IS RECOGNISED MAY PAY. A Friendship Token is recognised by its own picture, a small chest
full of rubies: it has more red in it than a colour test allows a red gem (41 px against a limit of
20), so it is compared before any colour is counted. Measured on the frames of 2026-08-14, the only
ones there are. NOBODY HAS SEEN A PRICE IN BLUE GEMS HERE: it is read by the blue of the gem, as at
the canal, where 405 px of it were measured in the bar at the top of the screen.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional, Tuple

import numpy as np

from vision.region_detectors.canal_office import BLUE_GEM, RED_GEM, UNKNOWN, _fee  # noqa: F401

TOKEN = "Friendship Token"

_GRADES = ("neutral", "favorable", "trusting", "friendly")
_CHEST = Path(__file__).resolve().parents[1] / "assets" / "friendship_token.png"
_LIKE_THE_CHEST = 0.80                # the same chest greyed out, on another ground: see the tests
_BLUE_PX = 100
_CARD_IS_LIT = 200                    # the grade's card is 248 of 255, and 125 behind a question


@dataclass(frozen=True)
class Gift:
    button: Any                       # the `Gifting` element
    paid_in: str                      # TOKEN, BLUE_GEM, RED_GEM, or what else it may be
    price: Optional[int]              # None: not read


@dataclass(frozen=True)
class GiftingPage:
    grade: str                        # "Trusting"
    points: int
    gifts: Tuple[Gift, ...]           # the ones that can be given now, top to bottom
    blue_gems: Optional[int] = None   # held, from the top bar


def read_gifting_page(frame, elements) -> Optional[GiftingPage]:
    """The page, or None when it is not up, not whole, or behind a question."""
    named = [(" ".join((e.label or "").lower().split()), e) for e in elements or []]
    table = next((e for t, e in named if t == "amity effect"), None)
    if table is None or not any(t.startswith(("gift up to max", "gift 1 time")) for t, _e in named):
        return None
    # The table below names all four grades. The village's own is above it.
    grade = next((e for t, e in named if t in _GRADES and e.y2 <= table.y1), None)
    points = next((m for t, e in named if e.y2 <= table.y1
                   and (m := re.fullmatch(r"(\d[\d,.]*)\s*/\s*(\d[\d,.]*)", t))), None)
    if grade is None or points is None or not _is_lit(frame, grade):
        return None
    now, most = (int(re.sub(r"\D", "", n)) for n in points.groups())
    if not 0 <= now <= most or most < 10_000:
        return None
    from brain.commit_actions import has_positive_background
    buttons = [e for t, e in named if t == "gifting" and e.cx > 0.75 * frame.width and e.cy > table.y1]
    live = [b for b in sorted(buttons, key=lambda e: e.cy) if has_positive_background(frame, b)]
    return GiftingPage(grade.label.strip().capitalize(), now,
                       tuple(Gift(b, *_price(frame, b)) for b in live), _blue_gems_held(frame, named))


def _is_lit(frame, grade) -> bool:
    a = np.asarray(frame.convert("L").crop((grade.x1 - 300, grade.y1, grade.x1 - 40, grade.y2)))
    return a.size > 0 and float(np.median(a)) >= _CARD_IS_LIT


def _price(frame, button) -> tuple:
    """(paid in, how many) from the bar on the button's left, as long as two and a half buttons."""
    wide = button.x2 - button.x1
    bar = (int(button.x1 - 2.8 * wide), int(button.y1), int(button.x1 - 0.6 * wide), int(button.y2))
    return currency_in(frame, bar), _number(frame, bar)


def currency_in(frame, box) -> str:
    """What the small picture in `box` is. Two kinds together are not one that may pay."""
    a = np.asarray(frame.convert("RGB").crop(tuple(int(v) for v in box)))
    fee = _fee(frame, box, ())
    if not _has_the_chest(a):
        return fee
    r, g, b = (a[..., n].astype(int) for n in range(3))
    blue = int(((b > 110) & (b > 1.6 * r) & (b > 1.3 * g)).sum())
    return TOKEN if blue < _BLUE_PX else f"{TOKEN} and {BLUE_GEM}"


@lru_cache(maxsize=1)
def _chest() -> np.ndarray:
    from PIL import Image
    return np.asarray(Image.open(_CHEST).convert("RGB"))


def _has_the_chest(a: np.ndarray) -> bool:
    import cv2
    if a.shape[0] < _chest().shape[0] or a.shape[1] < _chest().shape[1]:
        return False
    return float(cv2.matchTemplate(a, _chest(), cv2.TM_CCOEFF_NORMED).max()) >= _LIKE_THE_CHEST


def _number(frame, bar) -> Optional[int]:
    from actions.sail_actions import _ocr_frame
    c = frame.convert("RGB").crop(bar)
    read = [t.strip() for t, conf, *_ in _ocr_frame(c.resize((3 * c.width, 3 * c.height)), min_conf=0.6)]
    numbers = [t for t in read if re.fullmatch(r"\d{1,3}([,.]\d{3})*|\d+", t)]
    return int(re.sub(r"\D", "", numbers[0])) if len(read) == len(numbers) == 1 else None


def _blue_gems_held(frame, named) -> Optional[int]:
    """The number beside the blue gem in the top bar, whose own ground is too red for `_fee`.

    FROM THE LEFT, after the ducats: the sky behind the bar is as blue as the gem. Live 2026-12-31 the 589
    at its right end was taken for the gems, and 44,648 of them were called spent."""
    numbers = sorted((e.x1, t, e) for t, e in named
                     if e.cy < 0.08 * frame.height and re.fullmatch(r"\d[\d,.]*", t))
    if len(numbers) < 2:
        return None
    _x, t, e = numbers[1]
    a = np.asarray(frame.convert("RGB").crop((e.x1 - 50, e.y1, e.x1, e.y2))).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    blue = int(((b > 110) & (b > 1.6 * r) & (b > 1.3 * g)).sum())
    red = int(((r > 110) & (r > 1.6 * b) & (r > 1.6 * g)).sum())
    return int(re.sub(r"\D", "", t)) if blue >= _BLUE_PX and blue > red else None
