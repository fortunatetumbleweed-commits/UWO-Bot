"""The world map's destination rail — the search box and its list, as ONE element.

THE BOX AND THE LIST ARE ONE COMPONENT (user, 2026-09-16): *"the list and box are one
component, they always show together, the list can be empty if everything is filtered out,
but it is still there."*

That sentence removes a whole class of failure. The code used to ask the question twice and
require both answers — `search_box_present(...) and any village row` — so an unlucky parse of
EITHER half denied the whole rail. Both halves have now failed live, in opposite directions:

  * the ROW half, 2026-08-24: a search narrowed to ONE result read as "no list", so the
    caller went hunting for the icon again and toggled the panel shut.
  * the BOX half, 2026-09-16 at Svear: the typed query replaced the field in the parse, so
    the rail read as closed on every tick from the moment the search SUCCEEDED. The mission
    died one leg from the village with 'Svear Village' on screen the whole time.

Worse, the conjunction made an empty filtered list unrepresentable: "there is no rail" and
"the rail is open and nothing matched" both came back False, and they call for opposite
responses. Only the first justifies tapping the icon.

THE ANCHOR IS THE RAIL'S OWN CLOSE-X, not its contents. It is the rail's dismiss control, so
it exists exactly when the rail does and it does not change when you type. Measured across
the Svear, San and Hutu sessions:

    rail closed   (frames 12, 13)                       no icon in the head band at all
    rail open     (15, 16, 17, 319, 322, 323, 330)      an icon at x≈521-523, y≈141-144
    Hutu filtered (321)                                 the same icon, same place

including frames 322 and 323, where `search_box_present` had already gone blind.

WHAT IT IS NOT FOR. The saved-ROUTE list is a different component — no search box, no
close-X, no icon strip, just full-width rows with trash icons and empty '+' slots (San frame
368). This detector correctly says no there, and route goals are served by their own context.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from loguru import logger

# The head band of the rail: the search field on the left, the close-X at its right end.
# FRACTIONS OF THE FRAME, not pixels, so a different capture size does not silently move
# them — the same reason `vision/region_detectors/overworld_panel.py` carries no absolutes.
# Measured on 2400x1080: the X sits at x 521-523, y 141-144, and the field spans x 114-490.
_X_BAND = (0.19, 0.25)        # 456-600 px at 2400 wide
_HEAD_Y = (0.10, 0.18)        # 108-194 px at 1080 tall
_FIELD_X = (0.04, 0.25)       #  96-600 px — the field, left of the X


# The bar itself, measured from the X: it runs from about 410 px to 35 px left of it, 56 px tall.
_BAR = (390, 50)
_BAR_HALF = 20
_BAR_DARK, _BAR_SHARE = 45, 0.5      # 0.76-0.96 on nine recorded lists, 0.10 on the misread map
# IT IS SEE-THROUGH, and over Iceland's snow not dark at all (live 2026-12-17): it shows the map at
# 0.40-0.43 of its brightness. So its top edge is looked at too: just above the bar against just in it.
_ABOVE, _INSIDE, _BAR_DIMS = (-40, -33), (-24, -17), 0.6
_X_FROM_SEARCH = 219          # the X, right of the middle of the word in the empty box

_MY_LOCATION_X = 35           # its left edge with the phone in the landscape this was measured in


def left_margin_shift(elements: Optional[Sequence]) -> int:
    """How far right of the measured positions the map's left-hand controls are drawn.

    THE PHONE HAS TWO LANDSCAPES, and the camera's margin moves from one side to the other with
    them. Read from `My Location`, which is always on the map: over 1,930 recorded maps its left
    edge is at 32-37 in one and at 153-154 in the other. Live 2026-12-12 the port list was open
    and read as closed, because its X was at 640 and was looked for at 456-600.
    """
    for e in elements or ():
        if "my location" in (getattr(e, "label", "") or "").lower():
            shift = int(getattr(e, "x1", _MY_LOCATION_X)) - _MY_LOCATION_X
            return shift if 60 <= shift <= 200 else 0
    return 0


def _the_bar_is_there(frame, x, y) -> bool:
    """Is the strip left of the X at (x, y) the search bar: near-black, or much darker than the map
    right above it? True when there are no pixels to ask: then the parse is all there is to go by."""
    if not hasattr(frame, "crop"):
        return True
    import numpy as np
    k = frame.width / 2400

    def strip(top, bottom):
        return np.asarray(frame.convert("RGB").crop(
            (round(x - _BAR[0] * k), round(y + top * k),
             round(x - _BAR[1] * k), round(y + bottom * k)))).max(axis=2)
    bar = strip(-_BAR_HALF, _BAR_HALF)
    if not bar.size:
        return False
    if float((bar < _BAR_DARK).mean()) >= _BAR_SHARE:
        return True
    above, inside = np.median(strip(*_ABOVE), axis=0), np.median(strip(*_INSIDE), axis=0)
    return float((inside < _BAR_DIMS * above).mean()) >= 0.8


@dataclass(frozen=True)
class DestinationRail:
    """The rail, found. `field` is whatever the parse gave for the search box — the box, the
    word 'Search', or the query typed into it, all of which are the same control."""
    close_x: tuple            # (cx, cy) of the rail's dismiss control
    field: Optional[object]   # the search field element, when the parse returned one

    @property
    def typed_query(self) -> str:
        """What is in the box, or '' — a query means the list is FILTERED, never absent."""
        label = (getattr(self.field, "label", "") or "").strip()
        return "" if label.lower() in ("", "search", "icon") else label


def detect_destination_rail(frame, elements: Optional[Sequence] = None
                            ) -> Optional[DestinationRail]:
    """The rail, or None when it is not on screen. Never raises."""
    try:
        if elements is None:
            from vision.omniparser import parse_fast_cached
            elements = list(parse_fast_cached(frame))
        # THE FRAME'S OWN SIZE WHEN IT HAS ONE, the declared screen otherwise. Callers that
        # already hold parsed elements sometimes pass a bare stand-in for the frame, and
        # going blind because the picture was not handed over would be the wrong failure —
        # the windows below are fractions of a screen this project pins at one resolution.
        from config.settings import SCREEN_HEIGHT, SCREEN_WIDTH
        w = getattr(frame, "width", None) or SCREEN_WIDTH
        h = getattr(frame, "height", None) or SCREEN_HEIGHT
        shift = left_margin_shift(elements)
        x_lo, x_hi = _X_BAND[0] * w + shift, _X_BAND[1] * w + shift
        y_lo, y_hi = _HEAD_Y[0] * h, _HEAD_Y[1] * h

        # ONE ELEMENT WITHOUT COORDINATES MUST NOT BLIND THE WHOLE DETECTOR. Reading `e.cx`
        # straight off would raise on the first such element and the guard below would turn
        # that into "no rail" — a detector that goes blind on a malformed neighbour is worse
        # than one that skips it.
        def _at(e, xs, ys):
            cx, cy = getattr(e, "cx", None), getattr(e, "cy", None)
            return (cx is not None and cy is not None
                    and xs[0] < cx < xs[1] and ys[0] < cy < ys[1])

        close = next((e for e in elements
                      if _at(e, (x_lo, x_hi), (y_lo, y_hi))
                      and (getattr(e, "element_type", "") or "") == "icon"), None)
        f_lo, f_hi = _FIELD_X[0] * w + shift, _FIELD_X[1] * w + shift
        if close is not None:
            f_hi = min(f_hi, close.cx)            # the field ends where its X begins
        field = next((e for e in elements
                      if _at(e, (f_lo, f_hi), (y_lo, y_hi))
                      and (getattr(e, "element_type", "") or "") != "icon"), None)

        # THE HEAD IS THE FIELD AND ITS DISMISS CONTROL, SIDE BY SIDE. Neither alone will do,
        # and this is NOT the old conjunction returning: that one demanded the field be a
        # WIDE BOX and the rows be several, which is why an unlucky parse of either half
        # denied the rail. Here both halves are only asked to EXIST somewhere in the head
        # band, which is what "the box and the list always show together" means.
        #
        # The X alone is not enough because the map's port PINS are icons too and land in the
        # same band — measured 2026-09-01, when two of them classified a bare map as a list
        # and the bot typed 'Barc' into the map twice. The field alone is not enough because
        # a query in the box parses as bare text that nothing distinguishes from a label.
        #
        # `Search` IS THE EMPTY BOX'S OWN WORD, and nothing else on the map says it, so it stands for
        # both when the X was not parsed: that one lay over the coast beside Edinburgh, and the open
        # list was opened six times over (live 2026-12-17).
        if close is None:              # and then the bar has to be seen in the picture
            field = None if not hasattr(frame, "crop") else next((e for e in elements if _at(e, (f_lo, f_hi), (y_lo, y_hi))
                          and (getattr(e, "label", "") or "").strip().lower() == "search"), None)
        if field is None:
            return None
        at = (close.cx, close.cy) if close is not None else (
            round(field.cx + _X_FROM_SEARCH * w / 2400), field.cy)
        # AND THE FIELD IS A SOLID BAR, almost black, running up to the X. A map label and a port
        # marker can stand anywhere, these two places included: live 2026-12-16, with the map
        # centred on Benghazi, Cagliari's marker was the X and `Tunis` the field, and the run ended
        # on it.
        if not _the_bar_is_there(frame, *at):
            return None
        return DestinationRail(close_x=at, field=field)
    except Exception as exc:                      # noqa: BLE001 — a detector must not raise
        logger.debug(f"[rail] destination-rail check failed: {exc}")
        return None
