"""One command for a barter whose materials are bartered too: Pipe at Dene Village.

Offline. The amounts are the ones read from the game on 2026-12-31 (docs/multi_stage_barter.md).
"""
from __future__ import annotations

import pytest

from brain import sea_distance as sd
from brain.barter_chain import CannotPlan, Offer, made_at, plan_chain, size_stages
from brain.canals import voyage_days
from memory.barter_kb import all_recipes, load_village

PIPE = Offer("Pipe", "Dene Village", 339,
             {"Ebony": 52, "Guinea Pig": 42, "Reeves's muntjac": 42}, 7)
GUINEA_PIG = Offer("Guinea Pig", "Bororó Village", 572, {"Squash": 63, "Goat": 126, "Mate Tea": 63}, 5)
MUNTJAC = Offer("Reeves's muntjac", "Amis Village", 666, {"Pig": 73, "Goose": 146, "Chicken": 146}, 5)
OFFERS = {o.good: o for o in (PIPE, GUINEA_PIG, MUNTJAC)}


def where(name):
    return sd.port_position(name) or sd.village_position(name)


def sources():
    return {i.material: i.source_ports for r in all_recipes() if r.good in OFFERS for i in r.inputs}


@pytest.fixture(scope="module")
def plan():
    with sd.ice_open():
        return plan_chain(OFFERS, "Pipe", 14, capacity=5401, kept_days=8, sources=sources(),
                          start=where("London"), where=where, days=voyage_days, low_yield=0.9)


# ── backwards from the last good ─────────────────────────────────────────────

def test_fourteen_rounds_of_pipe(plan):
    assert {s.good: s.rounds for s in plan.stages} == {"Pipe": 14, "Guinea Pig": 2,
                                                       "Reeves's muntjac": 1}
    assert plan.stages[-1].takes == {"Ebony": 728, "Guinea Pig": 588, "Reeves's muntjac": 588}
    assert plan.needs == {"Ebony": 728, "Squash": 126, "Goat": 252, "Mate Tea": 126,
                          "Pig": 73, "Goose": 146, "Chicken": 146}


def test_a_margin_is_bought_but_never_a_round_more(plan):
    for stage in plan.stages:
        for m, a_round in stage.offer.materials.items():
            if m in plan.buys:
                assert plan.needs[m] < plan.buys[m] < plan.needs[m] + a_round


def test_a_stage_makes_only_what_the_later_ones_take():
    assert [s.rounds for s in size_stages(OFFERS, "Pipe", 13)] == [1, 1, 13]       # 546 of each
    chain = {"C": Offer("C", "v3", 10, {"B": 5}, 7), "B": Offer("B", "v2", 10, {"A": 3}, 7),
             "A": Offer("A", "v1", 10, {"ore": 2}, 7)}
    assert [(s.good, s.rounds) for s in size_stages(chain, "C", 4)] == [("A", 1), ("B", 2), ("C", 4)]


def test_good_made_of_itself_is_refused():
    with pytest.raises(CannotPlan):
        size_stages({"A": Offer("A", "v", 1, {"B": 1}, 7), "B": Offer("B", "w", 1, {"A": 1}, 7)}, "A", 1)


# ── which village ────────────────────────────────────────────────────────────

def test_a_village_never_entered_is_not_chosen():
    villages = {v: load_village(v) for v in ("Bororó Village", "Sirionó Village", "Amis Village")}
    assert villages["Sirionó Village"].entered is False
    for near in ("Bororó Village", "Sirionó Village"):
        assert made_at("Guinea Pig", all_recipes(), villages, lambda v: v != near) == "Bororó Village"
    assert made_at("Ebony", all_recipes(), villages, len) is None
    villages["Bororó Village"].entered = False
    with pytest.raises(CannotPlan, match="never entered"):
        made_at("Guinea Pig", all_recipes(), villages, len)


# ── the order, and the hold ──────────────────────────────────────────────────

def test_materials_come_before_their_village(plan):
    seen = set()
    for stop in plan.stops:
        if stop.stage is None:
            seen |= set(stop.buys)
        else:
            assert set(plan.stages[stop.stage].offer.materials) <= seen, stop.place
            seen.add(plan.stages[stop.stage].good)
    assert plan.stops[-1].place == "Dene Village"


def test_the_order_is_the_users(plan):
    assert [s.place for s in plan.stops] == [
        "Den Helder", "Gijón", "Santa Island", "San Juan", "Porlamar", "Bororó Village", "Jakarta",
        "Banjarmasin", "Amis Village", "Dene Village"]


def test_the_hold_leaves_room_for_five_days_everywhere(plan):
    assert all(s.goods + 5 * 64 <= plan.capacity for s in plan.stops)
    assert plan.output == plan.stops[-1].goods == min(14 * 339, 5401 - 8 * 64)


def test_a_small_hold_plays_fewer_rounds():
    small = plan_chain({"C": Offer("C", "Amis Village", 300, {"B": 100, "Ebony": 100}, 7),
                        "B": Offer("B", "Bororó Village", 100, {"Goat": 100}, 7)}, "C", 7,
                       capacity=1000, kept_days=5, sources=sources(), start=None, where=where,
                       days=lambda a, b: 1.0)
    assert small.stages[-1].rounds < 7 and small.output == 1000 - 320


def test_an_early_village_can_be_the_limit():
    offers = {**OFFERS, "Guinea Pig": Offer(*[getattr(GUINEA_PIG, f) for f in
                                              ("good", "village", "obtain", "materials")], 1)}
    few = plan_chain(offers, "Pipe", 14, capacity=5401, kept_days=8, sources=sources(), start=None,
                     where=where, days=lambda a, b: 1.0)
    assert few.stages[-1].rounds == 13


# ── what may not be sold ─────────────────────────────────────────────────────

def test_what_later_stages_need_is_kept(plan):
    names = [s.good for s in plan.stages]
    assert names == ["Guinea Pig", "Reeves's muntjac", "Pipe"]
    assert set(plan.goods_from(1)) == {"Pig", "Goose", "Chicken", "Reeves's muntjac", "Ebony",
                                       "Guinea Pig", "Pipe"}
    first, last = plan.keep_from(0), plan.keep_from(2)
    assert first == plan.buys and last == {"Ebony": plan.buys["Ebony"]}
    assert "Guinea Pig" not in first and "Reeves's muntjac" not in first       # made, never trimmed
    assert {s.place for i in range(3) for s in plan.segment(i)} == {
        s.place for s in plan.stops if s.stage is None}


# ── the ice waters ───────────────────────────────────────────────────────────

def test_the_ice_is_open_only_where_a_mission_says_so():
    dene, bay = where("Dene Village"), where("Cambridge Bay")
    assert sd.sailing_days(dene, bay) is None
    with sd.ice_open():
        assert sd.sailing_days(dene, bay) < 5
        # The user sails Cambridge Bay to Nutak in under 5; the flat map makes it 12.
        assert sd.days_by_latitude(bay, where("Nutak")) < 5 < sd.sailing_days(bay, where("Nutak"))
    assert sd.sailing_days(dene, bay) is None


def test_the_river_to_bororo_moves_no_port():
    assert sd.sailing_days(where("Buenos Aires"), where("Bororó Village")) < 5
    assert sd.sailing_days(where("Porlamar"), where("Buenos Aires")) == pytest.approx(13.6, abs=1)
