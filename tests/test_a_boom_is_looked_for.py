"""Is a boom on, where, and could the fleet have caught it (user, 2026-12-27)? Offline."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

import run_boom
from brain import boom_watch as bw
from brain.activities.world_map import CheckForBoom, WorldMapActivity
from brain.dispatcher import FINISHED, UNREAD, WORKING
from vision.boom_reader import read_boom, read_notice

FRAMES = Path("tests/stage_suite/frames")
MAP, CARD = FRAMES / "map_boom_notice_jeju.png", FRAMES / "map_city_info_booming_jeju.png"
real = pytest.mark.skipif(not (MAP.exists() and CARD.exists()), reason="captured frames not present")


def el(label, cx, cy):
    return NS(label=label, cx=cx, cy=cy)


NOTICE = el("Valhomas Boom occurred in Jeju", 1235, 131)
PRICES = [el("Booming", 2268, 671), el("icon", 1829, 736), el("Valhomas", 2080, 734),
          el("1,450%~1,900%", 2228, 738), el("Remaining Purchase Quantity ?", 2077, 800),
          el("53%", 2300, 800)]


class TestReading:
    def test_the_notice_names_the_good_and_the_port(self):
        n = read_notice([el("Port", 1, 1), el("Sichuan Pepper Boom occurred in Sao Tome.", 9, 8)])
        assert (n.good, n.port, n.cx, n.cy) == ("Sichuan Pepper", "Sao Tome", 9, 8)
        assert read_notice([el("Festival occurred in Jeju", 1, 1)]) is None

    def test_the_card_gives_the_price_and_what_is_left(self):
        b = read_boom(PRICES)
        assert (b.good, b.low, b.high, b.left) == ("Valhomas", 1450, 1900, 53)

    def test_a_card_that_is_not_booming_has_none_and_an_unread_amount_is_not_a_zero(self):
        assert read_boom(PRICES[1:]) is None
        assert read_boom(PRICES[:-1]).left is None


class TestTheMap:
    def _step(self, act, els, context="map_open", port=None):
        act._context = lambda *_a, **_k: context
        with mock.patch("vision.omniparser.parse_fast_cached", return_value=els), \
             mock.patch("vision.region_detectors.city_info.read_city_info",
                        return_value=port and NS(port=port)):
            return act._look_for_a_boom(CheckForBoom())

    def _map(self):
        act, taps = WorldMapActivity(capture_fn=lambda: object()), []
        act._tap_at = lambda x, y: taps.append((x, y))
        return act, taps

    def test_the_notice_is_tapped_once_and_the_card_read(self):
        act, taps = self._map()
        assert self._step(act, [NOTICE]).status == WORKING and taps == [(1235, 131)]
        res = self._step(act, [NOTICE] + PRICES, port="Jeju")
        assert res.status == FINISHED and len(taps) == 1
        assert res.observed["boom"] == {"port": "Jeju", "good": "Valhomas", "low": 1450,
                                        "high": 1900, "left": 53}

    def test_an_amount_the_whole_frame_lost_is_read_up_close(self):
        act, _ = self._map()
        with mock.patch("vision.boom_reader.read_left", return_value=100):
            res = self._step(act, [NOTICE] + PRICES[:-1], port="Jeju")
        assert res.status == FINISHED and res.observed["boom"]["left"] == 100

    def test_another_ports_card_is_not_the_answer(self):
        act, taps = self._map()
        assert self._step(act, [NOTICE] + PRICES, port="Riga").status == WORKING and len(taps) == 1

    def test_no_notice_is_looked_for_twice_and_nothing_is_tapped(self):
        act, taps = self._map()
        assert self._step(act, []).status == UNREAD
        res = self._step(act, [])
        assert res.status == FINISHED and res.observed == {"boom": None} and taps == []


class TestWhen:
    def test_the_slots_are_korean_and_end(self):
        at = lambda h, m: datetime(2026, 12, 28, h, m, tzinfo=bw.KST)
        assert bw.slot_of(at(12, 20)) == at(12, 0)
        assert bw.slot_of(at(12, 45)) is None and bw.slot_of(at(13, 5)) is None
        assert bw.slot_of(datetime.fromisoformat("2026-12-27T21:05:00-06:00")) == at(12, 0)

    def test_a_boom_started_at_the_last_slot_and_lasts_five_hours(self):
        at = lambda h, m: datetime(2026, 12, 28, h, m, tzinfo=bw.KST)
        assert bw.start_of(at(13, 50)) == at(12, 0) and bw.start_of(at(12, 1)) == at(12, 0)
        assert bw.start_of(at(17, 30)) is None and bw.start_of(at(3, 0)) is None

    def test_what_is_left_when_the_fleet_arrives(self):
        noon = datetime(2026, 12, 28, 12, 0, tzinfo=bw.KST)
        now, h = noon + timedelta(minutes=110), timedelta(hours=1)
        # Jeju: 44% left after 1h50, of which the 13:00 refresh took 5, so others bought 51.
        then = bw.left_on_arrival(noon, now, 44, now + h)
        assert round(then) == round(44 - 10 - 51 / (110 / 60))
        assert bw.left_on_arrival(noon, noon + h / 12, 100, noon + h / 2) == 100

    def test_too_late_by_the_clock_or_by_what_is_left(self):
        noon = datetime(2026, 12, 28, 12, 0, tzinfo=bw.KST)
        now = noon + timedelta(minutes=5)
        assert bw.too_late(noon, now, 98, days=20, legs=2) is None
        assert "past the 90" in bw.too_late(noon, now, 98, days=80, legs=2)
        half_past = noon + timedelta(minutes=30)
        assert "30% is left" in bw.too_late(noon, half_past, 30, days=20, legs=2)
        # The port takes the whole cargo while any is left (user, 2026-12-28).
        assert 0 < bw.left_on_arrival(noon, half_past, 55, half_past + bw.sailing_time(20, 2)) < 10
        assert bw.too_late(noon, half_past, 55, days=20, legs=2) is None
        assert bw.too_late(noon, now, None, days=20) is None

    def test_the_four_oclock_boom_is_given_longer(self):
        # Pearl for Stockholm by Panama, live 2026-12-28: turned down, with 43% still left at 06:15.
        def why(hour):
            start = datetime(2026, 12, 29, hour, 0, tzinfo=bw.KST)
            return bw.too_late(start, start + timedelta(minutes=11), 100, days=68, legs=4)
        assert why(4) is None
        assert "52 days" in why(12) and "past the 90" in why(12) and "past the 90" in why(20)


class TestStayingOffThePhone:
    GAME = "com.linegames.uwogl/com.epicgames.ue4.GameActivity"

    def _why(self, timed=True, runs="", window=GAME, touched=700_000):
        power = "" if touched is None else f"lastUserActivityTime=5 ({touched} ms ago)"
        with mock.patch("run_boom.subprocess.run", return_value=NS(stdout=runs)), \
             mock.patch("actions.adb_actions.focused_window", return_value=window), \
             mock.patch("actions.adb_actions.shell_out", return_value=power):
            return run_boom.why_not(timed)

    def test_when_it_looks_and_when_it_does_not(self):
        assert self._why() is None
        assert "run is going" in self._why(runs="77 /usr/bin/python run_barter.py --task=x\n")
        assert self._why(runs="77 zsh -c python run_boom.py\n") is None
        assert "not in front" in self._why(window="com.google.android.apps.nexuslauncher/x")
        assert "not in front" in self._why(window=None)
        assert "using the phone" in self._why(touched=52_000)
        assert "using the phone" in self._why(touched=None)
        assert self._why(timed=False, touched=52_000) is None

    @pytest.mark.parametrize("answers, looks", [([True], 1), ([False] * 3, 3), ([None, True], 2)])
    def test_a_later_look_is_only_for_a_boom_not_seen(self, answers, looks):
        with mock.patch("run_boom.boom_watch.slot_of", return_value=datetime.now(bw.KST)), \
             mock.patch("run_boom.time.sleep"), \
             mock.patch("run_boom.look", side_effect=answers) as look:
            assert run_boom.timed() == 0 and look.call_count == looks

    def test_the_bots_own_taps_do_not_stop_its_next_look(self):
        with mock.patch("run_boom.boom_watch.slot_of", return_value=datetime.now(bw.KST)), \
             mock.patch("run_boom.time") as clock, \
             mock.patch("run_boom.look", side_effect=[None, False, False]) as look:
            clock.monotonic.side_effect = [1000.0, 1240.0, 1300.0]
            run_boom.timed()
        # A look nobody could make touched nothing, so the full ten minutes still stand after it.
        assert [c.kwargs["quiet_s"] for c in look.call_args_list] == [600, 600, 240.0]

    @pytest.mark.parametrize("left, at", [(None, "Portobelo"), ("Portobelo", None)])
    def test_a_fleet_at_sea_is_not_in_the_port_it_left(self, left, at, tmp_path):
        saved = tmp_path / "s.json"
        saved.write_text('{"name": "Portobelo"}')
        # The map is open by now, and `is_departed` is true of any open map.
        seen = NS(departed_from=left, is_departed=True)
        with mock.patch("brain.observation._SETTLEMENT_PATH", saved), \
             mock.patch("brain.observation.current", return_value=seen), \
             mock.patch("brain.run_goal.run_goal",
                        return_value=NS(status=FINISHED, observed={"offer": {}})), \
             mock.patch("brain.boom_catch.catch", return_value={}) as catch:
            run_boom._catch({"good": "Pearl"}, dry_run=True)
        assert catch.call_args.args[2] == at

    def test_outside_the_hours_the_timer_does_nothing(self):
        with mock.patch("run_boom.boom_watch.slot_of", return_value=None), \
             mock.patch("run_boom.look") as look:
            assert run_boom.timed() == 0 and not look.called

    def test_a_check_not_made_is_recorded_as_that(self, tmp_path):
        out, write = tmp_path / "b.jsonl", bw.record
        with mock.patch("run_boom.why_not", return_value="the game is not in front"), \
             mock.patch("run_boom.boom_watch.record", side_effect=lambda e: write(e, out)):
            assert run_boom.look(timed=True) is None
        assert json.loads(out.read_text())["not_looked"] == "the game is not in front"


@real
def test_the_real_screens():
    from PIL import Image
    from vision.omniparser import parse_fast_cached
    from vision.region_detectors.city_info import read_city_info
    first, card = (Image.open(p).convert("RGB") for p in (MAP, CARD))
    n = read_notice(parse_fast_cached(first))
    assert (n.good, n.port) == ("Valhomas", "Jeju") and read_boom(parse_fast_cached(first)) is None
    b = read_boom(parse_fast_cached(card))
    assert (b.good, b.low, b.high, b.left) == ("Valhomas", 1450, 1900, 53)
    assert read_city_info(card, parse_fast_cached(card)).port == "Jeju"


STOCKHOLM = FRAMES / "map_city_info_booming_stockholm.png"


@pytest.mark.skipif(not (CARD.exists() and STOCKHOLM.exists()), reason="captured frames not present")
@pytest.mark.parametrize("path, left", [(STOCKHOLM, 100), (CARD, 53)])
def test_the_amount_left_is_read_up_close_on_the_real_cards(path, left):
    from PIL import Image
    from vision.boom_reader import read_left
    from vision.omniparser import parse_fast_cached
    frame = Image.open(path).convert("RGB")
    assert read_left(frame, parse_fast_cached(frame)) == left
