"""The world map is swiped to a place by measuring where it is, swiping by the error, and measuring
again (user, 2026-12-21). Played here against a map that behaves as the game's was measured to."""
import random
import types
from unittest import mock

import pytest

from actions import ui
from brain import sea_distance as sd
from brain.activities.map_steering import _IN_THE_MIDDLE, _IN_VIEW, MapSteering, _fits, locate
from brain.activities.world_map import (_ONE_LEVEL_IN, _ONE_LEVEL_OUT, ChooseDestination,
                                        WorldMapActivity)
from vision.world_map_parser import VisiblePort, load_port_catalogue, load_village_catalogue

W, H = 2400, 1080
FRAME = types.SimpleNamespace(width=W, height=H, size=(W, H))


class Game:
    """The map: names 2 px a unit, the finger's gain unknown to the bot, swipes and zooms dropped."""

    def __init__(self, fleet, seed=0, gain=None, drop=0.05, names=0.8, unnamed=(), dead=False):
        self.rng = random.Random(seed)
        self.fleet = sd.port_position(fleet)
        self.centre, self.level, self.tab = self.fleet, 1.0, "port"
        self.gain = gain or (self.rng.uniform(1.9, 2.2), self.rng.uniform(1.9, 2.2))
        self.drop, self.names, self.unnamed, self.dead = drop, names, unnamed, dead
        self.moved, self.opened, self.log = (0, 0), None, []
        self.width = sd.world_width()
        self.off = {n: (self.rng.gauss(0, 15), self.rng.gauss(0, 9)) for n in sd.all_ports()}

    def drawn(self, catalogue, label=(0, 0)):
        out, k = [], 2.0 * self.level
        for key, p in catalogue.items():
            dx = (p["x"] - self.centre[0] + self.width / 2) % self.width - self.width / 2
            o = self.off.get(p["name"], (0, 0))
            x, y = W / 2 + dx * k + o[0] + label[0], H / 2 + (p["y"] - self.centre[1]) * k + o[1] + label[1]
            if 60 < x < W - 60 and 90 < y < 940:
                out.append(VisiblePort(key, p["name"], p["x"], p["y"], round(x), round(y), key))
        return out

    def parse(self, frame, ports=None, aliases=None):
        if self.level == _ONE_LEVEL_OUT:
            return []
        if ports is not None:
            return self.drawn(ports, (-105, 20)) if self.tab == "explore" else []
        if self.tab == "explore":
            return []
        return [p for p in self.drawn(load_port_catalogue())
                if p.name not in self.unnamed and (self.level > 1 or self.rng.random() < self.names)]

    def drag(self, dx, dy, **_):
        self.log.append("swipe")
        assert abs(dx) < 1000 and abs(dy) < 500, "a swipe stays on the screen"
        if self.dead or self.rng.random() < self.drop:
            self.moved = (0, 0)
            return
        k = 2.0 * self.level
        mx, my = dx * self.gain[0], dy * self.gain[1]
        y = min(4600, max(300, self.centre[1] - my / k))            # the map ends north and south
        self.moved = (round(mx), round((self.centre[1] - y) * k))
        self.centre = ((self.centre[0] - mx / k) % self.width, y)

    def zoom(self, level):
        def do(**_):
            self.log.append("zoom")
            if self.rng.random() >= self.drop:
                self.level = level() if callable(level) else level
        return do

    def tap_at(self, x, y, **_):
        self.log.append("tap")
        near = self.drawn(load_village_catalogue(), (-105, 20)) if self.tab == "explore" \
            else self.drawn(load_port_catalogue())
        hit = [p for p in near if abs(p.pix_cx - x) < 5 and abs(p.pix_cy - y) < 5]
        self.opened = hit[0].name if hit else None

    def home(self, *_a, **_k):
        self.log.append("home")
        self.centre = self.fleet

    def play(self, where, kind="port", steps=60):
        act, levels = WorldMapActivity(), (_ONE_LEVEL_OUT, 1.0, _ONE_LEVEL_IN)
        steer, goal = MapSteering(), ChooseDestination(where, kind)
        self.tab = "explore" if kind == "village" else "port"

        def tab(to, _goal):
            self.log.append(f"tab:{to}")
            self.tab = to
            return True
        button = types.SimpleNamespace(label="My Location")
        step_in = lambda: levels[min(2, levels.index(self.level) + 1)]
        step_out = lambda: levels[max(0, levels.index(self.level) - 1)]
        with mock.patch.object(ui, "drag", self.drag), mock.patch.object(ui, "tap_at", self.tap_at), \
                mock.patch.object(ui, "tap_element", self.home), \
                mock.patch.object(ui, "zoom_map_in", self.zoom(step_in)), \
                mock.patch.object(ui, "zoom_map_out", self.zoom(step_out)), \
                mock.patch.object(ui, "zoom_map_to_normal", self.zoom(1.0)), \
                mock.patch.object(act, "_ensure_tab", tab), \
                mock.patch.object(act, "_zoom_was_lost", lambda _f: act._map_level != self.level), \
                mock.patch("vision.world_map_parser.parse_visible_ports", self.parse), \
                mock.patch("vision.region_detectors.map_shift.map_shift", lambda *_: self.moved), \
                mock.patch("vision.omniparser.parse_fast_cached", lambda _f: [button]):
            for n in range(1, steps + 1):
                if steer.step(act, goal, FRAME) is None:
                    return None
                if self.opened:
                    return n
        raise AssertionError(f"neither found nor given up: {self.log}")


