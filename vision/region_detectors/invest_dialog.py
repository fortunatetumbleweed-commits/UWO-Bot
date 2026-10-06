"""The Bureau's invest dialog — what it will buy, as the GAME computes it.

Opened from Industry / Commerce / Military on the Bureau's Invest sub-menu. It holds one row
per currency, each with `Min  -  <entered>/<available>  +  Max`, and a bottom bar that states
the result of whatever is currently entered:

    Investment Point   1          Total Investment   50,000

THAT BOTTOM BAR IS WHY THIS MODULE EXISTS. The amount is decided in `brain.investment` from
the certificate denominations, but a plan is arithmetic and arithmetic can be wrong about the
world — a misread inventory, a row that would not accept the figure, a rule we have not met.
The dialog recomputes it from what is actually entered, so the leg sets the fields, READS THIS
BACK, and commits only when the game's own answer matches the plan. Check before acting
(Guiding Principle #6), with the check performed by the authority rather than by us.

It is also what made the 2026-10-06 misfire cheap: the dialog opens pre-filled with the
Regular Investment MINIMUM, 50,000 ducats for 1 point, so its commit button is live from the
moment it appears. A leg that commits without setting an amount buys one point. Reading the
bar first turns that from a silent wrong answer into a refusal.

## How the rows are read

A field is an element reading `<entered>/<available>` — `0/1,651`, `0/8`,
`50,000/100,000,000,000` — and nothing else on this dialog has that shape. Each field is
paired with the nearest row LABEL above it, because the game draws label then field, top to
bottom. Pairing by vertical order rather than by a measured offset keeps it working when a
row is greyed out and sits at a different height, which is exactly what the Silver row does
when the player holds none.

## OCR

The point value comes back as `P1` — the trophy glyph in front of the number is read as a
letter. So digits are extracted, not matched: `P1` is 1, and `2,098` is 2098. Note the
project's standing rule that a dot in a number is whatever OCR saw of a comma.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field as _field
from typing import Dict, List, Optional, Sequence, Tuple

from loguru import logger

_FIELD = re.compile(r"^([\d,.]+)\s*/\s*([\d,.]+)$")

# The row labels this dialog can show. Matched as a prefix so `Bronze Share Certificate` and a
# truncated `Bronze Share Certifica` are the same row.
_ROWS = ("Regular Investment", "Bronze Share Certificate",
         "Silver Share Certificate", "Gold Share Certificate")

_POINT_LABEL = "investment point"
_TOTAL_LABEL = "total investment"


def _digits(s: str) -> Optional[int]:
    """The integer inside a label, ignoring any glyph OCR turned into a letter."""
    d = re.sub(r"[^\d]", "", s or "")
    return int(d) if d else None


@dataclass(frozen=True)
class InvestRow:
    name: str
    entered: Optional[int]
    available: Optional[int]
    field_box: Tuple          # tap here to open the keypad — the standard amount prompt


@dataclass(frozen=True)
class InvestDialog:
    """What the dialog currently says it will do."""
    points: Optional[int] = None        # `Investment Point` — the GAME's answer
    ducats: Optional[int] = None        # `Total Investment`
    rows: Dict[str, InvestRow] = _field(default_factory=dict)

    def row(self, name: str) -> Optional[InvestRow]:
        want = name.strip().lower()
        for k, v in self.rows.items():
            if k.lower().startswith(want):
                return v
        return None

    def buys(self, expected_points: int) -> bool:
        """True only when the GAME agrees this will buy what was planned. An unreadable bar
        is False — the whole point is to refuse rather than to assume."""
        return self.points is not None and self.points == int(expected_points)


def read_invest_dialog(elements: Sequence) -> InvestDialog:
    """Read the dialog from a parse. Never raises; an unreadable dialog reads as empty."""
    try:
        items: List[tuple] = []
        for e in elements or []:
            lab = (getattr(e, "label", "") or "").strip()
            try:
                box = (int(e.x1), int(e.y1), int(e.x2), int(e.y2))
            except (TypeError, ValueError):
                continue                 # an element without coordinates blinds nothing
            if lab:
                items.append((box[1], box[0], lab, box))
        items.sort()

        rows: Dict[str, InvestRow] = {}
        last_label: Optional[str] = None
        for _, _, lab, box in items:
            for name in _ROWS:
                if lab.lower().startswith(name.lower()[:14]):
                    last_label = name
                    break
            m = _FIELD.match(lab)
            if m and last_label and last_label not in rows:
                rows[last_label] = InvestRow(name=last_label,
                                             entered=_digits(m.group(1)),
                                             available=_digits(m.group(2)),
                                             field_box=box)

        points = ducats = None
        for i, (y, x, lab, box) in enumerate(items):
            low = lab.lower()
            if low.startswith(_POINT_LABEL) and points is None:
                points = _value_right_of(items, i)
            elif low.startswith(_TOTAL_LABEL) and ducats is None:
                ducats = _value_right_of(items, i)
        return InvestDialog(points=points, ducats=ducats, rows=rows)
    except Exception as exc:              # noqa: BLE001 — a detector must not raise
        logger.debug(f"[invest-dialog] read failed: {exc}")
        return InvestDialog()


def _value_right_of(items, i: int) -> Optional[int]:
    """The number in the IMMEDIATE next element to the right on the same row.

    Immediate matters. The bar reads `Investment Point  1  Total Investment  50,000`, and on
    one real frame OmniParser did not emit the `1` at all. Scanning rightwards for the first
    element that happens to contain digits then reaches PAST `Total Investment` and returns
    ITS value as the point count — a confident wrong number where the honest answer is "not
    read". So take the next element whatever it is, and give up if it is not a number.
    """
    y, x, lab, box = items[i]
    best = None
    for yy, xx, ll, bb in items:
        if xx <= box[2] - 2:
            continue                      # not to the right
        if abs(((bb[1] + bb[3]) // 2) - ((box[1] + box[3]) // 2)) > 24:
            continue                      # not on this row
        if best is None or xx < best[0]:
            best = (xx, ll)
    return _digits(best[1]) if best else None
