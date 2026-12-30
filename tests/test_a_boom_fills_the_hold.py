"""For a boom the hold is filled, with Apply Load Ratio on, until it is time to sail (user,
2026-12-28: "it should load up the ship until it can no longer fit")."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest import mock

import pytest
from PIL import Image, ImageDraw

from actions.market_actions import load_ratio_is_on, tap_load_ratio
from brain.activities.market import Hold
from tests.test_buying_is_one_action_per_tick import _run, _state, _tile

NOW = datetime.now(timezone.utc)


def _page(ticked, kind="text"):
    """The row as the parser gave it at Bremen, 2026-12-27: Put In Bulk ticked, this one as asked."""
    im = Image.new("RGB", (2400, 1080), (30, 30, 35))
    d = ImageDraw.Draw(im)
    for x, on in ((492, True), (716, ticked)):
        d.rectangle((x, 996, x + 26, 1022), fill=(20, 230, 20) if on else (120, 110, 100))
    x1 = 743 if kind == "text" else 712
    return im, [NS(label="Put In Bulk", element_type="text", x1=521, y1=993, x2=685, y2=1029, cx=603, cy=1011),
                NS(label="Apply Load Ratio", element_type=kind, x1=x1, y1=991, x2=993, y2=1035,
                   cx=(x1 + 993) // 2, cy=1013)]


@pytest.mark.parametrize("kind", ["text", "button"])
def test_the_box_is_read_and_tapped_beside_its_own_label(kind):
    assert load_ratio_is_on(*_page(True, kind)) is True
    assert load_ratio_is_on(*_page(False, kind)) is False        # Put In Bulk's tick is not its tick
    assert load_ratio_is_on(_page(False)[0], []) is None
    taps = []
    assert tap_load_ratio(*_page(False, kind), lambda x, y: taps.append((x, y)))
    assert 716 <= taps[0][0] <= 742 and 996 <= taps[0][1] <= 1022


def _step(state, *, qty=500, ratio=True, until=None, fill=True, **kw):
    with mock.patch("actions.market_actions._is_bulk_mode_on", return_value=True), \
         mock.patch("actions.market_actions.load_ratio_is_on", return_value=ratio), \
         mock.patch("actions.market_actions.tap_load_ratio", return_value=True) as box, \
         mock.patch("brain.activities.market_buy._no_room_for", return_value=False):
        out, taps = _run(state, Hold({"Pearl": 5401}, fill=fill, until=until), [_tile("Pearl", qty)], **kw)
    return out, taps, box.called


def test_the_ratio_goes_on_before_a_shelf_is_loaded():
    s = _state()
    out, taps, boxed = _step(s, ratio=False)
    assert boxed and not taps and s.load_ratio_set and out["do"] == "waited"
    assert _step(s)[0]["do"] == "staged"


def test_a_box_that_will_not_turn_on_buys_nothing():
    s = _state()
    outs = [_step(s, ratio=False)[0]["do"] for _ in range(5)]
    assert outs[-1] == "blocked" and "staged" not in outs


def test_an_ordinary_purchase_has_the_box_off_first():
    s = _state()
    out, taps, boxed = _step(s, fill=False)
    assert boxed and not taps and out["do"] == "waited"
    assert _step(s, fill=False, ratio=False)[0]["do"] == "staged"


def test_nothing_more_goes_in_is_a_full_hold_and_not_a_dead_tile():
    s = _state()
    s.bought_here.add("pearl")
    out = [_step(s)[0] for _ in range(3)][-1]
    assert out["do"] == "finished" and out["cargo_full"]


def test_an_empty_shelf_is_refreshed_and_a_scarce_season_does_not_end_it():
    with mock.patch("brain.activities.market_buy._season_here", return_value="low"):
        assert _step(_state(), qty=0)[0]["do"] == "refreshed"


def test_the_time_to_sail_ends_it_once_something_is_aboard():
    s, past = _state(), NOW - timedelta(minutes=1)
    assert _step(s, until=past)[0]["do"] == "staged"
    s = _state()
    s.bought_here.add("pearl")
    assert _step(s, until=NOW + timedelta(hours=1))[0]["do"] == "staged"
    s = _state()
    s.bought_here.add("pearl")
    assert _step(s, until=past)[0] == {"do": "finished", "why": "it is time to sail"}
