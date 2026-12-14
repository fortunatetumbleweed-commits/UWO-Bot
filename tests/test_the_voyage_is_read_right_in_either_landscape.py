"""The voyage to Pegu that was on course and got stopped (live 2026-12-12).

`ETA 3 d` read as 23, so the ship looked stopped and the map was opened to set the course again;
there the port list was open, 118px right of where it was looked for, and read as closed.
"""
import types
from unittest import mock

from PIL import Image

from brain.activities.sea import ArriveAshore, SeaActivity
from vision.region_detectors.destination_rail import detect_destination_rail, left_margin_shift

FRAME = Image.new("RGB", (2400, 1080))


def _el(label, x1, y1, x2, y2, kind="text"):
    return types.SimpleNamespace(label=label, x1=x1, y1=y1, x2=x2, y2=y2, cx=(x1 + x2) // 2,
                                 cy=(y1 + y2) // 2, element_type=kind)


def test_the_eta_is_the_parsed_number_not_the_icon_beside_it():
    from actions import sail_actions
    hud = [_el("Pegu", 1219, 943, 1300, 985), _el("ETA", 1198, 988, 1244, 1012),
           _el("3d", 1282, 986, 1320, 1012)]
    with mock.patch.object(sail_actions, "_ocr_frame",
                           side_effect=[[], [("ETA 23d", 0.5, 500, 80)]]):
        assert sail_actions.read_sea_hud(FRAME, elements=hud)["eta_days"] == 3


def test_days_left_that_rise_are_a_misread_not_a_stopped_ship():
    etas = iter([6, 4, 23, 3])
    act = SeaActivity(hud_fn=lambda: {"eta_days": next(etas)}, speed_fn=lambda: None)
    seen = [act.work(ArriveAshore("Pegu"), types.SimpleNamespace(state="sea")).observed["moving"]
            for _ in range(4)]
    assert seen == [None, None, None, True]


_RAIL = [("Search", 224, 112, 615, 173, "button"), ("icon", 612, 111, 668, 174, "icon"),
         ("My Location", 153, 977, 347, 1040, "button")]


def test_the_open_list_is_seen_in_the_other_landscape():
    els = [_el(*e) for e in _RAIL]
    assert left_margin_shift(els) == 118
    assert detect_destination_rail(FRAME, els).close_x == (640, 142)


def test_and_in_the_one_it_was_measured_in():
    els = [_el(n, x1 - 118, y1, x2 - 118, y2, k) for n, x1, y1, x2, y2, k in _RAIL]
    assert left_margin_shift(els) == 0
    assert detect_destination_rail(FRAME, els).close_x == (522, 142)


def test_a_bare_map_is_still_not_a_list():
    els = [_el(*e) for e in _RAIL if e[0] != "Search"]
    assert detect_destination_rail(FRAME, els) is None
