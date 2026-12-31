"""Sail there early, wait in port, and sell only while the bazaar is on (user, 2026-12-27).

Offline: the world is a clock and the results the dispatcher would hand back.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from brain.activities.market import LookAtGood, MarketActivity, SellHold
from brain.activities.port import PortActivity, WaitAshore
from brain.activities.world_map import ReadEventSchedule, WorldMapActivity
from brain.barter_command import parse_barter_command
from brain.bazaar_runner import DONE, FAILED, BazaarSale
from brain.dispatcher import BLOCKED, FINISHED, UNREAD, WORKING, ActivityResult
from brain.intents import to_intent
from brain.mission import MissionTail, Opportunity, build_barter_graph

KST = timezone(timedelta(hours=9))
OPENS = datetime(2026, 12, 28, 13, 0, tzinfo=KST)
CLOSES = OPENS + timedelta(hours=1)
FRAME = Path("tests/stage_suite/frames/map_trade_event_schedule_gdansk.png")


def event(city="Gdansk", goods="Luxuries", start=OPENS, end=CLOSES, kind="Bazaar"):
    return NS(kind=kind, goods=goods, city=city, start=start, end=end)


def done(**observed):
    return ActivityResult(FINISHED, observed)


class World:
    """The runner, up to the schedule, `before` the bazaar opens."""

    def __init__(self, before=timedelta(minutes=20), events=None, port="Gdańsk"):
        self.now = (OPENS - before).astimezone(timezone.utc)
        self.sale = BazaarSale(port=port, good="Holiday Cookie", clock=lambda: self.now)
        assert self.sale.next_goal(None, None) == LookAtGood("Holiday Cookie")
        assert isinstance(self.say(category="Luxuries", index=98), ReadEventSchedule)
        self.goal = self.say(events=[event()] if events is None else events)

    def say(self, **observed):
        return self.sale.next_goal(done(**observed), None)


class TestTheRunner:
    def test_it_waits_for_the_opening_and_then_sells_at_bazaar_prices(self):
        w = World()
        assert isinstance(w.goal, WaitAshore)
        assert 0 < w.goal.until - OPENS.timestamp() < 120
        w.now = OPENS + timedelta(minutes=1)
        assert w.say() == SellHold(only=("Holiday Cookie",), min_index=150)
        assert w.say(sold=["Holiday Cookie"]) is None and w.sale.status == DONE

    def test_a_bazaar_already_open_is_sold_into_at_once(self):
        assert isinstance(World(before=timedelta(minutes=-5)).goal, SellHold)

    def test_a_price_not_up_yet_is_looked_at_again_until_the_window_closes(self):
        w = World(before=timedelta(minutes=-5))
        w.now = OPENS + timedelta(minutes=5)
        assert isinstance(w.say(sold=[], index=99), WaitAshore)
        w.now = OPENS + timedelta(minutes=7)
        assert isinstance(w.say(), SellHold)
        w.now = CLOSES - timedelta(seconds=30)
        assert w.say(sold=[], index=99) is None
        assert w.sale.status == FAILED and "closed" in w.sale.reason

    @pytest.mark.parametrize("events", [
        [], [event(city="Riga")], [event(goods="Spices")], [event(kind="Festival")],
        [event(start=None, end=None)],
        [event(start=OPENS - timedelta(hours=3), end=OPENS - timedelta(hours=2))]])
    def test_with_no_bazaar_for_it_the_goods_stay_aboard(self, events):
        w = World(events=events)
        assert w.goal is None and w.sale.status == FAILED and "unsold" in w.sale.reason

    def test_one_more_than_three_hours_off_is_not_waited_for(self):
        assert World(before=timedelta(hours=3, minutes=5)).goal is None
        assert isinstance(World(before=timedelta(hours=2, minutes=55)).goal, WaitAshore)

    def test_the_soonest_of_two_is_the_one(self):
        w = World(events=[event(start=OPENS + timedelta(hours=1), end=CLOSES + timedelta(hours=1)),
                          event()])
        assert w.goal.until < CLOSES.timestamp()

    def test_a_refusal_keeps_the_goods_and_a_step_under_way_is_asked_again(self):
        w = World()
        assert w.sale.next_goal(ActivityResult(WORKING, {}), None) is w.goal
        assert w.sale.next_goal(ActivityResult(BLOCKED, {}, detail="no market"), None) is None
        assert w.sale.status == FAILED and "no market" in w.sale.reason


class TestTheCommand:
    TEXT = "barter Holiday Cookie at Svear Village, and sail to Gdansk{}, carrying 12 days of supply"

    def test_the_bazaar_is_asked_for_in_words_and_never_assumed(self):
        with_it = parse_barter_command(self.TEXT.format(" and sell at the bazaar"))
        assert (with_it.tail_kind, with_it.tail_value, with_it.supply_days, with_it.bazaar) \
            == ("sail", "Gdansk", 12.0, True)
        assert parse_barter_command(with_it.describe()) == with_it
        without = parse_barter_command(self.TEXT.format(""))
        assert without.tail_value == "Gdansk" and not without.bazaar
        assert parse_barter_command(self.TEXT.format(" but do not sell it")).tail_kind == "sail_only"

    def _graph(self, bazaar):
        opp = Opportunity(kind="seasonal_barter", good="Holiday Cookie", sell_port="Gdansk",
                          village="Svear Village", rounds=7, recipe=None)
        plan = NS(purchases={"Bremen": {"Flour": 10}}, needs={"Flour": 10})
        return build_barter_graph(opp, plan, MissionTail("sail", "Gdansk", "Gdansk", bazaar=bazaar))

    def test_a_bazaar_mission_has_no_ordinary_sale_after_it(self):
        assert [t.id for t in self._graph(False)][-2:] == ["sail_to_sell", "sell"]
        last = self._graph(True)[-1]
        assert last.id == "sail_to_sell" and last.params["bazaar"]

    def test_the_mission_ends_its_voyage_with_the_bazaar_sale(self):
        from brain.mission_runner import MissionRunner
        leg = self._graph(True)[-1]
        m = MissionRunner(subtasks=[leg], coords={}, good="Holiday Cookie", village="Svear Village")
        sale = list(m._runner_for(leg))[-1]
        assert isinstance(sale, BazaarSale) and (sale.port, sale.good) == ("Gdansk", "Holiday Cookie")


class TestTheSellPage:
    def _good(self, name="Holiday Cookie", index=98, category="Luxuries"):
        return NS(name=name, index_pct=index, category=category, owned_qty=4606, tap_x=10, tap_y=20,
                  profit_per_unit=300, sell_price=400, buy_price=None)

    def _work(self, goal, goods, commit=None):
        taps = []
        act = MarketActivity(port_fn=lambda: "Gdansk", context_fn=lambda *_: "sell_page",
                             capture_fn=lambda: "frame", tap_fn=lambda x, y: taps.append((x, y)),
                             omni_fn=lambda f: [])
        with mock.patch("actions.sell_goods._sell_page", return_value=goods), \
             mock.patch("actions.sell_goods._find_sell_commit", return_value=commit), \
             mock.patch("actions.sell_goods.select_sellable", side_effect=lambda g, *a: list(g)), \
             mock.patch("vision.market_reader.sell_page_can_have_more_below", return_value=False), \
             mock.patch("actions.market_actions.tap_the_award_chest", return_value=None):
            return act.work(goal, NS(state="sub_menu:sell", port="Gdansk", frame="frame")), taps

    SALE = SellHold(only=("Holiday Cookie",), min_index=150)

    def test_an_ordinary_price_is_not_sold_at(self):
        res, taps = self._work(self.SALE, [self._good(index=98)])
        assert res.status == FINISHED and not res.observed["sold"] and taps == []

    def test_a_bazaar_price_is(self):
        res, taps = self._work(self.SALE, [self._good("Flour", 211), self._good(index=211)])
        assert res.status == WORKING and taps == [(10, 20)] and res.observed["staged"] == ["Holiday Cookie"]

    def test_an_index_nobody_could_read_is_looked_at_again_and_never_sold_at(self):
        res, taps = self._work(self.SALE, [self._good(index=None)])
        assert res.status == WORKING and taps == []

    def test_an_ordinary_sale_asks_no_index(self):
        _res, taps = self._work(SellHold(), [self._good(index=98)])
        assert taps == [(10, 20)]

    def test_the_look_reports_the_category_and_touches_nothing(self):
        res, taps = self._work(LookAtGood("Holiday Cookie"), [self._good()], commit=NS(cx=1, cy=1))
        assert res.status == FINISHED and taps == []
        assert (res.observed["category"], res.observed["index"]) == ("Luxuries", 98)
        assert self._work(LookAtGood("Holiday Cookie"), [self._good("Flour")])[0].status == BLOCKED


class TestWaitingInPort:
    def test_it_asks_to_be_woken_and_says_when_it_is_time(self):
        with mock.patch("brain.activities.port.time.time", return_value=1000.0):
            here = NS(state="port_overworld", port="Gdansk")
            soon = PortActivity().work(WaitAshore(1090.0), here)
            assert (soon.status, soon.observed["checkback_s"]) == (WORKING, 90.0)
            assert PortActivity().work(WaitAshore(9000.0), here).observed["checkback_s"] == 600.0
            assert PortActivity().work(WaitAshore(999.0), here).status == FINISHED

    def test_from_the_market_or_the_map_it_goes_out_to_the_port_first(self):
        goal = WaitAshore(0.0)
        assert to_intent(goal, NS(state="sub_menu:sell")).name == "EXIT_BUILDING"
        assert to_intent(goal, NS(state="world_map")).name == "CLOSE_WORLD_MAP"
        assert to_intent(goal, NS(state="port_overworld")) is None


class TestTheScheduleIsOpenedReadAndClosed:
    def _map(self, elements, events=("a bazaar",)):
        taps = []
        act = WorldMapActivity(context_fn=lambda _s: "map_open", require_tab_fn=lambda t: True,
                               capture_fn=lambda: object(), read_events_fn=lambda: list(events))
        act._tap_at = lambda x, y: taps.append((x, y))
        self._p = mock.patch("vision.omniparser.parse_fast_cached", return_value=elements)
        return act, taps

    def test_the_map_presses_the_button_and_the_card_is_read_and_closed(self):
        act, taps = self._map([NS(label="Trade Event", cx=250, cy=920)])
        here = NS(state="world_map", frame=object())
        card = NS(actions=[NS(label="OK", bbox=(1100, 900, 1300, 960))])
        with self._p, mock.patch("vision.trade_event_reader.schedule_dialog_present", return_value=True):
            assert act.work(ReadEventSchedule(), here).status == WORKING and taps == [(250, 920)]
            assert act.on_dialog(card, ReadEventSchedule()).status == WORKING
            assert taps[-1] == (1200, 930)
            res = act.work(ReadEventSchedule(), here)
            assert res.status == FINISHED and res.observed["events"] == ["a bazaar"]
            assert act.work(ReadEventSchedule(), here).status == WORKING      # next time, read afresh

    def test_a_village_panel_is_left_open_and_the_tab_alone(self):
        """The button is in the clear beside it; changing tabs shut the panel (user, 2026-12-31)."""
        act, taps = self._map([NS(label="Trade Event", cx=250, cy=920)])
        tabs = []
        act._require_tab, act._context_fn = (lambda t: tabs.append(t) or True), None
        act._classify = lambda _s: "village_info_barter"
        with self._p:
            assert act.work(ReadEventSchedule(), NS(state="world_map", frame=object())).status == WORKING
        assert taps == [(250, 920)] and tabs == []

    def test_no_button_and_no_rows_are_looked_at_again(self):
        act, taps = self._map([], events=())
        with self._p, mock.patch("vision.trade_event_reader.schedule_dialog_present", return_value=True):
            assert act.work(ReadEventSchedule(), NS(state="world_map", frame=object())).status == UNREAD
            assert act.on_dialog(NS(actions=[]), ReadEventSchedule()).status == UNREAD
        assert taps == []


@pytest.mark.skipif(not FRAME.exists(), reason="captured frame not present")
def test_the_real_schedule_lists_tonights_bazaar():
    from PIL import Image
    from vision.trade_event_reader import read_trade_events
    events = read_trade_events(Image.open(FRAME).convert("RGB"))
    assert [e.city for e in events][:3] == ["Kolkata", "Gdansk", "Macau"]
    ours = events[1]
    assert (ours.goods, ours.start, ours.end) == ("Luxuries", OPENS, CLOSES)
