"""Málaga, live 2026-12-16: the Port tab was lit and Casablanca's red `4` was in view, but a port's
`800` drawn over the tabs spoiled the reading of them, and the run ended without looking at the map.

User: *"whether the port tab is selected would be only a mean for the goal, whether it is selected or
not, the bot needs to check if it can achieve its goal."*"""
import types
from pathlib import Path

import pytest
from PIL import Image

from actions import sail_actions, ui
from brain.activities.world_map import ChooseDestination, FindLowPort, WorldMapActivity
from brain.dispatcher import UNREAD, WORKING

_FRAME = Path(__file__).resolve().parents[1] / "stage_suite/frames/world_map_800_over_the_tabs.png"
pytestmark = pytest.mark.skipif(not _FRAME.exists(), reason="no captured frame")


@pytest.fixture
def frame():
    return Image.open(_FRAME).convert("RGB")


@pytest.fixture
def no_tab(monkeypatch):
    """Whatever the reader makes of the tabs, this time it makes nothing of them."""
    monkeypatch.setattr(sail_actions, "active_world_map_tab", lambda *_a: None)
    monkeypatch.setattr(sail_actions, "require_world_map_tab", lambda *_a, **_k: False)


def _look(activity, goal, frame):
    return activity.work(goal, types.SimpleNamespace(state="world_map", frame=frame))


def test_the_tabs_are_read_with_a_number_drawn_over_them(frame):
    assert [t[0] for t in sail_actions._world_map_tab_strip(frame)] == list(
        sail_actions._WORLD_MAP_TABS)
    assert sail_actions.active_world_map_tab(frame) == "port"


def test_a_low_port_is_opened_whatever_the_tabs_read_as(frame, no_tab, monkeypatch):
    tapped = []
    monkeypatch.setattr(ui, "zoom_map_to_normal", lambda **_k: None)
    monkeypatch.setattr(ui, "tap_element", lambda *_a, **_k: None)
    monkeypatch.setattr(ui, "tap_at", lambda x, y, why="": tapped.append((x, y, why)))
    activity, goal = WorldMapActivity(), FindLowPort()
    for _ in range(3):                       # the zoom, the centre, the port
        assert _look(activity, goal, frame).status == WORKING
    assert len(tapped) == 1 and "plate reads low" in tapped[0][2]


def test_a_port_in_view_is_taken_and_one_that_is_not_still_needs_its_tab(frame, no_tab):
    taps = []
    activity = WorldMapActivity(tap_fn=lambda *at: taps.append(at))
    assert _look(activity, ChooseDestination("Casablanca"), frame).status == WORKING
    assert len(taps) == 1
    assert _look(activity, ChooseDestination("Bremen"), frame).status == UNREAD
    assert len(taps) == 1


def test_a_name_in_the_list_at_the_left_does_not_count(frame, no_tab):
    """'London' is in the saved route 'Sans to London' too, and only the tab says which list it is."""
    activity = WorldMapActivity(find_fn=lambda _w: (210, 300), tap_fn=lambda *_a: None)
    assert _look(activity, ChooseDestination("London"), frame).status == UNREAD


def test_claude_can_say_go_on(frame, no_tab, monkeypatch):
    monkeypatch.setattr(WorldMapActivity, "_shows_what_is_needed", lambda *_a: False)
    monkeypatch.setattr(ui, "zoom_map_to_normal", lambda **_k: None)
    activity = WorldMapActivity()
    assert _look(activity, FindLowPort(), frame).status == UNREAD
    activity.go_on = True
    assert _look(activity, FindLowPort(), frame).status == WORKING


def test_a_closer_look_measures_by_its_own_scale_and_ends_at_the_normal_one(frame, monkeypatch):
    done = []
    monkeypatch.setattr(ui, "zoom_map_to_normal", lambda **_k: done.append("normal"))
    monkeypatch.setattr(ui, "zoom_map_in", lambda **_k: done.append("in"))
    monkeypatch.setattr(ui, "tap_element", lambda *_a, **_k: None)
    monkeypatch.setattr(ui, "tap_at", lambda *_a, **_k: done.append("port"))
    monkeypatch.setattr("vision.region_detectors.map_shift.map_shift", lambda *_a: None)   # it zoomed
    far = []
    monkeypatch.setattr("brain.activities.world_map._days_to",
                        lambda _g, dx, dy: far.append((dx, dy)) or 1.0)
    plates = []
    from vision.region_detectors import investment_plates as ip
    monkeypatch.setattr(ip, "read_plates", lambda *_a, **_k: list(plates))
    monkeypatch.setattr(ip, "plate_under_the_ship", lambda *_a: False)
    activity, goal = WorldMapActivity(), FindLowPort(origin="Malaga", reach=11)
    for _ in range(2):
        _look(activity, goal, frame)                      # the zoom, the centre
    activity.move("zoom_in", frame)
    activity.move("zoom_in", frame)
    assert done == ["normal", "in"], "one level, however often it is asked for"
    _look(activity, goal, frame)                          # the centre
    plates.append(ip.Plate((1487, 827, 1527, 867), ip.LOW))
    _look(activity, goal, frame)
    assert done[-1] == "port" and far[-1] == pytest.approx((100, 100), abs=1)

    plates.clear()
    activity._low.asked = None
    got = _look(activity, goal, frame)
    assert got.status == WORKING, "nothing close up is not nothing in sight"
    _look(activity, goal, frame)
    assert done[-1] == "normal"


def test_a_nudged_map_stays_nudged(frame, monkeypatch):
    drags = []
    monkeypatch.setattr(ui, "drag", lambda dx, dy, **_k: drags.append((dx, dy)))
    monkeypatch.setattr("vision.region_detectors.map_shift.map_shift", lambda *_a: (148, 151))
    activity = WorldMapActivity()
    activity._low.centred = True
    activity.move("nudge", frame)
    assert len(drags) == 1
    activity._low.measure(frame)
    assert activity._low.view == (-148, -151) and activity._low.drag_wanted() is None


def test_hamburg_under_bremens_number_is_looked_at_before_luebeck(monkeypatch):
    """930, a quarter of a day away and half covered; Lübeck's 800 in full view, 2.4 days away."""
    path = _FRAME.with_name("map_hamburg_under_bremen.png")
    if not path.exists():
        pytest.skip("no captured frame")
    done = []
    for name in ("zoom_map_to_normal", "zoom_map_in", "zoom_map_out", "tap_element", "tap_at"):
        monkeypatch.setattr(ui, name, lambda *_a, _n=name, **_k: done.append(_n))
    monkeypatch.setattr("vision.region_detectors.map_shift.map_shift", lambda *_a: None)
    activity, goal = WorldMapActivity(), FindLowPort(origin="Bremen", reach=37, skip=("Bremen",))
    frame = Image.open(path).convert("RGB")
    for _ in range(3):                       # the zoom, the centre, the closer look
        assert _look(activity, goal, frame).status == WORKING
    assert done == ["zoom_map_to_normal", "tap_element", "zoom_map_in"]
    assert activity._low.before.close_on == pytest.approx((1278, 508), abs=5)
