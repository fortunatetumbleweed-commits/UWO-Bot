"""How far is it from one port to another BY SEA, and how many days is that?

Live 2026-12-13 the investment run sailed from Baghdad to Beirut because they are 477 px apart on
the map. The voyage was 42 days round Africa on 13 days of supplies, and the user had to put in at
Karibib. Nothing on the map or in the departure notice says how long a voyage is, so it is worked
out here, from a chart of the game's own water.

THE CHART (`memory/knowledge/world_map/sea.png`, white is water) was made from the game's world map,
zoomed out one step and joined from 56 views, each placed by the ports it shows. One cell is 4 px of
that map. The straits that port icons cover were opened by hand. THE CANALS ARE CLOSED in it, Suez to
Port Said and Panama to Portobelo: `Go to City` does not use them,
and crossing one is a stop of its own (`brain.canals`).

The days are an upper bound: 3.5 a hundred cells is the slowest of the nine voyages it was checked
against (Baghdad to Beirut itself); most came in near 2.

THE SEA GOES ON SOUTH OF CAPE HORN. The picture stops at Ushuaia's row, with Tierra del Fuego touching
its bottom edge, so no voyage could round the Horn and Ushuaia to Lima came out 63 days; the game's
route planner made it 8 (2026-12-17). Rows of open sea are added below.

WATERS THIS FLEET CANNOT SAIL are closed (`closed_waters.json`), each with what the game showed. A
mission for a fleet refitted for ice says so itself, with `ice_open()`; nothing else sails there.
"""
from __future__ import annotations

import json
import math
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

_DIR = Path(__file__).resolve().parents[1] / "memory" / "knowledge" / "world_map"
_PX = 0.695                    # px of the zoomed-out map for each unit of the port catalogue
_CELL = 4
_ICON = 32                     # the chart's first row is 60 px above y=0; a port's plate is 28 below it
DAYS_PER_CELL = 0.035
_NEAR_WATER = 25               # cells; a place further inland than this is one the chart cannot place
_SOUTH_OF_THE_HORN = 20        # rows of open sea below the picture
_ICE = ("the Northwest Passage",)      # the closed areas a fleet refitted for ice may sail
_ice_is_open = False


@lru_cache(maxsize=1)
def _closed() -> dict:
    path = _DIR / "closed_waters.json"
    return json.loads(path.read_text()) if path.exists() else {}


@lru_cache(maxsize=1)
def _chart() -> np.ndarray:
    from PIL import Image
    sea = np.asarray(Image.open(_DIR / "sea.png").convert("L")) > 127
    sea = np.vstack([sea, np.ones((_SOUTH_OF_THE_HORN, sea.shape[1]), bool)])
    for area in _closed().get("areas", ()):
        if _ice_is_open and area["name"] in _ICE:
            continue
        (r0, r1), (c0, c1) = area["rows"], area["cols"]
        sea[r0:r1, c0:c1] = False
    # RIVERS ARE TOO NARROW FOR THE PICTURE. Without the Nile, Nubia Village was placed on the Red Sea
    # and reached through the Suez canal (2026-12-29).
    from skimage.draw import line
    for river in json.loads((_DIR / "rivers.json").read_text())["rivers"]:
        for (r0, c0), (r1, c1) in zip(river["cells"], river["cells"][1:]):
            sea[line(r0, c0, r1, c1)] = True
    return sea


@contextmanager
def ice_open(is_open: bool = True):
    """The chart with the ice waters open, for one mission whose fleet was refitted for them. Outside
    the block they are closed as before; every distance kept is dropped on the way in and out."""
    global _ice_is_open
    if _ice_is_open == is_open:             # inside another such block: nothing changes
        yield
        return
    before, _ice_is_open = _ice_is_open, is_open
    _forget_the_distances()
    try:
        yield
    finally:
        _ice_is_open = before
        _forget_the_distances()


def _forget_the_distances() -> None:
    from brain.canals import crossing
    from brain.route_stops import days_kept_at
    for kept in (_chart, _nearest_water, _cells_from, sailing_days, crossing, days_kept_at):
        kept.cache_clear()


def is_closed(name: Optional[str]) -> bool:
    """Has the game shown this port's waters closed to the fleet?"""
    from memory.places import fold_name
    return bool(name) and fold_name(name) in {fold_name(p) for p in _closed().get("ports", {})}


def world_width() -> float:
    """How far east the catalogue goes before it is back where it started."""
    return _chart().shape[1] * _CELL / _PX


# Where the sea HUD's latitude and longitude fall on the catalogue: east linear in the longitude,
# south linear in the MERCATOR latitude. Fitted 2026-12-17 to thirteen ports at their real
# positions, Bergen to Ushuaia and Ohlone to Nagasaki, every one within 36 units. The straight
# line in `actions/latlon_localize.py`, fitted round the Mediterranean, put the fleet 275 units
# south of Ohlone while it was 13 km out of it.
_EAST = (4661.2, 27.820)
_SOUTH = (2941.2, -1610.9)


