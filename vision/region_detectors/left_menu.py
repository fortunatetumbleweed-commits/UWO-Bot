# vision/region_detectors/left_menu.py
#
# Left-side vertical menu detector for chromed scenes.  Slice 2.
#
# Every chromed scene (building, sub_menu) has a vertical column of
# tappable menu items on the left side of the screen:
#
#   Inn:        Hire | Party | Recruit Crew | Employee | Manage Mate
#   Item Shop:  Gear | Tool | Black Market | Sell
#   Cathedral:  Pray | Donate
#   Harbor:     Supply | Repair | Recruit Crew | Departure
#   Bank:       Deposit/Withdrawal | Savings Account | Insurance
#
# This detector replaces the ad-hoc `_collect_menu_candidates` clustering
# in actions/explore_actions.py — it produces the same shape of result
# but reads directly from OmniParser elements (no dependency on the
# inventory/tagged-element pipeline).
#
# Output: LeftMenuRegion with a list of MenuItem entries — each item
# has its label, bbox, and a `locked` flag (set when an 'Unavailable'
# indicator sits in the same column).  Selected-state detection is
# best-effort: highlighted items appear as text-typed elements just
# like unselected ones (the highlight is a left-edge glow that
# OmniParser doesn't classify separately).

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from vision.omniparser import DetectedElement
from vision.scene_model import LeftMenuRegion


# ── Region constants (normalised) ─────────────────────────────────────────


# Outer zone for menu candidates.  Menu items sit at roughly:
#   cx ∈ [150, 280] on a 2400-wide frame  (~6-12% from left)
#   cy ∈ [110, 950] on a 1080-tall frame  (below title chrome, above
#                                          bottom Language Effect chrome)
# We use a slightly more generous zone here and rely on clustering to
# pick the actual menu column.
_ZONE_CX_NORM = 350.0 / 2400.0     # cx < ~14% width
_ZONE_CY_MIN_NORM = 110.0 / 1080.0   # cy > ~10% height (below title)
_ZONE_CY_MAX_NORM = 950.0 / 1080.0   # cy < ~88% height (above bottom chrome)

# Column-clustering tolerance: items in the same column have cx within
# ±80 px of the cluster mean (on a 2400-wide frame).
_CLUSTER_TOLERANCE_X_NORM = 80.0 / 2400.0

# Minimum cluster size to be considered a menu (e.g. Cathedral has 2 items,
# Inn has 5; an isolated label is probably not a menu).
_MIN_CLUSTER_SIZE = 2

# Menu items are narrow text rows, all in the same layout. The bottom-left
# reward / info widgets (e.g. the market's Trade Points / Trade Info / Language
# Effect boxes) are a DIFFERENT layout — full-panel-width filled boxes — and are
# NOT menu items. A cluster whose typical member is that wide is a reward/info
# group, not the menu, so it's deprioritised when picking the menu column.
# (Origin 2026-08-06: on the market trading view these boxes outnumbered the
# real Purchase/Sell menu and were wrongly returned as the menu.)
_REWARD_BOX_WIDTH_NORM = 260.0 / 2400.0

# ── Identity by association ──────────────────────────────────────────────────
# What a cluster SAYS is stable; how OmniParser boxes it is not.
#
# Reward / status widgets name themselves, and they live in the centre panel of screens that
# have one (the Village Info page carries "Achievement Reward" and "Weekly Reward" boxes).
_REWARD_WORDS = ("reward", "achievement", "weekly", "discoveries", "village status",
                 "status effect", "effect details", "amity effect")

# Left-menu commands, across the screens the bot works: village, market, and other chromed
# buildings. A cluster naming several of these IS the menu — no measurement required.
# `Trade Points` and `Trade Info` are NOT among them: they are the market's widget boxes. Listed
# here they tied 2-2 with `Purchase` and `Sell` and won by being three boxes to two, so the run had
# no Purchase tab and stopped (live 2026-12-14, Benghazi, with Myrrh the last material to buy).
_MENU_WORDS = ("explore", "gifting", "loot", "recruit crew", "barter",
               "purchase", "sell",
               "harbor", "harbour", "market", "shipyard", "bank", "inn",
               "cathedral", "bureau", "item shop", "union", "palace",
               "fortune teller", "base", "notice", "quest", "supply")


def _says_any(label: str, words) -> bool:
    low = (label or "").strip().lower()
    return any(w in low for w in words)



