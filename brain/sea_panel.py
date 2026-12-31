"""What the overworld right panel says AT SEA: the tab that lists places, and the places.

`vision.region_detectors.overworld_panel` finds the panel; what its parts mean belongs to each world.
At sea the second tab (an anchor) lists the ports and villages near the fleet, each with its distance
below, or `Nearby` for one the fleet is beside. Tapping a `Nearby` row walks straight in (tried live
2026-12-29 beside Svear Village: inside within 5 seconds, with no map and no course).
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, List, Optional, Sequence, Tuple

from memory.places import fold_name

# THE ANCHOR TAB, IN PANEL WIDTHS: across from the left edge, and up from the season row. Not taken
# from `panel.tabs`, which cannot be trusted at sea: with the list lit the parse returns the strip as
# one wide box, and the four "tabs" found are the account bar at the top of the screen.
_TAB_ACROSS = 3 / 8
_TAB_ABOVE_THE_SEASON = 0.57
# The parse reads a row's icon as a letter ('d Visby'); two village names are at most 0.83 alike.
_SAME_NAME = 0.85
_ROW_HALF = 0.15                             # half a row's height, in panel widths


def places_tab(panel) -> Tuple[int, int]:
    x0, x1 = _span(panel)
    return (round(x0 + (x1 - x0) * _TAB_ACROSS),
            round(panel.season_row[1] - (x1 - x0) * _TAB_ABOVE_THE_SEASON))


def lists_places(panel, elements: Sequence[Any]) -> bool:
    """Is the list of places showing? Told by what its rows say, a distance, and not by the lit tab."""
    x0, x1 = _span(panel)
    return any(x0 <= (e.x1 + e.x2) / 2 <= x1 and e.y1 > panel.season_row[1]
               and _text(e).startswith(("approx", "nearby")) for e in elements)


def row_beside(panel, elements: Sequence[Any], place: str) -> Optional[Tuple[int, int]]:
    """Where to tap for `place`, when the list says the fleet is beside it. A row further off is not
    returned: what tapping one does has not been seen."""
    x0, x1 = _span(panel)
    want = fold_name(place)
    if "village" not in want:
        want += " village"
    # A ROW IS A LIST ITEM OF TWO LINES (user, 2026-12-30): the name at the left, `???` if never
    # entered, and BELOW it at the right the distance or `Nearby`. So the two are paired by height
    # and not by x. The parse returns the whole item, or the bare name.
    names = [(e.label or "", round((e.x1 + e.x2) / 2), round((e.y1 + e.y2) / 2)) for e in elements
             if x0 <= (e.x1 + e.x2) / 2 <= x1 and e.y1 > panel.season_row[1]]
    for label, x, y in [*panel.rows, *names]:
        name = fold_name(label).replace("nearby", "").strip()
        if SequenceMatcher(None, name, want).ratio() < _SAME_NAME:
            continue
        if any("nearby" in _text(e) and x0 <= (e.x1 + e.x2) / 2 <= x1
               and -5 <= (e.y1 + e.y2) / 2 - y <= (x1 - x0) * _ROW_HALF for e in elements):
            return x, y
    return None


def ports_listed(panel, elements: Sequence[Any]) -> List[Tuple[str, float]]:
    """The ports the list shows, as the catalogue spells them, with their kilometres in a straight
    line; nearest first. Villages are left out, and so is a row whose name or distance did not read."""
    from brain.sea_distance import all_ports
    x0, x1 = _span(panel)
    inside = [(_text(e), (e.y1 + e.y2) / 2) for e in elements
              if x0 <= (e.x1 + e.x2) / 2 <= x1 and e.y1 > panel.season_row[1]]
    known = {fold_name(p): p for p in all_ports()}
    out = {}
    for label, y in inside:
        km = _kilometres(label)
        if km is None:
            continue
        row = [fold_name(re.sub(r"^\W*\w?\W+", "", t)) for t, at in inside
               if -5 <= y - at <= (x1 - x0) * _ROW_HALF and _kilometres(t) is None]
        if any("village" in name for name in row):
            continue
        score, port = max(((SequenceMatcher(None, name, k).ratio(), p)
                           for name in row for k, p in known.items()), default=(0, None))
        if score >= _SAME_NAME:
            out[port] = km
    return sorted(out.items(), key=lambda r: r[1])


def _kilometres(label: str) -> Optional[float]:
    """'approx 557.skm' is 557.5: the parse reads a 5 as S and a 1 as l."""
    if "nearby" in label:
        return 0.0
    m = re.search(r"approx\W*([\d.,sl]+?)\s*km", label)
    digits = m and m[1].replace("s", "5").replace("l", "1").replace(",", "")
    return float(digits) if digits and re.fullmatch(r"\d+(\.\d+)?", digits) else None


def _span(panel) -> Tuple[int, int]:
    """The panel without the column of gauges on its left, which `box` includes."""
    return (panel.list_region or panel.minimap or panel.season_row)[0], panel.box[2]


def _text(element: Any) -> str:
    return (getattr(element, "label", "") or "").strip().lower()
