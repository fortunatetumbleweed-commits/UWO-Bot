"""How far is it from one port to another BY SEA, and how many days is that?

Live 2026-12-13 the investment run sailed from Baghdad to Beirut because they are 477 px apart on
the map. The voyage was 42 days round Africa on 13 days of supplies, and the user had to put in at
Karibib. Nothing on the map or in the departure notice says how long a voyage is, so it is worked
out here, from a chart of the game's own water.

THE CHART (`memory/knowledge/world_map/sea.png`, white is water) was made from the game's world map,
zoomed out one step and joined from 56 views, each placed by the ports it shows. One cell is 4 px of
that map. The straits that port icons cover were opened by hand. THE CANALS ARE CLOSED in it, Suez to
Port Said and Panama to Portobelo: they exist in the game, but `Go to City` does not use them.

The days are an upper bound: 3.5 a hundred cells is the slowest of the nine voyages it was checked
against (Baghdad to Beirut itself); most came in near 2.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

_DIR = Path(__file__).resolve().parents[1] / "memory" / "knowledge" / "world_map"
_PX = 0.695                    # px of the zoomed-out map for each unit of the port catalogue
_CELL = 4
_ICON = 32                     # the chart's first row is 60 px above y=0; a port's plate is 28 below it
DAYS_PER_CELL = 0.035
_NEAR_WATER = 15               # cells; a port further inland than this is one the chart cannot place


@lru_cache(maxsize=1)
def _chart() -> np.ndarray:
    from PIL import Image
    return np.asarray(Image.open(_DIR / "sea.png").convert("L")) > 127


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


@lru_cache(maxsize=4)
def _cells_from(cell) -> np.ndarray:
    """Cells of water between `cell` and everywhere else; inf where no ship can go."""
    from skimage.graph import MCP_Geometric
    sea = _chart()
    w = sea.shape[1]
    # THE WORLD IS ROUND: two copies side by side, so a voyage may cross the chart's edge.
    cost = np.where(np.hstack([sea, sea]), 1.0, -1.0)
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