# Lock-indicator search tolerance.  A label is "locked" when an
# 'Unavailable' / 'Locked' element is within this Y radius AND within
# this X radius of the menu item's centre.
_LOCK_INDICATOR_Y_TOL_NORM = 50.0 / 1080.0
_LOCK_INDICATOR_X_TOL_NORM = 150.0 / 2400.0

# Strings on UI labels that indicate the adjacent menu item is locked.
_LOCK_KEYWORDS = (
    "unavailable", "locked", "requires", "not available",
)


# ── MenuItem ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class MenuItem:
    """One vertical menu entry — label, position, optional locked flag."""
    label:    str
    bbox:     Tuple[int, int, int, int]
    cx:       int
    cy:       int
    is_locked:   bool = False
    is_selected: bool = False        # best-effort; often unreliable


# ── Detector ──────────────────────────────────────────────────────────────


def detect_left_menu(
    elements:     List[DetectedElement],
    frame_width:  int,
    frame_height: int,
    frame=None,
) -> Optional[LeftMenuRegion]:
    """Detect the vertical left menu in a chromed scene.

    Returns None when no candidates are present at all (likely an
    overworld scene or empty frame).  Returns a LeftMenuRegion with
    `items=[]` when candidates exist but none cluster into a real
    menu column (e.g. only chrome elements in the zone).
    """
    candidates = _collect_candidates(elements, frame_width, frame_height, frame)
    if not candidates:
        return None

    cluster = _largest_left_column(candidates, frame_width, nested=frame is not None)
    if not cluster or len(cluster) < _MIN_CLUSTER_SIZE:
        return LeftMenuRegion(items=[])

    cluster.sort(key=lambda e: e.cy)

    lock_indicators = _find_lock_indicators(elements, frame_width, frame_height, frame)

    items: List[dict] = []
    for el in cluster:
        locked = _is_locked(el, lock_indicators, frame_width, frame_height)
        items.append({
            "label":       el.label.strip(),
            "bbox":        (el.x1, el.y1, el.x2, el.y2),
            "cx":          el.cx,
            "cy":          el.cy,
            "is_locked":   locked,
            "is_selected": False,
        })

    # Selected item = the one whose label matches the SCREEN TITLE. Game rule:
    # selecting a menu item highlights it (golden background) AND sets the
    # top-left title to its label (e.g. 'Purchase'). The title is a reliable
    # OCR signal, so we use it as the primary selection cue (the golden
    # highlight is the visual corroboration). Origin 2026-08-06.
    title = _find_screen_title(elements, frame_width, frame_height)
    if title:
        best_i, best_r = None, 0.0
        for i, it in enumerate(items):
            r = _title_ratio(it["label"], title)
            if r > best_r:
                best_i, best_r = i, r
        if best_i is not None and best_r >= 0.8:
            items[best_i]["is_selected"] = True

    return LeftMenuRegion(items=items)


def _norm_label(s: str) -> str:
    return " ".join((s or "").strip().lower().split())


def _title_ratio(label: str, title: str) -> float:
    """Similarity of a menu label to the screen title (1.0 = clear match)."""
    from difflib import SequenceMatcher
    a, b = _norm_label(label), _norm_label(title)
    if not a or not b:
        return 0.0
    if a == b or a in b or b in a:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _find_screen_title(
    elements: List[DetectedElement], frame_width: int, frame_height: int,
) -> str:
    """The screen title: the top-most text/button in the top-left corner, ABOVE
    the menu zone (e.g. the '‹ Purchase' header). Empty string if none."""
    cx_max = 0.30 * frame_width
    cy_max = _ZONE_CY_MIN_NORM * frame_height   # above the menu candidate zone
    cands = [
        e for e in elements
        if e.element_type in ("text", "button")
        and (e.label or "").strip()
        and any(c.isalpha() for c in e.label)
        and e.cx < cx_max and e.cy < cy_max
    ]
    if not cands:
        return ""
    cands.sort(key=lambda e: (e.cy, e.cx))   # top-most, then left-most
    return cands[0].label.strip()


# ── Implementation helpers ────────────────────────────────────────────────


