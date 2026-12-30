"""What the overworld right panel says AT SEA: the tab that lists places, and the places.

`vision.region_detectors.overworld_panel` finds the panel; what its parts mean belongs to each world.
At sea the second tab (an anchor) lists the ports and villages near the fleet, each with its distance
below, or `Nearby` for one the fleet is beside. Tapping a `Nearby` row walks straight in (tried live
2026-12-29 beside Svear Village: inside within 5 seconds, with no map and no course).
"""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any, Optional, Sequence, Tuple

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


def _span(panel) -> Tuple[int, int]:
    """The panel without the column of gauges on its left, which `box` includes."""
    return (panel.list_region or panel.minimap or panel.season_row)[0], panel.box[2]


def _text(element: Any) -> str:
    return (getattr(element, "label", "") or "").strip().lower()
