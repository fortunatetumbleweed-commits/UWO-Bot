"""The world map's OVERLAY MODE selector — what the map is currently drawing.

The bottom-left of the world map carries three white buttons: `Trade Event Schedule`,
`My Location`, and a third whose label is NOT a command but the NAME OF THE CURRENT MODE
(user, 2026-10-06: *"that is actually a selection button, tap it opens the other options"*).
Tapping it raises a 3x3 flyout directly above, and the modes seen there are:

    Limited Area        Monopolizing Guild    Invest
    Enemy Company LV    Company LV            Seaworthiness
    None                Momentum              Ice Breaking

`Invest` is the one that draws the investment pills, so it is the PRECONDITION for reading
the work list at all (`vision.region_detectors.investment_pill`).

## `Invest` appears TWICE, and colour tells them apart

With the flyout open the word is on screen in two places that do OPPOSITE things — the
flyout option SELECTS the mode, the selector below merely OPENS the flyout. Tapping by
label alone is a coin flip between them.

No geometry is needed, because the game colours them differently. Measured on one frame:

    selected flyout option      68.7% gold,    0% white
    the five other options       0.0% gold,    0% white     (flat grey)
    the selector and fixtures    0.0% gold, 72.8-75.8% white

68.7% sits inside the 64-91% band CLAUDE.md records for the game's positive controls, so
this is the same palette `brain.commit_actions.has_positive_background` already knows — not
a new measurement to maintain.

## What already exists, and the one gap this fills

`actions.ui.tap_text` is how this cluster is already worked — `run_event_sell` taps
`Trade Event Schedule` with it — and it stays the way to tap the SELECTOR, whose label is
unique while the flyout is shut. It also accepts x/y bounds, which could separate the two
`Invest`s by height. That would be an absolute coordinate meaning *"the flyout, not the
selector"*, and CLAUDE.md's rule is to find the element instead. Colour survives a re-layout;
a y bound does not. So this module exists for ONE step — telling the flyout option from the
selector — and defers to `tap_text` for the rest.

THE SELECTOR'S LABEL IS NOT FIXED. `vision.state_fingerprints_data` records
`WORLD_MAP_BOTTOM_LEFT_LABELS` as `{trade event schedule, my location, filter,
enemy company lv}` from surveyed frames, and this frame's selector reads `Invest`. So
`Filter` is what it says in some other state — plausibly with no mode selected, though that
is a guess and the flyout's `None` option would settle it in one tap. `enemy company lv` in
the same set is a surveyed frame that had the flyout OPEN.

That set is a world_map fingerprint signal, and selecting a mode costs it `filter`. CHECKED,
AND IT IS HARMLESS: the signal needs `min_matches=1` and `trade event schedule` and
`my location` are both still on screen in Invest mode.

## Two reads that agree, rather than one that is relied on

The mode can be had from the SELECTOR'S label (true whether the flyout is open or shut) and,
when open, from WHICH OPTION IS GOLD. They are independent, and on the measured frame both
said `Invest`. The selector is the authority because it answers in both states; the gold
option is the cross-check.

The selector is found STRUCTURALLY, not by its words — it is the white button NEXT TO `My
Location`, on the same row. Its label is the only thing read, because the label IS the state.
"The right-most on the bottom row" was not enough: at 13:08 and 13:10 on 2026-12-17 that was the
white flag of a port beside the cluster, whose tap opened Venice, and then `Go to City`.

NOTE the map does not remember this. World-map state dies with the map (it reopens on the
Port tab), so the mode is expected to need re-selecting every time the map is opened — which
is why this is a condition to CHECK, never a step to perform once.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from loguru import logger

# The cluster lives in the lower-left. Ratios of the frame, not pixels: the game re-bakes its
# camera-cutout offset between sessions and every absolute band eventually mis-reads.
_REGION = dict(x_max=0.45, y_min=0.70)

# Gold measured at 68.7% on the selected option and 0.0% on every other button; white at
# 59.6-75.8% on the three fixtures and 0.0% on the options. Nothing sits between.
_GOLD_MIN = 0.40
_WHITE_MIN = 0.45


@dataclass(frozen=True)
class MapModeCluster:
    """What the bottom-left cluster says the map is drawing."""
    current: Optional[str] = None            # the selector's label — the mode in force
    selector_box: Optional[Tuple] = None     # tap this to OPEN the flyout
    flyout_open: bool = False
    options: Dict[str, Tuple] = field(default_factory=dict)   # label -> box, when open
    selected_option: Optional[str] = None    # the gold one — a cross-check on `current`

    def is_mode(self, name: str) -> bool:
        return (self.current or "").strip().lower() == name.strip().lower()

    def option_box(self, name: str) -> Optional[Tuple]:
        want = name.strip().lower()
        for label, box in self.options.items():
            if label.strip().lower() == want:
                return box
        return None


def _coverage(arr, box) -> Tuple[float, float]:
    """(gold, white) fraction of the pixels in `box`."""
    x1, y1, x2, y2 = box
    p = arr[y1:y2, x1:x2].reshape(-1, 3)
    if p.size == 0:
        return 0.0, 0.0
    gold = float(((p[:, 0] > 200) & (p[:, 1] > 150) & (p[:, 2] < 120)).mean())
    white = float(((p[:, 0] > 215) & (p[:, 1] > 215) & (p[:, 2] > 215)).mean())
    return gold, white


def read_map_mode(frame, elements: Optional[Sequence] = None) -> MapModeCluster:
    """Read the overlay-mode cluster. Never raises; an unreadable frame reads as nothing."""
    try:
        if elements is None:
            from vision.omniparser import parse_fast_cached
            elements = list(parse_fast_cached(frame))
        arr = np.asarray(frame.convert("RGB")).astype(int)
        h, w = arr.shape[:2]

        whites: List[tuple] = []
        golds: List[tuple] = []
        greys: List[tuple] = []
        for e in elements:
            label = (getattr(e, "label", "") or "").strip()
            if not label:
                continue
            try:
                x1, y1 = max(0, int(e.x1)), max(0, int(e.y1))
                x2, y2 = min(w, int(e.x2)), min(h, int(e.y2))
            except (TypeError, ValueError):
                continue              # an element without coordinates blinds nothing
            if x2 <= x1 or y2 <= y1:
                continue
            if x1 > _REGION["x_max"] * w or y1 < _REGION["y_min"] * h:
                continue
            gold, white = _coverage(arr, (x1, y1, x2, y2))
            box = (label, (x1, y1, x2, y2))
            if gold >= _GOLD_MIN:
                golds.append(box)
            elif white >= _WHITE_MIN:
                whites.append(box)
            else:
                greys.append(box)

        # The selector: next to `My Location`, its middle less than a button's width from it. The
        # MIDDLE, because the edges move: a port's icon showing through between the two drew the
        # boxes 12 px into each other, and the run ended there (live 2026-12-26). Without that
        # label, the right-most of the bottom row; `Trade Event Schedule` sits a row above.
        selector = None
        beside = next((b[1] for b in whites if "my location" in b[0].lower()), None)
        if beside:
            x1, y1, x2, y2 = beside
            row = [b for b in whites if y1 < (b[1][1] + b[1][3]) / 2 < y2
                   and x2 < (b[1][0] + b[1][2]) / 2 < x2 + (x2 - x1)]
            selector = min(row, key=lambda b: b[1][0], default=None)
        elif whites:
            lowest = max(b[1][1] for b in whites)
            bottom_row = [b for b in whites if b[1][1] >= lowest - 20]
            selector = max(bottom_row, key=lambda b: b[1][0])

        # THE FLYOUT IS ANCHORED TO THE SELECTOR, not to the frame. A lower-left region alone
        # also catches the map's own labels (`Quelimane`, a `43` pill) and the Android status
        # bar, all of which are grey by these tests and none of which is a mode.
        #
        # The grid opens DIRECTLY ABOVE the selector and is three columns wide, each column
        # the selector's own width — measured here: selector x352-546 (194 wide), grid
        # x352-921 (569 = 2.9 widths). So the span is derived from the selector and survives a
        # re-layout that moves the cluster.
        options = {}
        if selector:
            sx1, sy1, sx2, _ = selector[1]
            pad = (sx2 - sx1) // 4
            left, right = sx1 - pad, sx1 + 3 * (sx2 - sx1) + pad
            for label, box in golds + greys:
                if box[3] <= sy1 + pad and left <= box[0] <= right:
                    options[label] = box
        return MapModeCluster(
            current=selector[0] if selector else None,
            selector_box=selector[1] if selector else None,
            flyout_open=bool(options) and any(g[0] in options for g in golds),
            options=options,
            selected_option=next((g[0] for g in golds if g[0] in options), None),
        )
    except Exception as exc:                  # noqa: BLE001 — a detector must not raise
        logger.debug(f"[map-mode] read failed: {exc}")
        return MapModeCluster()
