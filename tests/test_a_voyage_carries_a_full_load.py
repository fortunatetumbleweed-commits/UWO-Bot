"""More rounds on the way to the last good, and the rest sold at a port on the way (user, 2027-01-01: "it will be
better for it to carry a full load while the voyage permits"). The amounts are those of that day's Pipe run."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from brain import prices, voyage_planner as vp
from brain.barter_chain import ChainPlan, Offer, Stage, Stop
from brain.activities.sea import ArriveAshore
from brain.activities.world_map import ReadCargoPrices, WorldMapActivity
from brain.barter_chain_command import stage_mission
from brain.dispatcher import BLOCKED, FINISHED, WORKING, ActivityResult
from brain.sail_runner import SailRunner
from vision.region_detectors.city_info import CargoPage, CityInfo, read_cargo_page, read_city_info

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


# ── what the cargo sells for at a port in range, on the world map ────────────

FRAME = Path(__file__).parent / "stage_suite" / "frames" / "map_city_info_cargo_korf.png"
GOODS = ("Guinea Pig", "Reeves's muntjac")


class _Korf:
    """The map as the bot taps it: Korf's card on its Base tab, and what each tap brings up."""

    def __init__(self, monkeypatch, rows, in_range=True):
        self.page, self.rows, self.in_range, self.taps = None, rows, in_range, []
        self.act = WorldMapActivity(capture_fn=lambda: self)
        self.act._tap_at = self._tap
        self.act._scroll_trade_list = lambda: self.taps.append("scroll") or self.rows.append(
            ("Reeves'$ muntjac", 102, 18_448)) or True
        self.act._steering = NS(step=self._steer)
        monkeypatch.setattr("vision.omniparser.parse_fast_cached", lambda *_a, **_k: [])
        monkeypatch.setattr("vision.region_detectors.city_info.read_city_info", lambda *_a: self.page and CityInfo(
            port="Korf", invest_tab=(2283, 278), close=(2327, 147)))
        monkeypatch.setattr("vision.region_detectors.city_info.read_cargo_page", lambda *_a: CargoPage(
            (2009, 278), (2077, 350) if self.page != "base" and self.in_range else None, self.page == "cargo",
            tuple(self.rows) if self.page == "cargo" else ()))

    def _steer(self, *_a):
        self.page = "base"
        return ActivityResult(WORKING, {"did": "tapped Korf"})

    def _tap(self, x, y):
        self.taps.append((x, y))
        self.page = {(2009, 278): "trade", (2077, 350): "cargo", (2327, 147): None}[x, y]

    def read(self):
        for n in range(12):
            res = self.act._read_the_cargo_prices(ReadCargoPrices("Korf", GOODS))
            if res.status == FINISHED:
                return res.observed["prices"]
        pytest.fail("it never finished")


def test_the_cargo_page_is_opened_read_and_closed(monkeypatch):
    k = _Korf(monkeypatch, [("Goose", 92, 572), ("Guinea Pig", 102, 77_429)])
    assert k.read() == {"Guinea Pig": (77_429, 102), "Reeves's muntjac": (18_448, 102)}
    assert k.taps == [(2009, 278), (2077, 350), "scroll", (2327, 147)] and k.page is None
    assert prices.expected("Guinea Pig", "Korf") == round(77_429 / 1.02)
    assert prices.seen_at("Reeves's muntjac", "Korf") and not prices.seen_at("Goose", "Korf")


def test_a_port_out_of_range_is_closed_again(monkeypatch):
    k = _Korf(monkeypatch, [], in_range=False)
    assert k.read() == {} and k.page is None and len(k.taps) <= 5
    assert prices.PRICES.rows() == []


def test_the_look_waits_until_a_long_voyage_is_under_way():
    sea = lambda eta, speed=28.0: ActivityResult(WORKING, {"supply_days": 20, "eta_days": eta, "speed": speed})
    at_sea = NS(state="sea", port=None)
    for eta, speed, looks in ((9, 28.0, True), (9, 0.0, False), (3, 28.0, False)):
        sail = SailRunner("Dene Village", kind="village", prices_at=(("Barrow", GOODS), ("Korf", GOODS)))
        sail._course_set = sail._seen_sea = True
        assert isinstance(sail.next_goal(None, at_sea), ArriveAshore)
        goal = sail.next_goal(sea(eta, speed), at_sea)
        assert isinstance(goal, ReadCargoPrices) is looks
    sail = SailRunner("Dene Village", kind="village", prices_at=(("Barrow", GOODS), ("Korf", GOODS)))
    sail._course_set = sail._seen_sea = True
    sail.next_goal(None, at_sea)
    on_the_map = NS(state="world_map", port=None)
    first = sail.next_goal(sea(9), at_sea)
    assert first.where == "Barrow" and sail.next_goal(ActivityResult(WORKING, {}), on_the_map) is first
    assert isinstance(sail.next_goal(ActivityResult(BLOCKED, {}), on_the_map), ArriveAshore)   # and sails on
    assert sail.next_goal(sea(9), at_sea).where == "Korf"
    assert isinstance(sail.next_goal(ActivityResult(FINISHED, {}), on_the_map), ArriveAshore)
    assert isinstance(sail.next_goal(sea(9), at_sea), ArriveAshore)


def test_the_last_stage_looks_up_the_ports_before_its_village():
    from brain.barter_chain_command import _prices_to_look_up
    from brain.sea_distance import ice_open
    with ice_open():
        assert _prices_to_look_up(plan(), 2) == (("Barrow", GOODS), ("Korf", GOODS))
        assert _prices_to_look_up(plan(), 1) == ()
        prices.keep([_tile(g, 50_000, 100) for g in GOODS], "Korf")
        assert _prices_to_look_up(plan(), 2) == (("Barrow", GOODS),)


@pytest.mark.skipif(not FRAME.exists(), reason="captured frame not present")
def test_the_real_page():
    from PIL import Image
    from vision.omniparser import parse_fast_cached
    frame = Image.open(FRAME).convert("RGB")
    els = parse_fast_cached(frame)
    page = read_cargo_page(frame, els, read_city_info(frame, els))
    assert page.cargo_lit and ("Guinea Pig", 102, 77_429) in page.rows and ("Ebony", 93, 7_692) in page.rows
    assert len(page.rows) == 6
