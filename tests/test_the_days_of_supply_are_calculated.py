"""How many days of supply a full hold leaves room for (user, 2026-12-31; docs/profit_per_hour.md)."""
from unittest import mock

import pytest

from brain import route_stops as rs
from brain.supply_planner import days_aboard


@pytest.mark.parametrize("village, port, days", [
    ("Svear Village", "Riga", 5),               # the whole way home is under the floor
    ("Turk Village", "London", 5),              # ports all along the Mediterranean
    ("Mura Village", "Kuching", 6)])            # no route across the ocean has shorter legs
def test_the_floor_and_the_longest_leg_there_is_no_way_round(village, port, days):
    assert rs.days_kept_at(village, port) == days


def test_the_whole_way_home_when_it_is_little_more_than_a_stop_costs():
    assert rs.days_kept_at("Svear Village", "Bergen") == pytest.approx(5.8, abs=0.1)
    assert rs.days_kept_at("Svear Village", "Narvik") == 5           # 8.8 days: a stop is cheaper


def test_never_under_the_way_back_to_a_harbour():
    with mock.patch.object(rs, "days_to_a_harbour", lambda v: 6.5):
        assert rs.days_kept_at.__wrapped__("Svear Village", None) == 6.5


def test_a_village_the_chart_cannot_place_keeps_seven():
    assert rs.days_kept_at("Hutu Village", "London") == 7


def test_what_is_aboard_falls_as_the_goods_fill_the_hold():
    facts = {"supply_ratio": ({"name": "custom", "loads": 865, "goods": 5017}, 9.0),
             "fleet_capacity": (5401, 9.0)}
    with mock.patch("memory.observed_facts.recall", lambda k, **_: facts.get(k)):
        assert days_aboard(0) == pytest.approx(13.5, abs=0.1)
        assert days_aboard() == pytest.approx(6, abs=0.1)            # Cairo, 2026-12-30
        facts.pop("supply_ratio")
        assert days_aboard() is None