def from_latlon(lat: float, lon: float) -> Tuple[float, float]:
    """The catalogue position of a latitude and longitude as the sea HUD shows them."""
    merc = math.log(math.tan(math.pi / 4 + math.radians(max(-85.0, min(85.0, lat))) / 2))
    return _EAST[0] + _EAST[1] * lon, _SOUTH[0] + _SOUTH[1] * merc


def all_ports() -> dict:
    """Every port in the catalogue, by its name as the catalogue spells it."""
    raw = json.loads((_DIR / "port_coordinates.json").read_text())["ports"]
    return {p["name"]: (p["x"], p["y"]) for p in raw.values()}


@lru_cache(maxsize=1)
def _ports() -> dict:
    from memory.places import fold_name
    raw = json.loads((_DIR / "port_coordinates.json").read_text())["ports"]
    return {fold_name(p["name"]): (p["x"], p["y"]) for p in raw.values()}


def port_position(name: Optional[str]) -> Optional[Tuple[int, int]]:
    """Where `name` is, in the catalogue's units, or None."""
    from memory.places import fold_name
    return _ports().get(fold_name(name)) if name else None


@lru_cache(maxsize=1)
def _villages() -> dict:
    from memory.places import fold_name
    raw = json.loads((_DIR / "village_coordinates.json").read_text())["villages"]
    return {fold_name(v["name"]): (v["x"], v["y"]) for v in raw.values()}


def village_position(name: Optional[str]) -> Optional[Tuple[int, int]]:
    """Where the village is, in the same units, or None."""
    from memory.places import fold_name
    return _villages().get(fold_name(name)) if name else None


@lru_cache(maxsize=1)
def _nearest_water():
    from scipy import ndimage
    return ndimage.distance_transform_edt(~_chart(), return_indices=True)


def _water_cell(at) -> Optional[Tuple[int, int]]:
    h, w = _chart().shape
    row = min(h - 1, max(0, int((at[1] * _PX + _ICON) / _CELL)))
    col = int(at[0] * _PX / _CELL) % w
    away, (rows, cols) = _nearest_water()
    if away[row, col] > _NEAR_WATER:
        return None
    return int(rows[row, col]), int(cols[row, col])


@lru_cache(maxsize=8)               # four of them are the canals' ends
def _cells_from(cell, by_latitude: bool = False) -> np.ndarray:
    """Cells of water between `cell` and everywhere else; inf where no ship can go."""
    from skimage.graph import MCP_Geometric
    sea = _chart()
    w = sea.shape[1]
    # THE WORLD IS ROUND: two copies side by side, so a voyage may cross the chart's edge.
    each = 1.0
    if by_latitude:                 # a Mercator map draws a mile at latitude L 1/cos(L) as long
        y = (np.arange(len(sea)) * _CELL - _ICON) / _PX
        each = (1 / np.cosh((y - _SOUTH[0]) / _SOUTH[1]))[:, None]
    cost = np.where(np.hstack([sea, sea]), each, -1.0)
    far, _ = MCP_Geometric(cost).find_costs([cell, (cell[0], cell[1] + w)])
    return np.minimum(far[:, :w], far[:, w:])


@lru_cache(maxsize=4096)
def sailing_days(origin, to) -> Optional[float]:
    """Days under sail from one catalogue position to another, at most. None when the chart has no
    answer, which is not the same as near."""
    a, b = _water_cell(origin), _water_cell(to)
    if a is None or b is None:
        return None
    cells = float(_cells_from(a)[b])
    return cells * DAYS_PER_CELL if np.isfinite(cells) else None


def days_by_latitude(origin, to) -> Optional[float]:
    """`sailing_days` with the map's stretch towards the poles taken out: how long the voyage is by the
    clock. What must be aboard is `days_to_carry`."""
    a, b = _water_cell(origin), _water_cell(to)
    if a is None or b is None:
        return None
    cells = float(_cells_from(a, True)[b])
    return cells * DAYS_PER_CELL if np.isfinite(cells) else None


# Days over `days_by_latitude`. In 38 voyages the game's own days were under it or at most 1.3 over.
SUPPLY_MARGIN = 2.0


def days_to_carry(origin, to, days: Optional[float] = None) -> Optional[float]:
    """The days of supply a voyage takes, the margin for a slow one included. The chart's own count (`days`)
    is stretched towards the poles: it made Dene 24 days from Tainan where the game said 12, and the fleet
    loaded for 35 and had no room for the Pipe (user, 2026-12-31). Nothing is added to have supplies LEFT:
    17 days aboard are enough for Cape Town, 14 to 16 away (user, 2027-01-01)."""
    days = sailing_days(origin, to) if days is None else days
    by_clock = days_by_latitude(origin, to) if days is not None else None
    return days if by_clock is None else min(days, by_clock + SUPPLY_MARGIN)
