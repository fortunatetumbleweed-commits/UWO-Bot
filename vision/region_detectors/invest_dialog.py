"""The Bureau's Invest screens — the port's standing, and what a commit will buy.

Two readings, both from the Invest sub-menu reached through a port's Bureau: the right
panel's `Investment Point Goal`, which is what the port HOLDS, and the category dialog's
bottom bar, which is what a commit WOULD BUY.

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

# A DEED IS KNOWN BY WHAT IT IS WORTH (user, 2026-12-16): every deed row prints `1,000,000 will be
# invested per page`. Its name changes with the season — `Alliance Bronze Credit` in April 2026,
# `Bronze Share Certificate` in October, `Bronze Exploration Sponsorship Letter` in December — and
# the value is what the plan is made from. So the value names the row, as Bronze, Silver or Gold
# whatever is printed beside it, and the printed name is only asked when that line was not read.
# The three lines read right on 219 of 220 looks.
_WORTH = re.compile(r"(\d[\d,.]*)\s*will be\b", re.I)
_DEED_OF = {1_000_000: "Bronze", 100_000_000: "Silver", 1_000_000_000: "Gold"}   # ducats a page
_DEED_WORDS = ("certificate", "letter")
_DENOMINATIONS = ("bronze", "silver", "gold")

# `0/270` read as `270`, `0/10` as `/10`: the bright entered figure on the grey field is
# dropped by the whole-frame parse. A half-read field cannot say what was entered, so it is
# re-read from a crop.
_BARE = re.compile(r"^/?[\d,.]+$")
_JOINED_FIELD = re.compile(r"(\d[\d,.]*)\s*/\s*(\d[\d,.]*)")


def _row_name(lab: str) -> Optional[str]:
    low = lab.lower()
    if low.startswith("regular invest"):
        return lab
    first = low.split(" ", 1)[0]
    if first in _DENOMINATIONS and any(w in low for w in _DEED_WORDS):
        return first.capitalize()
    return None


def _deed_worth(lab: str) -> Optional[str]:
    """The deed this value line belongs to. One worth something new is named by its value, so it is
    a row of its own and nobody's Bronze; a figure that is not well formed names nothing."""
    m = _WORTH.search(lab)
    if not m or not _GROUPED.fullmatch(m.group(1)):
        return None
    worth = _digits(m.group(1))
    return _DEED_OF.get(worth, f"Deed of {worth:,}")

_POINT_LABEL = "investment point"

# `2,088 (+2,001)` — the total this port WOULD HOLD after committing, and the gain. OmniParser
# returns it as `2,088/+2,001`, so the bracket is matched loosely. Stripping non-digits and
# reading it as one number yields 20,882,001, which is what happened live 2026-10-07.
_TOTAL_GAIN = re.compile(r"^([\d,.]+)\s*[/(\s]*\+\s*([\d,.]+)\)?$")

# The same figure read off a CROP, where the parse splits it in unpredictable places. Applied
# to every fragment joined in x order, so it does not care where the splits fall.
_JOINED_TOTAL_GAIN = re.compile(r"(\d[\d,.]*)\s*[/()\s]*\+\s*(\d[\d,.]*)")
_TOTAL_LABEL = "total investment"
_GROUPED = re.compile(r"[1-9]\d{0,2}(?:[,.]\d{3})*")   # 3,000 / 2.000 / 12 — never 3,0001 or 1,
_CROP_SCALES = (3, 2, 4)      # no one size reads every bar; see `_total_from_crop`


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
    """What the dialog currently says it will do.

    `total_after` is the figure that matters: THE PORT'S TOTAL ONCE THIS IS COMMITTED, as the
    game computes it. It answers the leg's condition directly and needs no holding read from
    the right panel — which the dialog covers in half the device's rotations.
    """
    total_after: Optional[int] = None   # `Investment Point` — the resulting total
    gain: Optional[int] = None          # the `(+N)` beside it
    ducats: Optional[int] = None        # `Total Investment`
    rows: Dict[str, InvestRow] = _field(default_factory=dict)

    def row(self, name: str) -> Optional[InvestRow]:
        want = name.strip().lower()
        for k, v in self.rows.items():
            if k.lower().startswith(want):
                return v
        return None

    def reaches(self, target: int) -> bool:
        """True only when the GAME says committing this leaves the port at or above `target`.
        An unreadable bar is False — the whole point is to refuse rather than to assume."""
        return self.total_after is not None and self.total_after >= int(target)


