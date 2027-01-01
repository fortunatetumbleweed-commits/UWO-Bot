"""More rounds on the way to the last good, and the rest sold at a port on the way (user, 2027-01-01: "it will be
better for it to carry a full load while the voyage permits"). The amounts are those of that day's Pipe run."""
from types import SimpleNamespace as NS

import pytest

from brain import prices, voyage_planner as vp
from brain.barter_chain import ChainPlan, Offer, Stage, Stop
from brain.barter_chain_command import stage_mission

GUINEA_PIG = Offer("Guinea Pig", "Bororó Village", 658, {"Goat": 126, "Mate Tea": 63, "Squash": 63}, 7)
MUNTJAC = Offer("Reeves's muntjac", "Amis Village", 832, {"Chicken": 146, "Goose": 146, "Pig": 73}, 7)
PIPE = Offer("Pipe", "Dene Village", 390, {"Ebony": 47, "Guinea Pig": 42, "Reeves's muntjac": 42}, 7)
PAID = {"Guinea Pig": {"Banjarmasin": 56_060, "Jakarta": 53_692}}


def plan():
    buys = {"Goose": 168, "Pig": 84, "Goat": 145, "Squash": 73, "Mate Tea": 73, "Ebony": 375, "Chicken": 168}
    stops = [Stop("Den Helder", {"Goose": 168}), Stop("Gijón", {"Pig": 84}), Stop("Santa Island", {"Goat": 145}),
             Stop("San Juan", {"Squash": 73}), Stop("Porlamar", {"Mate Tea": 73}), Stop("Bororó Village", stage=0),
             Stop("Jakarta", {"Ebony": 375}), Stop("Banjarmasin", {"Chicken": 168}), Stop("Amis Village", stage=1),
             Stop("Dene Village", stage=2)]
    return ChainPlan([Stage(GUINEA_PIG, 1), Stage(MUNTJAC, 1), Stage(PIPE, 7)], stops, {}, buys, 2730, 5401)


def best(paid, hops=(), can_sail=lambda p: True):
    price = lambda good, port: paid.get(good, {}).get(port)
    return vp.choose(vp.ways(plan(), 7, price, "Suez", hops=hops), 200, can_sail)


def test_guinea_pigs_beyond_the_pipe_are_sold_where_they_bring_most():
    way = best(PAID)
    assert way.more["Guinea Pig"] >= 5 and "Reeves's muntjac" not in way.more
    (good, port), units = next(iter(way.sold.items()))
    assert (good, port) == ("Guinea Pig", "Banjarmasin") and units > 3000
    assert way.plan.output == 2730                                       # no Pipe is given up for it


def test_what_the_pipe_takes_is_never_sold():
    for way in vp.ways(plan(), 7, lambda g, p: 50_000, "Suez", hops=["Barrow"]):
        last = way.plan.stops[-2].aboard
        assert last["Guinea Pig"] >= 294 and last["Reeves's muntjac"] >= 294 and last["Ebony"] >= 329
        assert all(s.goods + 320 <= 5401 for s in way.plan.stops)


def test_barrow_is_called_at_when_the_muntjac_pays_for_it():
    paid = {**PAID, "Reeves's muntjac": {"Barrow": 90_000}}
    way = best(paid, hops=["Barrow"])
    assert way.hop == "Barrow" and way.sold["Reeves's muntjac", "Barrow"] > 2000
    assert [s.place for s in way.plan.stops][-3:] == ["Amis Village", "Barrow", "Dene Village"]


def test_nothing_changes_when_no_price_is_known_or_the_supplies_do_not_last():
    assert best({}).more == {} and not best({}).sold
    assert best(PAID, can_sail=lambda p: False).more == {}


def test_the_mission_sells_down_to_what_the_later_stages_take():
    way = best({**PAID, "Reeves's muntjac": {"Barrow": 90_000}}, hops=["Barrow"])
    record = {"grades": {}, "two_days": None, "kept_days": 7}
    cmd = NS(tail_kind="sail", tail_value="Suez", supply_days=None, gift_gems=0, bazaar=False, boom=False)
    for i, port, good in ((1, "Banjarmasin", "Guinea Pig"), (2, "Barrow", "Reeves's muntjac")):
        legs = {t.id: t for t in stage_mission(cmd, {"to": "Port Said"}, way.plan, i, record).subtasks}
        assert f"gather:{port}" in legs
        assert 294 <= legs["sell_surplus"].params["keep_qty"][good] <= 294 * 1.15 + 1
    assert legs["gather:Barrow"].params["orders"] == {}


def test_leftovers_are_bartered_unless_a_later_stage_needs_them():
    record = {"grades": {}, "two_days": None, "kept_days": 7}
    stage = lambda p, i: stage_mission(NS(supply_days=None, gift_gems=0, tail_kind="none", tail_value=""),
                                       {"to": "Port Said"}, p, i, record).chain.leftovers
    assert stage(plan(), 0) and stage(plan(), 1)
    shared = plan()
    shared.stages[1] = Stage(Offer("Reeves's muntjac", "Bororó Village", 832, MUNTJAC.materials, 7), 1)
    assert not stage(shared, 0)                                          # its rounds are one budget for the day


def test_a_call_to_sell_only_sails_there():
    way = best({**PAID, "Reeves's muntjac": {"Barrow": 90_000}}, hops=["Barrow"])
    mission = stage_mission(NS(supply_days=None, gift_gems=0), {"to": "Port Said"}, way.plan, 2,
                            {"grades": {}, "two_days": None, "kept_days": 7})
    mission._from = "Tainan"
    mission.days_fn = None
    steps = mission._runner_for(next(t for t in mission.subtasks if t.id == "gather:Barrow"))
    assert [type(s).__name__ for s in steps] == ["_VoyageStep"]


# ── the prices ───────────────────────────────────────────────────────────────

def _tile(name, price, index):
    return NS(name=name, sell_price=price, index_pct=index)


def test_every_sell_page_teaches_a_price():
    prices.keep([_tile("Guinea Pig", 53_692, 100), _tile("Pig", 0, 108), _tile("Goat", 2095, None)], "Jakarta")
    prices.keep([_tile("Guinea Pig", 53_692, 100)], "Jakarta")           # the same page again
    prices.keep([_tile("Guinea Pig", 84_090, 150)], "Banjarmasin")       # at a bazaar
    assert len(prices.PRICES.rows()) == 2
    assert prices.expected("Guinea Pig", "Banjarmasin") == 56_060
    assert prices.expected("Guinea Pig", "Barrow") == 53_692             # not seen there: the least elsewhere
    assert not prices.seen_at("Guinea Pig", "Barrow") and prices.expected("Pipe", "Suez") is None