PORTS = sorted(sd.all_ports())
VILLAGES = sorted({v["name"] for v in load_village_catalogue().values()})


@pytest.mark.parametrize("fleet", ["London", "Nagasaki", "Havana"])
def test_every_port_is_found_from_across_the_world(fleet):
    took, lost = [], []
    for i, port in enumerate(PORTS):
        game = Game(fleet, seed=i)
        n = game.play(port)
        assert game.opened in (None, port), "never another port"
        (took if n else lost).append(n or port)
    assert len(lost) <= 0.03 * len(PORTS), lost
    assert sorted(took)[len(took) // 2] <= 8 and max(took) <= 45, sorted(took)[-10:]


def test_villages_are_steered_to_by_the_ports_and_tapped_on_their_own_tab():
    lost = []
    for i, village in enumerate(VILLAGES):
        game = Game("Lisboa", seed=i)
        if not game.play(village, "village"):
            lost.append(village)
        assert game.opened in (None, village)
    assert len(lost) <= 0.05 * len(VILLAGES), lost


def test_a_port_beside_the_fleet_is_tapped_without_a_swipe():
    game = Game("London", names=1.0, drop=0)
    assert game.play("Dover") == 1 and game.log == ["tap"]


def test_a_far_port_is_reached_zoomed_out():
    game = Game("London", names=1.0, drop=0)
    game.play("Nagasaki")
    assert game.log.count("zoom") >= 2 and game.log.count("swipe") <= 6, game.log


def test_a_covered_name_is_read_one_level_in():
    game = Game("London", drop=0, names=1.0)
    hidden = game.parse
    game.parse = lambda f, *a: [p for p in hidden(f, *a) if game.level > 1 or p.name != "Dover"]
    assert game.play("Dover") and game.level == _ONE_LEVEL_IN


def test_lost_it_starts_again_from_my_location_and_then_leaves_it_to_the_list():
    game = Game("London", dead=True)
    assert game.play("Nagasaki") is None
    assert game.log.count("home") == 2, game.log


def test_a_name_that_is_somewhere_else_does_not_move_the_view():
    game = Game("London", names=1.0)
    seen = game.parse(FRAME)
    seen[0].pix_cx, seen[0].pix_cy = 1900, 800
    (x, y), votes = locate(seen, (W, H), 1.0)
    assert votes == len(seen) - 1
    assert abs(x - game.fleet[0]) < 15 and abs(y - game.fleet[1]) < 15


def test_one_name_alone_does_not_say_where_the_view_is():
    game = Game("London", names=1.0)
    one = game.parse(FRAME)[:1]
    assert locate(one, (W, H), 1.0) is None
    assert locate(one, (W, H), 1.0, reckoned=game.fleet) is not None


def test_two_names_well_apart_do_unless_something_contradicts_them():
    seen = sorted(Game("London", names=1.0).parse(FRAME), key=lambda p: p.pix_cx)
    pair = [seen[0], seen[-1]]
    assert locate(pair, (W, H), 1.0) is not None
    assert locate(pair, (W, H), _ONE_LEVEL_IN) is None, "they agree only at the true level"
    pair[0].pix_cx += 300
    assert locate(pair, (W, H), 1.0) is None


def test_a_move_the_swipe_cannot_have_made_is_not_believed():
    """The numbers under the ports are all alike, and matched each other (live 2026-12-21)."""
    assert not _fits((-336, 370), (-1600, 699))
    assert _fits((-1604, 606), (-1600, 699))
    assert _fits((0, 0), (-1600, 699)), "dropped"
    assert _fits((-1604, 0), (-1600, 699)), "the northern edge"


def test_a_false_measurement_is_put_right_by_one_name_in_full():
    """Zoomed back in over the wrong place, the one port there says so."""
    act, steer, game = WorldMapActivity(), MapSteering(), Game("London", names=1.0)
    act._zoom_set, steer.centre = True, sd.village_position("Svear Village")
    x, y = sd.port_position("Dikson")
    one = VisiblePort("dikson", "Dikson", x, y, 767, 268, "Dikson")
    with mock.patch("vision.world_map_parser.parse_visible_ports", lambda *_: [one]):
        steer._measure(act, FRAME)
    assert abs(steer.centre[0] - 7122) < 2 and abs(steer.centre[1] - 423) < 2


def test_after_a_close_look_it_does_not_travel_zoomed_in():
    game = Game("London", drop=0, names=1.0)
    hidden, looks = game.parse, []

    def parse(f, *a):                    # the name shows only from the second start on
        looks.append(game.log.count("home"))
        return [p for p in hidden(f, *a) if p.name != "Nagasaki" or looks[-1]]
    game.parse = parse
    assert game.play("Nagasaki")
    assert game.log.count("swipe") <= 10, game.log


def test_what_counts_as_the_middle_is_still_in_view_one_level_in():
    """Live 2026-12-25: Dover, 332 px from the middle, was zoomed in on, found out of view, zoomed
    out from, and zoomed in on again, without end."""
    for middle, view in zip(_IN_THE_MIDDLE, _IN_VIEW):
        assert abs(middle - 0.5) * _ONE_LEVEL_IN < abs(view - 0.5)


class TestAVillageNeverEntered:
    """The Source window named Sinhalese Village, and the map draws it as "???" (user, 2026-12-27)."""
    AT = (1096, 523)            # where the steering put it, live

    def _step(self, elements, at=AT):
        from brain.dispatcher import BLOCKED
        act, steer = WorldMapActivity(), MapSteering()
        act._map_level, steer.tab = 1.0, "explore"
        tx, ty = sd.village_position("Sinhalese village")
        steer.centre = (tx - (at[0] - W / 2) / 2.0, ty - (at[1] - H / 2) / 2.0)
        with mock.patch("vision.omniparser.parse_fast_cached", return_value=elements), \
                mock.patch("vision.world_map_parser.parse_visible_ports", return_value=[]), \
                mock.patch.object(act, "_zoom_was_lost", return_value=False), \
                mock.patch.object(act, "_set_zoom"), mock.patch.object(ui, "drag"):
            res = steer.step(act, ChooseDestination("Sinhalese village", "village"), FRAME)
        return res, res.status == BLOCKED

    @staticmethod
    def _el(label, cx, cy):
        return types.SimpleNamespace(label=label, cx=cx, cy=cy)

    @pytest.mark.parametrize("read_as", ["???", "222", "2?2"])
    def test_question_marks_in_its_place_end_the_search_and_say_why(self, read_as):
        res, blocked = self._step([self._el(read_as, 977, 554)])
        assert blocked and "never entered" in res.detail

    def test_the_legend_and_another_places_marks_do_not(self):
        els = [self._el("222 Undiscovered Area", 2214, 981), self._el("222", 1300, 554)]
        assert not self._step(els)[1]

    def test_the_real_map(self):
        from pathlib import Path
        from PIL import Image
        from vision.omniparser import parse_fast_cached
        path = Path("tests/stage_suite/frames/map_undiscovered_village.png")
        if not path.exists():
            pytest.skip("captured frame not present")
        assert self._step(parse_fast_cached(Image.open(path).convert("RGB")))[1]


def _word(label, x1, x2, cy=515):
    from vision.omniparser import DetectedElement
    return DetectedElement(element_type="text", label=label, confidence=1.0, x1=x1, y1=cy - 22, x2=x2, y2=cy + 22)


def test_two_words_side_by_side_are_one_name():
    """Cambridge Bay and Dene Village, 2026-12-31."""
    from vision.world_map_parser import _whole_names
    words = [_word("Cambridge", 2111, 2289), _word("Bay", 2284, 2358), _word("507", 2173, 2235, 566)]
    assert [e.label for e in _whole_names(words, load_port_catalogue())] == ["Cambridge Bay", "507"]
    far = [_word("Cambridge", 1000, 1178), _word("Bay", 1400, 1470)]
    assert _whole_names(far, load_port_catalogue()) == far


def test_the_legend_is_not_a_list():
    from vision.world_map_parser import _detect_list_panel_xmin
    legend = [_word("Undiscovered Area", 2118, 2345, 938), _word("Target Location", 2118, 2315, 978),
              _word("My Company Location", 2118, 2348, 1018)]
    near = [_word("Cambridge", 2111, 2289), _word("507", 2173, 2235, 566)]
    assert _detect_list_panel_xmin(near + legend, 2400) is None
    rows = [_word(n, 2100, 2300, y) for n, y in (("Lisboa", 300), ("Faro", 420), ("Porto", 540), ("Cadiz", 660))]
    assert _detect_list_panel_xmin(rows + legend, 2400) is not None
