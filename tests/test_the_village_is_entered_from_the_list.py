"""Back into the village just left, from the sea panel's list of places (user, 2026-12-29).

The elements are the parses of two frames taken beside Svear Village on 2026-12-29; the last test
reads the frames themselves, where they are present.
"""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from brain.activities.sea import EnterFromTheList, ListPorts, SeaActivity
from brain.dispatcher import BLOCKED, FINISHED, UNREAD, WORKING
from brain.intents import to_intent
from brain.sea_panel import lists_places, places_tab, ports_listed, row_beside
from vision.region_detectors.overworld_panel import detect_overworld_panel

FRAMES = Path("tests/stage_suite/frames")


def els(*rows):
    return [NS(x1=a, y1=b, x2=c, y2=d, label=t, type="text") for a, b, c, d, t in rows]


ACCOUNT_BAR = [(1891, 1, 1992, 110, ""), (1993, 4, 2083, 102, ""), (2082, 4, 2185, 106, ""),
               (2196, 4, 2273, 104, ""), (2288, 1, 2380, 101, "")]
SEASON = [(2064, 402, 2166, 432, "Autumn"), (2196, 402, 2246, 432, "Oct"),
          (2271, 401, 2381, 437, "Daytime")]
TASKS = els(*ACCOUNT_BAR, (1984, 131, 2088, 200, ""), (2276, 135, 2383, 201, ""),
            (1978, 192, 2382, 411, "Svear"), *SEASON, (1982, 436, 2386, 492, "Major Trend Oc_."),
            (1979, 491, 2384, 550, "A New Sailor"), (1982, 604, 2383, 727, "Move to Inn in Nantes"),
            (1477, 955, 1780, 1020, "Svear Village"))
HEAD = [*ACCOUNT_BAR, (1982, 128, 2385, 201, "10"), (1981, 205, 2384, 419, "Svear"), *SEASON]
OTHERS = [(1977, 536, 2384, 645, "# Stockholm"), (2173, 597, 2377, 637, "Approx 485km"),
          (1979, 742, 2400, 850, "d Visby"), (2171, 807, 2377, 850, "Approx 723km")]
SVEAR = (1981, 435, 2383, 541, "Svear Village")
LIST = els(*HEAD, SVEAR, (2277, 493, 2379, 533, "Nearby"), *OTHERS)
FAR = els(*HEAD, SVEAR, (2173, 493, 2379, 533, "Approx 31km"), *OTHERS)
GOAL = EnterFromTheList("Svear Village", left_at=1.0)


class Sea:
    def __init__(self):
        self.act, self.taps = SeaActivity(), []

    def look(self, elements, goal=GOAL):
        with mock.patch("vision.omniparser.parse_fast_cached", return_value=elements), \
             mock.patch("actions.ui.tap_at", lambda x, y, **k: self.taps.append((x, y))):
            return self.act.work(goal, NS(state="sea", frame=NS(width=2400, height=1080)))


def on_the_anchor(point):
    return 2092 < point[0] < 2180 and 142 < point[1] < 192


def test_the_tab_then_the_row_one_tap_a_step():
    sea = Sea()
    assert sea.look(TASKS).status == WORKING
    assert len(sea.taps) == 1 and on_the_anchor(sea.taps[0])
    assert sea.look(LIST).status == WORKING
    assert sea.taps[1:] == [(2182, 488)]


def test_the_ports_are_listed_with_their_distances():
    sea = Sea()
    assert sea.look(TASKS, ListPorts()).status == WORKING
    assert len(sea.taps) == 1 and on_the_anchor(sea.taps[0])
    result = sea.look(LIST, ListPorts())
    assert result.status == FINISHED and len(sea.taps) == 1
    assert result.observed["ports"] == [("Stockholm", 485.0), ("Visby", 723.0)]


def test_a_village_named_like_a_port_and_a_misread_digit():
    """Off California, 2026-12-29: `Hawaiian` and `Village` came back as two boxes, above Hawaii."""
    panel = detect_overworld_panel(NS(width=2400, height=1080), LIST)
    rows = els(*HEAD, (1982, 537, 2384, 644, "Hawaiian"), (2153, 547, 2255, 596, "Village"),
               (2124, 596, 2378, 644, "Approx 1,701.lkm"), (1997, 653, 2127, 691, "# Hawaii"),
               (2127, 699, 2378, 741, "Approx: 1,776.Skm"))
    assert ports_listed(panel, rows) == [("Hawaii", 1776.5)]