def read_invest_dialog(elements: Sequence, frame=None) -> InvestDialog:
    """Read the dialog from a parse. Never raises; an unreadable dialog reads as empty.

    `frame` enables the CROP fallback for the resulting total. The whole-frame parse returns
    `Investment Point` and `Total Investment` reliably and the figure BETWEEN them only
    sometimes — live 2026-10-07 it was missing on every tick of one run and present minutes
    earlier. CLAUDE.md's standing rule covers exactly this: a whole-frame parse answers
    coarse questions, and CONTENT a decision is made from is cropped and read at full size.
    """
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
        worths = [box for _, _, lab, box in items if _deed_worth(lab)]
        bare: Dict[str, list] = {}             # label -> what may be its half-read field
        line: Dict[str, tuple] = {}            # label -> its row's `Max`, which gives the height
        for _, _, lab, box in items:
            name = _deed_worth(lab) or _row_name(lab)
            if name and name.lower() in _DENOMINATIONS and not _deed_worth(lab) \
                    and any(abs(w[1] - box[1]) <= 2 * (box[3] - box[1]) for w in worths):
                continue                       # this row's value has already said what it is
            if name:
                last_label = name
                continue
            if lab.lower() == "max" and last_label:
                line.setdefault(last_label, box)
            m = _FIELD.match(lab)
            if m and last_label and last_label not in rows:
                rows[last_label] = InvestRow(name=last_label,
                                             entered=_digits(m.group(1)),
                                             available=_digits(m.group(2)),
                                             field_box=box)
            elif ((_BARE.match(lab) or lab.lower() == "icon") and last_label
                  and box[2] - box[0] >= 200 and box[3] - box[1] <= 100):
                # Field-wide, so the field and not a price. AN `icon` TOO: the green fill behind
                # `1/2`, and the grey one behind `0/0`, leave the parse a box with no text. Live
                # 2026-12-13 that silver row read as absent, and ducats paid for it a second time.
                bare.setdefault(last_label, []).append(box)
        def read_from_crops(candidates):
            for name, boxes in candidates.items():
                for box in boxes:                  # a greyed `Min` is as wide; it has no figure
                    if name in rows or frame is None:
                        break
                    got = _field_from_crop(frame, box)
                    if got:
                        rows[name] = InvestRow(name=name, entered=got[0], available=got[1],
                                               field_box=box)
        read_from_crops(bare)
        # NO BOX AT ALL for a field, as for an empty silver row beside an empty bronze one (live
        # 2026-12-13 at Quelimane). The fields share one column, and `Max` sits on the row's line.
        # AFTER the crops: at Sierra Leone no field was read whole, and the column came from them.
        column = next((r.field_box for r in rows.values()), None)
        if column:
            read_from_crops({name: [(column[0], beside[1], column[2], beside[3])]
                             for name, beside in line.items()})

        total_after = gain = ducats = None
        for i, (y, x, lab, box) in enumerate(items):
            low = lab.lower()
            if low.startswith(_POINT_LABEL) and total_after is None:
                raw = _label_right_of(items, i)
                m = _TOTAL_GAIN.match(raw or "")
                # WELL-FORMED OR NOT AT ALL: live 2026-12-11 the whole-frame parse returned
                # `3,0001+2,000` for `3,000 (+2,000)` — the green badge's edge read as a `1` —
                # and that is 30,001. A group of four digits after a comma is not a number the
                # game prints, so the figure is left to the enlarged crop below.
                if m and _GROUPED.fullmatch(m.group(1)) and _GROUPED.fullmatch(m.group(2)):
                    total_after, gain = _digits(m.group(1)), _digits(m.group(2))
                # A BARE NUMBER IS REFUSED. Total and gain cannot be told apart from one
                # figure, and mistaking the gain for the total under-reads the result by the
                # port's whole existing holding.
            elif low.startswith(_TOTAL_LABEL) and ducats is None:
                ducats = _digits(_label_right_of(items, i) or "")
        if total_after is None and frame is not None:
            total_after, gain = _total_from_crop(frame, items)
        return InvestDialog(total_after=total_after, gain=gain, ducats=ducats, rows=rows)
    except Exception as exc:              # noqa: BLE001 — a detector must not raise
        logger.debug(f"[invest-dialog] read failed: {exc}")
        return InvestDialog()


