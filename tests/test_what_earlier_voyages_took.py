"""A voyage is expected to take what the ones most like it took (user, 2027-01-01: "set as a Experience module
that use past experiences to learn so it can better to handle it for new situations")."""
import json
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from brain import experience, sea_distance as sd
from brain.activities.sea import ArriveAshore
from brain.dispatcher import WORKING, ActivityResult
from brain.experience import Experience
from brain.sail_runner import SailRunner

OFF_BUENOS_AIRES = (-35.06, -48.63)


def test_what_was_kept_is_there_for_the_next_run():
    first = Experience("prices", lambda a, b: abs(a["x"] - b["x"]))
    for x in (1, 5, 2):
        first.record(x=x)
    again = Experience("prices", first.apart)
    assert [r["x"] for r in again.like({"x": 0}, within=3, most=5)] == [1, 2]
    assert len((experience._DIR / "prices.jsonl").read_text().splitlines()) == 3


def test_a_new_voyage_learns_from_the_one_most_like_it():
    bororo, cape = sd.village_position("Bororó Village"), sd.port_position("Cape Town")
    before = sd.days_expected(bororo, cape)
    assert before == sd.days_by_latitude(bororo, cape)                  # nothing learned: the clock
    sd.learn_voyage(OFF_BUENOS_AIRES, "Cape Town", 6, 28.2)
    assert sd.days_expected(bororo, cape) < 0.75 * before
    assert sd.days_to_carry(bororo, cape) < 12
    north = sd.port_position("London"), sd.port_position("Bergen")
    assert sd.days_expected(*north) == sd.days_by_latitude(*north)      # nothing like it


def test_rain_teaches_no_longer_way():
    sd.learn_voyage(OFF_BUENOS_AIRES, "Cape Town", 6, 28.0)
    sd.learn_voyage(OFF_BUENOS_AIRES, "Cape Town", 12, 14.0)
    clear, rain = sd.VOYAGES.rows()
    assert clear["days"] == rain["days"]


def _sea(**seen):
    return ActivityResult(WORKING, {"supply_days": 20, "eta_days": 6, "latlon": OFF_BUENOS_AIRES, "speed": 28.2,
                                    "etas_seen": 2, **seen})


@pytest.mark.parametrize("kind, seen, kept", [
    ("port", {}, 1), ("port", {"etas_seen": 1}, 0), ("port", {"speed": 2.0}, 0), ("port", {"speed": None}, 0),
    ("port", {"eta_days": 3}, 0), ("port", {"latlon": None}, 0), ("route", {}, 0)])
def test_a_voyage_is_kept_on_arrival_with_the_supplies_it_used(kind, seen, kept):
    sail = SailRunner(destination="Cape Town", kind=kind)
    sail._pending, sail._course_set = ArriveAshore("x"), True
    for more in ({}, {"eta_days": 1, "supply_days": 12}):
        sail.next_goal(_sea(**{**more, **seen}), NS(state="sea"))
    assert not sd.VOYAGES.rows()
    sail.next_goal(None, NS(state="port_overworld", port="Cape Town"))
    assert len(sd.VOYAGES.rows()) == kept
    if kept:
        assert sd.VOYAGES.rows()[0]["used"] == 9                 # 20 to 12, and the day still to go


def test_a_voyage_that_cost_more_than_it_showed_is_expected_to_again():
    dene, tainan = sd.village_position("Dene Village"), sd.port_position("Tainan")
    with sd.ice_open():
        sd.learn_voyage((23.94, 125.92), "Dene Village", 9, 28.2, used=12)
        assert 12 < sd.days_expected(tainan, dene) < 14


@pytest.mark.parametrize("digits, signs, read", [
    ("35.04,-56.07", "-35.04,-56.07", (-35.04, -56.07)),       # 2027-01-01, off Buenos Aires
    ("-35.02,42.60", "-35.02-42.60", (-35.02, -42.60)),
    ("34.65,19.14", "-34.65,19.14", (-34.65, 19.14)),
    ("-5.69,107.02", "-5.69,107.C2", (-5.69, 107.02)),         # the second reading lost a digit
    ("27.01,53.23", "27.01,5", (27.01, 53.23)),
    ("-19.22,-50.99", "", (-19.22, -50.99))])
def test_the_minus_is_read_apart_from_the_waves(digits, signs, read):
    from PIL import Image
    from vision import sea_hud
    texts = iter([digits, signs])
    with mock.patch.object(sea_hud, "_get_rapid_ocr",
                           lambda: lambda *a, **k: ([[t, 0.9]] if (t := next(texts)) else None, 0)):
        assert sea_hud.read_latlon(Image.new("RGB", (2400, 1080))) == read