def _collect_candidates(
    elements:     List[DetectedElement],
    frame_width:  int,
    frame_height: int,
    frame=None,
) -> List[DetectedElement]:
    """Filter OmniParser elements down to plausible menu-item candidates.

    Filters:
      - text or button element type (menu items are clickable text).
      - label has ≥ 2 chars AND contains at least one letter (excludes
        bare numerics like '20' which are usually currency / counts).
      - label is ≤ 30 chars (menu labels are short).
      - cx within the left zone (cx < ~14% width).
      - cy below title chrome and above bottom Language-Effect strip.
    """
    cx_max = _ZONE_CX_NORM * frame_width
    cy_min = _ZONE_CY_MIN_NORM * frame_height
    cy_max = _ZONE_CY_MAX_NORM * frame_height
    boxes = opaque_boxes(frame) if frame is not None else []

    out: List[DetectedElement] = []
    for el in elements:
        if el.element_type not in ("text", "button"):
            continue
        # A LABEL PAINTED ON A SOLID BOX IS ANOTHER REGION'S. The menu sits on the see-through
        # layer over the scene; see `opaque_boxes`.
        if any(x1 <= el.cx <= x2 and y1 <= el.cy <= y2 for x1, y1, x2, y2 in boxes):
            continue
        label = (el.label or "").strip()
        # A ROW THAT NAMES A REWARD IS NEVER A MENU COMMAND. Rejecting these here — per
        # ELEMENT — rather than condemning a whole cluster keeps a reward box that happens
        # to share the menu's left edge from taking the menu down with it.
        if _says_any(label, _REWARD_WORDS):
            continue
        if not (2 <= len(label) <= 30):
            continue
        if not any(c.isalpha() for c in label):
            continue
        if el.cx > cx_max:
            continue
        if not (cy_min <= el.cy <= cy_max):
            continue
        # Reject label tokens that are clearly lock indicators — they
        # belong in lock_indicators, not items. A RED RIBBON is one of those however it is
        # worded: `Cannot Exchange` listed itself as a sixth menu item at Svear because it
        # matched no keyword (see `_is_red_ribbon`).
        if label.lower() in _LOCK_KEYWORDS or _is_red_ribbon(el, frame):
            continue
        out.append(el)
    return out


# THE LEFT COLUMN HOLDS TWO REGIONS, AND THE BACKGROUND TELLS THEM APART (user, 2026-12-14).
# The menu is drawn on a darkened, SEE-THROUGH layer over the scene; the market's widgets
# (Trade Points, Trade Info, Language Effect) are SOLID boxes. Measured: the widget fill is the
# same two colours, (216,206,196) and (235,230,225), at Benghazi and at London — a median pixel
# difference of 0 — while the menu's background changed with the market picture behind it.
# Font size was no help: the lit menu item is drawn larger than the others.
_OPAQUE_STRIP_NORM = 0.20          # the left column searched for boxes
_OPAQUE_MIN_LUMA = 90              # the fills are ~210-230, ~110 under a dialog's dim;
                                   # the menu's see-through layer is ~10-60
_OPAQUE_MAX_SAT = 30               # and neutral; the lit item's gold sweep is not
_OPAQUE_FLAT_STEP = 3              # a painted fill: each pixel equals its neighbours
_OPAQUE_MIN_W_NORM = 0.06          # wider than a glyph...
_OPAQUE_MIN_H_NORM = 0.025         # ...taller than a stroke...
_OPAQUE_MIN_AREA_NORM = 0.0015     # ...and big enough to be a box (a title strip joins its
                                   # body in an L, so fill ratio is no test; pixel count is)


