"""How far the world map moved, and which row its tabs are on (both live 2026-12-13)."""
import types
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw

from vision.region_detectors.map_shift import map_shift

_W, _H = 2400, 1080


def _world(land=None):
    """A map bigger than the screen. `land` limits the texture to x < land; the rest is sea."""
    rng = np.random.default_rng(7)
    coarse = Image.fromarray(rng.integers(40, 200, (60, 110), dtype=np.uint8)).resize((4400, 2400))
    a = np.array(coarse)
    if land is not None:
        a[:, land:] = 70
    return Image.fromarray(a).convert("RGB")


def _view(world, x, y):
    im = world.crop((x, y, x + _W, y + _H))
    d = ImageDraw.Draw(im)
    d.rectangle((150, 900, 560, 1040), fill="white")          # the map's own buttons stay put
    d.rectangle((2070, 910, 2360, 1040), fill="black")
    return im


def test_a_drag_is_read_from_the_map():
    w = _world()
    for dx, dy in ((392, 409), (-784, 10), (-4, -480), (0, 0)):
        got = map_shift(_view(w, 900, 600), _view(w, 900 - dx, 600 - dy))
        assert got is not None and abs(got[0] - dx) <= 4 and abs(got[1] - dy) <= 4, (dx, dy, got)


def test_the_coast_both_show_may_end_up_under_the_left_hand_buttons():
    w = _world(land=1900)                                     # x 1000 of the first view, then 150
    got = map_shift(_view(w, 900, 600), _view(w, 1750, 600))
    assert got is not None and abs(got[0] + 850) <= 4 and abs(got[1]) <= 4


def test_open_sea_is_not_guessed_at():
    sea = Image.new("RGB", (_W, _H), (60, 80, 70))
    assert map_shift(sea, sea) is None


def test_a_port_named_port_is_not_the_port_tab():
    """`Port Said` on the map took the Port tab's place, and was tapped for it."""
    from actions import sail_actions
    el = lambda label, cx, cy: types.SimpleNamespace(label=label, cx=cx, cy=cy, x1=cx - 90,
                                                     x2=cx + 90, y1=cy - 30, y2=cy + 30)
    parser = types.SimpleNamespace(yolo_available=lambda: True, parse_fast=lambda _f: [
        el("Port Saic", 136, 115), el("Explore", 1165, 50), el("Route", 1353, 50),
        el("Trade", 1544, 51)])
    with mock.patch("vision.omniparser.get_omniparser", return_value=parser), \
            mock.patch.object(sail_actions, "_recover_missing_tabs", lambda _f, found: found):
        row = sail_actions._world_map_tab_strip(Image.new("RGB", (_W, _H)))
    assert [t[0] for t in row] == ["explore", "route", "trade"]
