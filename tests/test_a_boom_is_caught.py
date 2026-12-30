"""Price a boom, decide, and sail for it: from a port's market or a village's barter
(user, 2026-12-27). Offline: a clock, and the results the dispatcher would hand back."""
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from brain import boom_catch as bc
from brain.activities.market import SellHold
from brain.activities.world_map import CheckForBoom, ReadBoomOffer, WorldMapActivity
from brain.barter_command import parse_barter_command
from brain.boom_runner import DONE, FAILED, MIN_INDEX, BoomSale, BoomStillOn
from brain.boom_watch import KST
from brain.dispatcher import BLOCKED, FINISHED, UNREAD, WORKING, ActivityResult
from brain.mission import MissionTail, Opportunity, SubTask, build_barter_graph
from brain.mission_runner import MissionRunner
from brain.sea_distance import port_position
from vision import boom_reader as br

NOON = datetime(2026, 12, 28, 12, 0, tzinfo=KST)
FRAMES = Path("tests/stage_suite/frames")
NOTICE, SOURCE = FRAMES / "map_booming_notice_window.png", FRAMES / "map_good_source_village.png"
TRADE = FRAMES / "map_trade_tab_booming_notice.png"
real = pytest.mark.skipif(not (NOTICE.exists() and SOURCE.exists() and TRADE.exists()),
                          reason="captured frames not present")


def el(label, cx, cy):
    return NS(label=label, cx=cx, cy=cy)


def finished(**observed):
    return ActivityResult(FINISHED, observed)


MAP = [el("Booming Notice", 1932, 792), el("icon", 2318, 791)]
WINDOW = [el("Booming Notice", 1200, 133), el("icon", 2051, 134), el("Unit Sales Cost", 1690, 206),
          el("Valhomas", 1100, 283), el("icon", 1207, 282), el("526,308", 1703, 275),
          el("540,000", 1703, 335), el("Valhomas", 514, 403), el("20,401", 2281, 311)]
SOURCES = [el("Booming Notice", 1200, 133), el("Source", 1200, 192), el("icon", 2044, 193),
           el("icon", 2318, 206)]


class TestTheWindows:
    def test_the_price_and_the_pin_are_on_the_goods_own_row(self):
        o = br.read_offer(WINDOW, "valhomas")
        assert (o.low, o.high, o.pin) == (526308, 540000, (1207, 282))
        assert br.read_offer(WINDOW, "Ginger") is None

    def test_open_read_open_read_close_close(self):
        act, taps = WorldMapActivity(capture_fn=lambda: object()), []
        act._tap_at = lambda x, y: taps.append((x, y))
        goal = ReadBoomOffer("Valhomas")

        def step(els, kinds=None):
            with mock.patch("vision.omniparser.parse_fast_cached", return_value=els), \
                 mock.patch("actions.village_remote_reader.read_material_sources_by_kind_frame",
                            return_value=kinds or {}):
                return act._read_the_boom_offer(goal)

        assert step(MAP).status == WORKING and step(WINDOW).status == WORKING
        assert step(SOURCES).status == UNREAD and len(taps) == 2           # unread is not "nowhere"
        assert step(SOURCES, {"village": ["Sinhalese Village"]}).status == WORKING
        assert step(WINDOW).status == WORKING
        res = step(MAP)
        assert res.observed["offer"] == {"good": "Valhomas", "low": 526308, "high": 540000,
                                         "ports": [], "villages": ["Sinhalese Village"]}
        assert taps == [(2318, 791), (1207, 282), (2044, 193), (2051, 134)]

    @real
    def test_the_real_windows(self):
        from PIL import Image
        from actions.village_remote_reader import read_material_sources_by_kind_frame
        from vision.omniparser import parse_fast_cached
        trade, notice, source = (Image.open(p).convert("RGB") for p in (TRADE, NOTICE, SOURCE))
        assert br.window_open(parse_fast_cached(trade)) is None
        assert br.notice_arrow(parse_fast_cached(trade)).cx > 2250
        els = parse_fast_cached(notice)
        o = br.read_offer(els, "Valhomas")
        assert br.window_open(els) == "notice" and (o.low, o.high) == (526308, 526308)
        assert abs(o.pin[0] - 1207) < 15 and abs(br.close_x(els, "notice").cx - 2050) < 15
        els = parse_fast_cached(source)
        assert br.window_open(els) == "source" and abs(br.close_x(els, "source").cx - 2044) < 15
        assert [v.lower() for v in read_material_sources_by_kind_frame(source)["village"]] \
            == ["sinhalese village"]