def opaque_boxes(frame) -> List[Tuple[int, int, int, int]]:
    """(x1, y1, x2, y2) of every SOLID box in the left column of `frame`: flat, light, neutral
    paint. Not a menu: the menu has no paint of its own, the scene shows through it.

    On the market these are the four widgets. Over 400 recorded frames, those that turned up
    anything above y=550 found popup tabs, speech bubbles, the search box and the loading
    screen's panels, and never a menu row.
    """
    try:
        import numpy as np
        from scipy import ndimage
        a = np.asarray(frame.convert("RGB")).astype(int)
        H, W, _ = a.shape
        a = a[:, :int(W * _OPAQUE_STRIP_NORM)]
        luma, sat = a.mean(2), a.max(2) - a.min(2)
        flat = np.zeros(luma.shape, bool)
        flat[:-1, :-1] = ((np.abs(a[:-1, :-1] - a[1:, :-1]).max(2) <= _OPAQUE_FLAT_STEP)
                          & (np.abs(a[:-1, :-1] - a[:-1, 1:]).max(2) <= _OPAQUE_FLAT_STEP))
        lab, n = ndimage.label(flat & (luma >= _OPAQUE_MIN_LUMA) & (sat <= _OPAQUE_MAX_SAT))
        sizes = ndimage.sum_labels(np.ones_like(lab), lab, range(1, n + 1))
        out = []
        for i, sl in enumerate(ndimage.find_objects(lab)):
            ys, xs = sl
            if (xs.stop - xs.start >= _OPAQUE_MIN_W_NORM * W
                    and ys.stop - ys.start >= _OPAQUE_MIN_H_NORM * H
                    and sizes[i] >= _OPAQUE_MIN_AREA_NORM * W * H):
                out.append((xs.start, ys.start, xs.stop, ys.stop))
        return out
    except Exception:                                  # noqa: BLE001 — no pixels, no boxes
        return []


_STAR_REACH = 30                   # px left of a row's box that its star can lie in
_STAR_MAX_HEIGHT = 0.65            # of the tallest letter's: the star is 12px, an "I" 23-25


def text_after_the_star(frame, bbox) -> str:
    """The row's words read again with its star cut off, or "" when no star stands before them.

    EVERY ROW BEGINS WITH A STAR, and EasyOCR's English alphabet has none, so a star taken into
    the box comes back as a letter: `AInvest`, live at Makassar 2026-12-26, where a row still
    drawn pressed had grown towards its star. The star is told from a letter by its size: half as
    tall as the capital next to it.
    """
    import numpy as np
    from scipy import ndimage
    from vision.ocr import read_text
    x1, y1, x2, y2 = bbox
    left, top = max(0, x1 - _STAR_REACH), max(0, y1 - 4)
    crop = frame.crop((left, top, min(frame.width, x2 + 5), min(frame.height, y2 + 4)))
    lab, _ = ndimage.label(np.asarray(crop.convert("L")) > 130, np.ones((3, 3)))
    marks = sorted((xs.start, xs.stop, ys.stop - ys.start) for ys, xs in ndimage.find_objects(lab)
                   if (xs.stop - xs.start) * (ys.stop - ys.start) >= 40)
    if len(marks) < 2 or marks[0][2] > _STAR_MAX_HEIGHT * max(m[2] for m in marks):
        return ""
    return read_text(crop.crop((marks[0][1] + 1, 0, crop.width, crop.height)))


