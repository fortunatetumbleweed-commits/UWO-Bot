"""The port map opens from the mini map FOUND on the overworld's right panel — no fixed points.

`MINIMAP_PORT_MAP_COORD` / `TAB_LOCATION_COORD` moved ~110px with the camera-notch margin when
the phone was held the other way up. The panel is located by its season row, so its parts move
with the screen. Device fully mocked.
"""
from unittest import mock

from brain.states import port_map
from vision.region_detectors.overworld_panel import OverworldPanel, Tab

_TABS = tuple(Tab((x - 40, 130, x + 40, 180)) for x in (1983, 2070, 2157, 2244))


def _panel(minimap):
    return OverworldPanel(box=(1750, 100, 2290, 1000), tabs=_TABS, minimap=minimap,
                          season_row=(1750, 380, 2290, 420), list_region=None)


def _run(panels, opened):
    taps = []
    with mock.patch.object(port_map, "capture_screen", return_value=object()), \
         mock.patch("vision.region_detectors.overworld_panel.detect_overworld_panel",
                    side_effect=panels), \
         mock.patch.object(port_map, "_is_port_map_open", side_effect=opened), \
         mock.patch.object(port_map, "tap", side_effect=lambda x, y: taps.append((x, y))), \
         mock.patch("time.sleep"):
        ok = port_map.open_port_map()
    return ok, taps


def test_the_mini_map_is_tapped_where_it_was_found():
    ok, taps = _run([_panel((1750, 180, 2290, 380))], [True])
    assert ok and taps == [(2020, 280)]


def test_a_hidden_mini_map_is_shown_by_the_location_tab_first():
    ok, taps = _run([_panel(None), _panel((1750, 180, 2290, 380))], [True])
    assert ok and taps == [(2244, 155), (2020, 280)]


def test_no_panel_is_a_refusal_not_a_tap():
    ok, taps = _run([None], [])
    assert not ok and taps == []