def test_an_index_over_a_thousand_is_read_whole():
    from vision import market_reader as mr
    for text in ("1,450%", "1.450%", "1450%", "1,450 %"):
        assert mr._classify_token(text, 100) == "index_pct" and mr._index_value(text) == 1450
    assert mr._classify_token("97%", 100) == "index_pct"
    from PIL import Image
    cell = NS(rel_region=lambda *_a: (0, 0, 50, 20))
    for text, index in (("1,450%", 1450), ("1900%", 1900), ("99%", 99), ("190%", 190)):
        with mock.patch("vision.ocr._get_reader", return_value=NS(readtext=lambda *_a, **_k: [text])):
            assert mr._recover_cell_index(Image.new("RGB", (60, 30)), cell) == index


class TestLookingAgainBeforeTheLastVoyage:
    def _runner(self, **kw):
        return BoomStillOn("Jeju", "Valhomas", clock=lambda: NOON + timedelta(minutes=50), **kw)

    BOOM = {"port": "Jeju", "good": "Valhomas", "left": 80}

    def test_still_on_and_enough_left_is_sailed_for(self):
        r = self._runner(days=10)
        assert isinstance(r.next_goal(None, None), CheckForBoom)
        assert r.next_goal(finished(boom=self.BOOM), None) is None and r.status == DONE

    @pytest.mark.parametrize("boom", [None, {**BOOM, "good": "Ginger"}, {**BOOM, "port": "Riga"},
                                      {**BOOM, "left": 8}])
    def test_over_or_nearly_so_keeps_the_goods(self, boom):
        r = self._runner(days=10)
        r.next_goal(None, None)
        assert r.next_goal(finished(boom=boom), None) is None
        assert r.status == FAILED and "stays aboard" in r.reason

    def test_a_fleet_at_a_village_is_taken_to_a_harbour_first(self):
        harbour = mock.Mock()
        harbour.next_goal.side_effect = ["sail to Kochi", "sail to Kochi", None]
        r = self._runner(days=10, harbour=harbour)
        r.next_goal(None, None)
        assert r.next_goal(finished(boom=None), None) == "sail to Kochi" and r.status == "running"
        assert r.next_goal(ActivityResult(WORKING, {}), None) == "sail to Kochi"
        assert r.next_goal(finished(), None) is None and r.status == FAILED

    def test_a_notice_nobody_could_read_is_not_the_end_of_it(self):
        r = self._runner()
        r.next_goal(None, None)
        assert r.next_goal(ActivityResult(BLOCKED, {}), None) is None and r.status == DONE


class TestTheSale:
    def test_only_the_good_and_only_at_a_booms_price(self):
        s = BoomSale("Jeju", "Valhomas")
        assert s.next_goal(None, None) == SellHold(only=("Valhomas",), min_index=MIN_INDEX)
        assert s.next_goal(finished(sold=["Valhomas"]), None) is None and s.status == DONE

    def test_the_ordinary_price_keeps_it_aboard(self):
        s = BoomSale("Jeju", "Valhomas")
        s.next_goal(None, None)
        assert s.next_goal(finished(sold=[]), None) is None
        assert s.status == FAILED and "stays aboard" in s.reason


class TestTheCommand:
    def test_the_boom_is_an_ending_of_its_own(self):
        text = "barter Valhomas at Sinhalese Village, and sail to Jeju and sell at the boom, " \
               "carrying 12 days of supply"
        cmd = parse_barter_command(text)
        assert cmd.boom and not cmd.bazaar and cmd.tail_value == "Jeju" and cmd.describe() == text
        opp = Opportunity(kind="seasonal_barter", good="Valhomas", sell_port="Jeju",
                          village="Sinhalese Village", rounds=7, recipe=None)
        plan = NS(purchases={"Kochi": {"Salt": 10}}, needs={"Salt": 10})
        last = build_barter_graph(opp, plan, MissionTail("sail", "Jeju", "Jeju", boom=True))[-1]
        assert last.id == "sail_to_sell" and last.params["boom"] and not last.params["bazaar"]