def _largest_left_column(
    candidates: List[DetectedElement],
    frame_width: int,
    nested: bool = False,
) -> Optional[List[DetectedElement]]:
    """Cluster candidates by their LEFT EDGE and return the largest cluster.

    The largest cluster (most members) is the menu column.  Ties broken
    by mean left edge (leftmost wins).

    Clustering by CENTRE splits a real menu whenever OmniParser boxes its rows
    inconsistently, which it does routinely. Measured on the Market greeting page
    (2026-08-23):

        Purchase   x1=0   width=354   cx=177     <- full-row box
        Sell       x1=31  width=68    cx=65      <- tight box around the word

    Same menu, two conventions: the centres are 112px apart, past the 80px tolerance, so the
    two items landed in different clusters and the detector returned a single-item column —
    reporting NO MENU on a screen whose menu is a clean, evenly spaced column. Menu rows are
    LEFT-ALIGNED, so their left edges agree (0 vs 31) whatever the box width.
    """
    if not candidates:
        return None

    tolerance_x = _CLUSTER_TOLERANCE_X_NORM * frame_width
    candidates = sorted(candidates, key=lambda e: e.x1)

    clusters: List[List[DetectedElement]] = []
    for el in candidates:
        for c in clusters:
            mean_x1 = sum(x.x1 for x in c) / len(c)
            if abs(el.x1 - mean_x1) <= tolerance_x:
                c.append(el)
                break
        else:
            clusters.append([el])

    # ONE ROW BOXED INSIDE ITS NEIGHBOUR'S SPAN IS THE SAME COLUMN — once the solid boxes are
    # out. Live 2026-12-14 at Benghazi: `Purchase` boxed tight at x 148-300, `Sell` across 0-418,
    # two columns of one; only the widgets had kept Purchase company. Without the pixels the
    # widgets are still candidates and would nest the same way, so this waits for `nested`.
    # NEIGHBOUR: full-row boxes tile the column, so the next row's centre is within the taller
    # box's height (Purchase to Sell 120px, Sell 134 tall). Hutu's place sign, inside Barter's
    # span but 157px below a 133px row, is not a row.
    # Whole columns merge, after the left-edge grouping: joining row by row made the result
    # depend on the order the rows came in (the Bureau's Event went with Invest, Manage Mark not).
    # TWO MENU COMMANDS REACH FURTHER. Live 2026-12-18 at Las Palmas, the Purchase page: the lit
    # `Purchase` row was boxed with its glow, x 0-449 y 109-213 (104 tall), and `Sell` tight at
    # 149-215, 114px below — past the 104, so neither column had a second row and the market had
    # no menu. Geometry cannot settle it: Sell's gap is 0.42 of Purchase's height, the Hutu
    # sign's 0.43 of Barter's. What differs is what they SAY: Hutu is no command.
    def _within(a, b):
        reach = max(a.y2 - a.y1, b.y2 - b.y1)
        if _says_any(a.label, _MENU_WORDS) and _says_any(b.label, _MENU_WORDS):
            reach *= 1.5
        return (b.x1 <= a.x1 and a.x2 <= b.x2 and abs(a.cy - b.cy) <= reach)

    merged = nested
    while merged:
        merged = False
        for i, c in enumerate(clusters):
            other = next((d for d in clusters[i + 1:]
                          if any(_within(p, q) or _within(q, p) for p in c for q in d)), None)
            if other is not None:
                c.extend(other)
                clusters.remove(other)
                merged = True
                break

    # Pick the MENU column: a cluster of narrow text rows, not the wide
    # reward/info boxes. Deprioritise reward-box clusters (typical member spans
    # the full panel), then prefer more members, then leftmost. This keeps the
    # real menu even when the reward widgets outnumber it.
    box_w = _REWARD_BOX_WIDTH_NORM * frame_width

    def _menu_word_hits(c: List[DetectedElement]) -> int:
        """How many members are known menu commands — the positive signal."""
        return sum(1 for e in c if _says_any(e.label, _MENU_WORDS))

    # IDENTIFY BY ASSOCIATION, NOT BY DIMENSION (user, 2026-08-24).
    # Prefer the cluster that NAMES MENU COMMANDS; reject the one that names rewards; only
    # then fall back to size and position. Sizes are the wrong evidence here: OmniParser
    # boxes the same rows differently between captures, and the old "median member is
    # full-width → reward box" test flipped on that alone. At San Village on 2026-08-24 the
    # menu came back as three full-row boxes plus two tight ones, the median width went
    # 121 → 367 past a 260px threshold, and Explore/Gifting/Loot/Recruit Crew/Barter were
    # discarded as a reward widget — the barter was abandoned with the fleet standing there.
    # What the rows SAY did not change between those captures, and never does.
    clusters.sort(key=lambda c: (-_menu_word_hits(c), -len(c),
                                 sum(x.cx for x in c) / len(c)))
    return _with_the_rows_on_its_pitch(clusters[0], candidates)


def _with_the_rows_on_its_pitch(column: List[DetectedElement],
                                candidates: List[DetectedElement]) -> List[DetectedElement]:
    """`column`, plus any row one step above or below it: a menu is EVENLY SPACED.

    The left edge splits one menu in two when some rows are boxed whole and others around the
    word. Live 2026-12-14 at Svear: Explore, Gifting and Loot at x1=0, `Recruit Crew` and
    `Barter` at 149, all 115px apart. Barter was left out, its red `Cannot Exchange` ribbon went
    unread, and a mission whose bartering was complete stopped as if it could not begin.
    """
    if len(column) < 2:
        return column
    column = sorted(column, key=lambda e: e.cy)
    pitch = min(b.cy - a.cy for a, b in zip(column, column[1:]))
    if pitch <= 0:
        return column
    left, right = min(e.x1 for e in column), max(e.x2 for e in column)
    rest = [e for e in candidates if e not in column and e.x1 < right and e.x2 > left]
    for step in (-pitch, pitch):
        while True:
            end = (column[0] if step < 0 else column[-1]).cy + step
            row = next((e for e in rest if abs(e.cy - end) <= 0.2 * pitch), None)
            if row is None:
                break
            rest.remove(row)
            column = sorted(column + [row], key=lambda e: e.cy)
    return column