def test_the_list_already_showing_needs_no_tab():
    sea = Sea()
    sea.look(LIST)
    assert sea.taps == [(2182, 488)]


def test_an_entry_still_landing_is_not_tapped_into():
    sea = Sea()
    results = [sea.look(LIST) for _ in range(5)]
    assert [len(sea.taps), results[-1].status] == [2, BLOCKED]
    assert [r.observed.get("did", "").startswith("nothing") for r in results[:4]] == [
        False, True, False, True]
    seen = [sorted(r.observed.items()) for r in results]
    assert all(a != b for a, b in zip(seen, seen[1:])), "not a stall"


def test_a_tab_that_opens_nothing_is_reported():
    sea = Sea()
    assert [sea.look(TASKS).status for _ in range(3)] == [WORKING, WORKING, BLOCKED]
    assert len(sea.taps) == 2


def test_the_taps_of_one_leaving_are_not_counted_for_the_next():
    sea = Sea()
    sea.look(LIST), sea.look(LIST), sea.look(LIST)
    assert sea.look(LIST, EnterFromTheList("Svear Village", left_at=2.0)).status == WORKING
    assert len(sea.taps) == 3


@pytest.mark.parametrize("elements, goal", [
    (els(*HEAD, *OTHERS), GOAL),                              # not in the list
    (FAR, GOAL),                                              # in it, and not beside the fleet
    (LIST, EnterFromTheList("Qashqai Village")),              # beside another village
    ([], GOAL), (els((10, 10, 90, 50, "Harbor")), GOAL)])     # no panel
def test_nothing_is_tapped_on_a_guess(elements, goal):
    sea = Sea()
    assert sea.look(elements, goal).status == UNREAD
    assert sea.taps == []


def test_at_sea_the_goal_asks_for_no_transition():
    assert to_intent(GOAL, NS(state="sea")) is None


@pytest.mark.parametrize("name, listed", [("tasks_tab", False), ("port_list", True)])
def test_the_frames(name, listed):
    path = FRAMES / f"sea_beside_svear_{name}.png"
    if not path.exists():
        pytest.skip("the frame is not in the repo")
    from PIL import Image
    from vision.omniparser import parse_fast_cached
    frame = Image.open(path).convert("RGB")
    elements = list(parse_fast_cached(frame))
    panel = detect_overworld_panel(frame, elements)
    assert on_the_anchor(places_tab(panel))
    assert lists_places(panel, elements) is listed
    row = row_beside(panel, elements, "Svear Village")
    assert (row is not None) is listed
    if listed:
        assert 1985 < row[0] < 2380 and 440 < row[1] < 538


def test_a_row_read_as_its_bare_name_is_still_the_row():
    """2026-12-30: Nubia's row came back as text and not as a button, and the fleet went by the map."""
    path = FRAMES / "sea_list_nubia_nearby.png"
    if not path.exists():
        pytest.skip("the frame is not in the repo")
    from PIL import Image
    from vision.omniparser import parse_fast_cached
    frame = Image.open(path).convert("RGB")
    elements = list(parse_fast_cached(frame))
    row = row_beside(detect_overworld_panel(frame, elements), elements, "Nubia Village")
    assert row is not None and 1985 < row[0] < 2380 and 440 < row[1] < 538


def test_the_nearby_of_the_row_above_is_not_the_next_rows():
    """A row's distance is on the line below its name, never above it."""
    from brain.sea_panel import row_beside as beside
    panel = NS(rows=(), season_row=(2064, 401, 2381, 437), list_region=(1980, 437, 2384, 1060),
               box=(1898, 130, 2384, 1060), minimap=None)
    rows = els((2029, 445, 2210, 489, "Nubia Village"), (2277, 493, 2379, 533, "Nearby"),
               (2029, 545, 2210, 585, "Svear Village"), (2149, 599, 2377, 637, "Approx 708.7km"))
    assert beside(panel, rows, "Nubia Village") == (2120, 467)
    assert beside(panel, rows, "Svear Village") is None