class TestTheDecision:
    BOOM = {"port": "Riga", "good": "Ginger", "low": 1450, "high": 1900, "left": 97}
    OFFER = {"good": "Ginger", "low": 400_000, "high": 400_000, "ports": ["Visby"], "villages": []}

    def _catch(self, boom=None, offer=None, at="Gdansk", minutes=5, dry_run=True, unfinished=None,
               hold=None, **kw):
        with mock.patch("brain.mission_progress.current", return_value=unfinished), \
             mock.patch("brain.barter_command._last_known_hold", return_value=hold or {}), \
             mock.patch("memory.observed_facts.recall", return_value=(5401, 10.0)):
            return bc.catch({**self.BOOM, **(boom or {})}, {**self.OFFER, **(offer or {})}, at,
                            dry_run=dry_run, clock=lambda: NOON + timedelta(minutes=minutes), **kw)

    def test_a_good_sold_close_by_is_worth_it_and_a_dry_run_only_says_so(self):
        with mock.patch("brain.run_goal.run_task") as run:
            r = self._catch()
        assert r["ok"] and not r["sailed"] and "fill the hold (about 4536)" in r["reason"]
        assert not run.called

    @pytest.mark.parametrize("change, why", [
        (dict(offer={"low": 70_000, "high": 310_000}), "under 300,000"),
        (dict(minutes=85), "past the 90"),
        (dict(boom={"left": 5}, minutes=62), "5% is left"),
        (dict(at="Nagasaki", minutes=55), "past the 90"),
        (dict(at=None), "cannot measure"),
        (dict(offer={"ports": []}), "no source"),
        (dict(offer={"ports": ["Riga"]}), "no source"),
        (dict(unfinished={"village": "Mura"}), "unfinished"),
        (dict(minutes=330), "nobody knows when it started"),
        (dict(hold={"holiday cookie": 5000}), "profit would be about")])
    def test_reasons_to_stay_home(self, change, why):
        with mock.patch("brain.run_goal.run_task") as run:
            r = self._catch(dry_run=False, **change)
        assert not r["ok"] and not r["sailed"] and why in r["reason"] and not run.called

    def test_a_canal_splits_a_voyage_in_two(self):
        # Pearl for Stockholm, live 2026-12-28: Panama out and back is four legs, not two.
        gdansk, atuona, stockholm = map(port_position, ("Gdansk", "Atuona", "Stockholm"))
        days, legs = bc._way(gdansk, atuona, stockholm)
        assert legs == 4 and 60 < days < 75
        assert bc._way(gdansk, port_position("Riga"), stockholm)[1] == 2
        assert bc._way(gdansk, None, stockholm) is None

    def test_the_port_mission_buys_looks_again_sails_and_sells(self):
        seen = {}

        def run_task(mission, max_ticks):
            seen["mission"] = mission
            return NS(status="done")
        with mock.patch("brain.run_goal.run_task", side_effect=run_task):
            r = self._catch(dry_run=False, hold={"iron": 300})
        assert r == {"ok": True, "sailed": True, "reason": "sold at the boom in Riga"}
        m = seen["mission"]
        assert "iron" in m.keep                                  # making room must not sell it
        buy, sell = m.subtasks
        steps = m._runner_for(buy)
        hold = steps[-1].goal
        assert steps[0].destination == "Visby" and hold.fill and hold.orders == {"Ginger": 5401}
        # Time to sail: the 90 minutes less the voyage to Riga, a leg of 7 and a few days.
        assert timedelta(minutes=70) < hold.until - NOON < timedelta(minutes=83)
        buy.done, m._from = True, "Visby"
        look, sail, sale = m._runner_for(sell)
        assert isinstance(look, BoomStillOn) and look.harbour is None and 0 < look.days < 5
        assert sail.destination == "Riga" and isinstance(sale, BoomSale)

    def test_a_mission_that_filled_nothing_does_not_sail(self):
        for aboard, status in (({}, "failed"), ({"ginger": 970}, "running")):
            leg = SubTask("gather:Visby", "gather", "Visby", params={"orders": {"Ginger": 5401}, "fill": True})
            m = MissionRunner(subtasks=[leg], coords={}, good="Ginger", village="")
            m._leg, m._runner, m._materials_aboard = leg, NS(status=DONE, reason=""), aboard
            m._finish_leg()
            assert m.status == status

    def _village(self, dry_run=False, hold=None, output=4606, route=("Colombo",), low=526_308,
                 result=None):
        asked = {}

        def run(text, worth):
            asked["text"] = text
            asked["why"] = worth(NS(output_qty=output), NS(keep={"Salt": 1}, gather_route=list(route)))
            return result or ({"ok": True} if asked["why"] is None
                              else {"ok": False, "step": "worth", "reason": asked["why"]})
        with mock.patch("brain.barter_command.run_barter_command", side_effect=run):
            r = self._catch(boom={"port": "Jeju", "good": "Valhomas"}, at="Kochi", hold=hold,
                            offer={"ports": [], "villages": ["Sinhalese village"], "low": low},
                            dry_run=dry_run)
        return r, asked

    def test_a_village_good_goes_through_the_ordinary_barter(self):
        r, asked = self._village(route=("Kochi",))
        assert r["ok"] and r["sailed"] and asked["why"] is None
        assert parse_barter_command(asked["text"]).boom

    def test_and_is_refused_before_anything_is_bought(self):
        assert "dry run" in self._village(dry_run=True, route=("Kochi",))[0]["reason"]
        assert "profit" in self._village(route=("Kochi",), output=600)[0]["reason"]
        assert "past the 90" in self._village(route=("London",))[0]["reason"]
        r, _ = self._village(route=("Kochi",), hold={"holiday cookie": 900})
        assert "holiday cookie is aboard" in r["reason"] and not r["sailed"]

    def test_a_mission_that_stopped_on_the_way_has_sailed(self):
        r, _ = self._village(route=("Kochi",), result={"ok": False, "step": "mission", "reason": "x"})
        assert r["sailed"] and not r["ok"]