# A RED RIBBON IS THE GAME'S "YOU CANNOT" AND IT IS A STYLE, NOT A SENTENCE (user,
# 2026-09-04). The words vary — `Unavailable`, `Cannot Exchange`, and whatever the next screen
# says — so a keyword list is always one wording behind. Live 2026-09-04 at Svear: the day's
# barter rounds were spent and the menu carried a red `Cannot Exchange` ribbon, which matched
# none of `_LOCK_KEYWORDS`. It became a SIXTH MENU ITEM instead of marking Barter, `is_locked`
# stayed False, and `_open_barter_panel` — whose whole job in that branch is "NOT A FAILURE,
# the game is saying the day's barters are used up" — tapped anyway, twice.
#
# Measured on frame_0344 of trace_barter_cmd_2026-09-04T10-33-18:
#
#     'Cannot Exchange' ribbon   median R=244 G= 34 B= 69   red 5762/7676 px  (75%)
#     'Barter' label             median R= 66 G= 66 B= 68   red  301/3392  ( 9%)
#     'Recruit Crew', 'Loot'                                red    0       ( 0%)
#
# So the ribbon is read off its FILL, which no wording can slip past.
#
# THE RIBBON IS CRIMSON, A SUNSET IS ORANGE (2026-12-14). The menu is see-through, so the
# scene behind it shows: at Berber an orange sky put Explore and Gifting at 77% and 65% "red"
# and both were dropped as ribbons. Brightness cannot separate them — the ribbon is painted
# over the scrim at R=244, but a dialog's dim brings it down to R=123, below the sky's 137.
# The HUE does: the ribbon's blue sits above its green, the sky's green far above its blue.
#
#     'Cannot Exchange' / 'Unavailable'   median (244,34,69), dimmed (123,17,35)   crimson 62-81%
#     Berber's sky behind Explore         median (114,45,1)                        crimson  0%
_RIBBON_RED_FRACTION = 0.40


def _is_red_ribbon(el, frame) -> bool:
    """True when this element is a solid red badge rather than a menu label."""
    if frame is None:
        return False
    try:
        import numpy as np
        a = np.asarray(frame.convert("RGB")).astype(float)
        sub = a[max(el.y1, 0):el.y2, max(el.x1, 0):el.x2]
        if sub.size == 0:
            return False
        R, G, B = sub[:, :, 0], sub[:, :, 1], sub[:, :, 2]
        red = ((R > G + 55) & (R > B + 55) & (R > 90) & (B >= G)).sum()
        return bool(red / max(R.size, 1) >= _RIBBON_RED_FRACTION)
    except Exception:                                  # noqa: BLE001 — no pixels is not a ribbon
        return False


def _find_lock_indicators(
    elements:     List[DetectedElement],
    frame_width:  int,
    frame_height: int,
    frame=None,
) -> List[Tuple[int, int]]:
    """Return the (cx, cy) of every lock-indicator element on the frame.

    A lock indicator is a text element whose label contains one of
    `_LOCK_KEYWORDS`.  We scan the WHOLE frame (not just the menu zone)
    because the Unavailable badge may overlap the menu region slightly
    off-axis.
    """
    out: List[Tuple[int, int]] = []
    for el in elements:
        if el.element_type not in ("text", "button"):
            continue
        label = (el.label or "").lower()
        if any(kw in label for kw in _LOCK_KEYWORDS) or _is_red_ribbon(el, frame):
            out.append((el.cx, el.cy))
    return out


def _is_locked(
    item:        DetectedElement,
    indicators:  List[Tuple[int, int]],
    frame_width: int,
    frame_height: int,
) -> bool:
    """An item is locked if a lock indicator is in its same UI cluster.

    'Same cluster' means within ±50 px Y and ±150 px X (on a 2400×1080
    frame).  The X bound prevents right-panel Unavailable badges (e.g.
    Inn's empty Hire panel) from incorrectly locking left-strip items
    in the same Y band.
    """
    y_tol = _LOCK_INDICATOR_Y_TOL_NORM * frame_height
    x_tol = _LOCK_INDICATOR_X_TOL_NORM * frame_width
    for ix, iy in indicators:
        if abs(item.cy - iy) <= y_tol and abs(item.cx - ix) <= x_tol:
            return True
    return False