def _field_from_crop(frame, box):
    """`(entered, available)` re-read from an enlarged crop of one field, or None."""
    try:
        from vision.omniparser import parse_fast_cached
        crop = frame.crop((box[0] - 4, box[1] - 4, box[2] + 4, box[3] + 4))
        crop = crop.convert("RGB")             # see `_total_from_crop`
        for scale in _CROP_SCALES:             # 3x alone gave Willemstad's no text (2026-12-13)
            frags = sorted((int(getattr(e, "x1", 0)), (getattr(e, "label", "") or "").strip())
                           for e in parse_fast_cached(
                               crop.resize((crop.width * scale, crop.height * scale))))
            m = _JOINED_FIELD.search("".join(f for _, f in frags if f and f.lower() != "icon"))
            # Well-formed or another size: `100,000,000,00` is a figure with its end cut off.
            if m and all(g == "0" or _GROUPED.fullmatch(g) for g in m.groups()):
                return _digits(m.group(1)), _digits(m.group(2))
        return None
    except Exception as exc:              # noqa: BLE001
        logger.debug(f"[invest-dialog] field crop read failed: {exc}")
        return None


def _label_right_of(items, i: int) -> Optional[str]:
    """The IMMEDIATE next element's label, to the right on the same row.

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
    return best[1] if best else None


# ── the right panel: what this port already holds ────────────────────────────

_GOAL_LABEL = "stment point goal"


def read_point_goal(elements: Sequence) -> Tuple[Optional[int], Optional[int]]:
    """`(held, goal)` from the Invest sub-menu's right panel — `85 / 500`.

    THIS IS THE PER-PORT CONDITION. The leg is done when `held` reaches its target, and the
    target is our own rather than this panel's 500: 500 is only the floor for receiving any
    weekly reward at all, and a port left there goes red again the next week.

    The panel splits two ways depending on the parse — one element reading `85 / 500`, or two
    reading `85` and `500` — so both are handled. The numbers sit just BELOW the label, which
    on some frames has a box that encloses them.

    Returns (None, None) when it cannot be read, never a guess: a wrong `held` sizes the
    payment wrongly, and the payment is the irreversible part.
    """
    try:
        label = None
        items = []
        for e in elements or []:
            lab = (getattr(e, "label", "") or "").strip()
            try:
                box = (int(e.x1), int(e.y1), int(e.x2), int(e.y2))
            except (TypeError, ValueError):
                continue
            if not lab:
                continue
            if _GOAL_LABEL in lab.lower() or lab.lower().endswith("point goal"):
                label = box
            items.append((box, lab))
        if label is None:
            return None, None

        below = []
        for box, lab in items:
            if _GOAL_LABEL in lab.lower() or lab.lower().endswith("point goal"):
                continue
            if not (label[1] - 8 <= box[1] <= label[1] + 90):
                continue
            if box[0] < label[0] - 20 or box[0] > label[0] + 400:
                continue
            below.append((box[0], lab))
        below.sort()

        for _, lab in below:
            if "/" in lab:
                a, b = lab.split("/", 1)
                return _digits(a), _digits(b)
        nums = [_digits(lab) for _, lab in below if _digits(lab) is not None]
        if len(nums) >= 2:
            return nums[0], nums[1]
        # ONE NUMBER IS NOT AN ANSWER. The dialog is drawn over this panel's left edge, so
        # `86 / 500` can arrive as a bare `500` — and returning that as the holding would
        # report a port at 86 as a port at 500 and under-buy by 414 points. Which of the two
        # survived cannot be told from one number, so neither is reported.
        return None, None
    except Exception as exc:              # noqa: BLE001
        logger.debug(f"[invest-dialog] point goal read failed: {exc}")
        return None, None


# `Investment points will fall by 451 points(5%) after calculations.` — and, when nothing was
# invested for two weeks, the same sentence behind `With no investment records for ...`.
#
# THE LAST LETTER MAY BE ANYTHING: Edinburgh's came back `100 point: (5%)` on four looks running
# (live 2026-12-15) and a port at its 2,000 was reported as a failure. The figures are what is
# checked, by their own arithmetic.
_DROP = re.compile(r"fall\s+by\s+([\d,.]+)\s*point\S?\s*\(\s*(\d+(?:\.\d+)?)\s*%", re.I)


def read_weekly_drop(elements: Sequence, held: Optional[int]) -> Optional[float]:
    """The percent our points will fall by at the weekly calculation, or None.

    Read with NO dialog up: the category dialog prints the same sentence in its own footer.

    THE SENTENCE CHECKS ITSELF. It prints the points as well as the percent, and the port's
    holding is on the same screen, so `70 points(7%)` of 1,000 must agree — the game rounds
    up (451 of 9,002; 2,551 of 51,004). A `15%` that lost its 1 would otherwise read as a
    healthy port, so a percent that fails its own arithmetic is not reported.
    """
    if not held:
        return None
    lines = []
    for e in elements or []:
        lab = (getattr(e, "label", "") or "").strip()
        try:
            if lab:
                lines.append((int(e.y1), int(e.x1), lab))
        except (TypeError, ValueError):
            continue
    for y, x, lab in lines:
        if "will fall" not in lab.lower():
            continue
        # A longer figure can push the percent onto the next line of the same paragraph.
        under = [t for yy, xx, t in sorted(lines) if 0 < yy - y <= 50 and abs(xx - x) <= 20]
        m = _DROP.search(" ".join([lab] + under[:1]))
        if not m:
            continue
        points, pct = _digits(m.group(1)), float(m.group(2))
        if points is not None and abs(points - held * pct / 100) <= 1:
            return pct
        logger.warning(f"[invest-dialog] {m.group(0)!r} does not agree with {held:,} held — "
                       f"not reported")
    return None


def _total_from_crop(frame, items):
    """Re-read the resulting total from a CROP between the bar's two labels, enlarged.

    The figure sits in the gap between `Investment Point` and `Total Investment`, which the
    parse does return. So the region is located by what surrounds it rather than by a
    remembered coordinate, and only that region is magnified.
    """
    try:
        # ANCHOR ON `Total Investment`, WHICH IS UNAMBIGUOUS, AND PAIR ON ITS ROW.
        # `Investment Point` as a prefix also matches the footer sentence `Investment points
        # will fall by 5 points...`, and live 2026-10-07 that footer won — the crop then
        # spanned half the dialog and the figure came back in pieces. The two labels of the
        # bar share a row; the footer does not.
        right = None
        for (_, _, lab, box) in items:
            if lab.lower().startswith(_TOTAL_LABEL):
                right = box
                break
        if right is None:
            return None, None
        row_mid = (right[1] + right[3]) // 2
        left = None
        for (_, _, lab, box) in items:
            if not lab.lower().startswith(_POINT_LABEL):
                continue
            if abs(((box[1] + box[3]) // 2) - row_mid) > 24:
                continue                       # a different row — the footer, not the bar
            if box[2] < right[0]:
                left = box
                break
        if left is None:
            return None, None
        pad = 6
        crop = frame.crop((left[2] + pad, min(left[1], right[1]) - pad,
                           right[0] - pad, max(left[3], right[3]) + pad))
        if crop.width < 10 or crop.height < 10:
            return None, None
        # RGB, ALWAYS: the runner's screencap is RGBA, and on 2026-12-11 the same bar read
        # `3,000 (+2,000)` as RGB and `30,001 (+2,000)` as RGBA.
        crop = crop.convert("RGB")
        from vision.omniparser import parse_fast_cached
        for scale in _CROP_SCALES:
            # JOIN THE FRAGMENTS, THEN READ THE WHOLE STRING. Enlarged, the parse splits this
            # figure differently every time — `Y2,008` + `+1,921` on one tick, `Y2,008` + `+1,`
            # + `921` on the next — so matching per element reads the gain as 1. Concatenating
            # in x order and matching once is indifferent to where the splits fall.
            frags = []
            for e in parse_fast_cached(crop.resize((crop.width * scale, crop.height * scale))):
                lab = (getattr(e, "label", "") or "").strip()
                if lab and lab.lower() != "icon":
                    frags.append((int(getattr(e, "x1", 0)), lab))
            frags.sort()
            # The badge's edge also comes back as a bracket INSIDE a figure: `+20,(` + `001`.
            joined = re.sub(r"[()|]", "", "".join(f for _, f in frags))
            m = _JOINED_TOTAL_GAIN.search(joined)
            # WELL-FORMED OR LOOK AGAIN AT ANOTHER SIZE. Live 2026-12-12 the 3x parse of
            # `2,000 +1,000` dropped the last group every time, and `+1,` was reported as 1.
            if m and _GROUPED.fullmatch(m.group(1)) and _GROUPED.fullmatch(m.group(2)):
                return _digits(m.group(1)), _digits(m.group(2))
        return None, None
    except Exception as exc:              # noqa: BLE001
        logger.debug(f"[invest-dialog] crop read failed: {exc}")
        return None, None
