"""The world map's investment pills — which ports still need investing in.

In Invest mode (the `Invest` button, bottom-left of the world map) each INVESTABLE port
carries a small light plate under its name holding THE PLAYER'S OWN investment points there.
Confirmed 2026-10-06: a port whose pill read `43` showed `43 / 500` inside its own Bureau.

    red glyphs    the port holds FEWER than 500 points  -> it needs work
    dark glyphs   500 or more                           -> leave it alone
    NO PILL       not investable — another nation's territory (Lisboa, Faro, Azores, Madeira)

WHY 500 MATTERS: it is the floor for receiving ANY weekly reward. The bottom tier of the
ranking table is literally `Over 500 Private Investment Points`, so a red port pays nothing
at all. Each one cleared converts from zero into ~61 gems a week
(see docs/exploration_and_investment.md).

## Why this takes TWO signals and not one

**Colour alone cannot do it, and the first measurement said otherwise because it only ever
looked at pills.** Sampling the saturated cores of pill glyphs against the SPANISH FLAGS
scattered over the same map:

    pill glyph core   rgb(228, 33, 33)    r-b = 194-196
    flag red core     rgb(208, 27, 28)    r-b = 180-182

Thirteen points apart. The plates behind them are no better — warm cream rgb(218,202,197)
against the flag's near-neutral rgb(211-224, 207-216) — and so is every other pixel test
tried: the red is the game's red, drawn by the same palette in both places.

**The parse alone cannot do it either.** OmniParser merges pills with whatever label is
nearest: Seville's `2,098` came back as `'2,098 eutaso'`, wearing half of Ceuta's name.

**Together they are clean.** The parse proposes candidates — an element whose label is NOTHING
BUT digits and commas, which no flag ever is — and the colour decides the state. Measured
across one frame's ten numeric elements:

    red pills     236 - 436 saturated-red pixels in the box
    dark pills      0

Zero against two hundred and thirty-six. That is the good kind of separation, and it is the
same shape as `destination_rail`: two weak signals, each useless alone.

## What it deliberately does not do

**A merged label is a MISS, not a guess.** `'2,098 eutaso'` is dropped, so that dark pill goes
unreported. For the work list that costs nothing — only the RED ones are work — and a missed
red port is a port visited later rather than a wrong tap now. Guessing which port a merged
label belonged to would be the fallback that fires when guessing is worst.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Sequence

import numpy as np
from loguru import logger

# The saturated core of the pill's red glyphs, measured 2026-10-06 at four pills across the
# frame: rgb(228, 33, 33) +/- 2. The bounds are loose enough to survive antialiasing and far
# from anything the dark glyphs (rgb ~98,99,109) can reach.
_RED = dict(r_min=200, g_max=70, b_max=70)

# Red pixels inside a pill's box, measured: 236-436 when red, exactly 0 when dark. Fifty is
# nowhere near either, which is why it is not a tuned number.
_RED_PIXELS_MIN = 50

_DIGITS_ONLY = re.compile(r"^[\d,]+$")


@dataclass(frozen=True)
class InvestmentPill:
    """One port's pill. `value` is advisory — `needs_investment` is read from the COLOUR."""
    value: Optional[int]
    box: tuple                 # (x1, y1, x2, y2)
    needs_investment: bool     # the glyphs are red: under 500

    @property
    def centre(self) -> tuple:
        x1, y1, x2, y2 = self.box
        return ((x1 + x2) // 2, (y1 + y2) // 2)


def detect_investment_pills(frame, elements: Optional[Sequence] = None
                            ) -> List[InvestmentPill]:
    """Every pill the parse offered and the pixels could judge. Never raises."""
    try:
        if elements is None:
            from vision.omniparser import parse_fast_cached
            elements = list(parse_fast_cached(frame))
        arr = np.asarray(frame.convert("RGB")).astype(int)
        h, w = arr.shape[:2]
        out: List[InvestmentPill] = []
        for e in elements:
            label = (getattr(e, "label", "") or "").strip()
            if not _DIGITS_ONLY.match(label):
                continue                      # a flag is never a bare number; nor is chrome
            x1, y1 = max(0, int(e.x1)), max(0, int(e.y1))
            x2, y2 = min(w, int(e.x2)), min(h, int(e.y2))
            if x2 <= x1 or y2 <= y1:
                continue
            p = arr[y1:y2, x1:x2].reshape(-1, 3)
            red = int(((p[:, 0] > _RED["r_min"])
                       & (p[:, 1] < _RED["g_max"])
                       & (p[:, 2] < _RED["b_max"])).sum())
            try:
                value = int(label.replace(",", ""))
            except ValueError:
                value = None
            out.append(InvestmentPill(value=value, box=(x1, y1, x2, y2),
                                      needs_investment=red >= _RED_PIXELS_MIN))
        return out
    except Exception as exc:                  # noqa: BLE001 — a detector must not raise
        logger.debug(f"[invest-pill] detection failed: {exc}")
        return []


def ports_needing_investment(frame, elements: Optional[Sequence] = None
                             ) -> List[InvestmentPill]:
    """The work list: the red pills only."""
    return [p for p in detect_investment_pills(frame, elements) if p.needs_investment]
