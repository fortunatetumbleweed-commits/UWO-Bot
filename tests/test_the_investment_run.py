"""The investment run: the nearest port below 1,000, sail, invest, look again.

`_Sea` is a pretend world map. The dispatcher, the routing, the map activity, the sail runner and
the task runner are real; only the pixels, the voyage and the Bureau's own steps (covered by
`test_investing_is_a_goal.py`) are pretended.
"""
from __future__ import annotations

import contextlib
import copy
import types
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from brain import world_map_context as ctx
from brain.activities.bureau import Invest
from brain.activities.world_map import FindLowPort, WorldMapActivity
from brain.dispatcher import BLOCKED, FINISHED, WORKING, ActivityResult
from brain.investment import CLOSED_TO_US, RULE_BROKEN, STOPPED, SUCCESS
from brain.investment_runner import DONE, FAILED, InvestmentRunner
from brain.run_goal import run_task
from brain.sail_runner import SailRunner
from vision.region_detectors.city_info import CityInfo
from vision.region_detectors.investment_plates import (FINE, LOW, UNSURE, Plate,
                                                    plate_under_the_ship, read_plates)
from vision.region_detectors.map_mode import MapModeCluster


# ── the plate reader, on drawn plates ────────────────────────────────────────

def _map_with(*plates):
    """(x, y, width, red) each — a plate the size the game draws, with ink in the middle."""
    im = Image.new("RGB", (2400, 1080), (70, 90, 70))
    d = ImageDraw.Draw(im)
    for x, y, w, red in plates:
        d.rounded_rectangle((x, y, x + w - 1, y + 42), 4, fill=(219, 211, 206))
        d.rectangle((x + w // 2 - 9, y + 10, x + w // 2 + 9, y + 32),
                    fill=(228, 33, 33) if red else (98, 99, 109))
    return im


class ThePlateSaysWhetherAPortIsLow(unittest.TestCase):
    def _read(self, *plates):
        return [p.verdict for p in read_plates(_map_with(*plates))]

    def test_red_is_low_even_for_one_digit(self):
        self.assertEqual(self._read((1100, 500, 44, True)), [LOW])

    def test_three_dark_digits_are_low_and_a_comma_is_not(self):
        self.assertEqual(self._read((600, 500, 77, False), (900, 500, 105, False),
                                    (1300, 500, 140, False)), [LOW, FINE, FINE])

    def test_the_fleet_standing_on_its_own_port_does_not_make_it_low(self):
        """Jolo's `2,000`, cut in two by the ship (live 2026-12-12)."""
        im = _map_with((1148, 523, 105, False))
        ImageDraw.Draw(im).rectangle((1192, 515, 1207, 575), fill=(40, 220, 60))
        self.assertEqual([p.verdict for p in read_plates(im)], [FINE])

    def test_overlapping_plates_are_both_read(self):
        self.assertEqual(sorted(self._read((600, 500, 105, False), (660, 525, 77, True))),
                         sorted([FINE, LOW]))

    def test_a_one_digit_plate_under_the_ship_is_noticed(self):
        def at_the_centre(*plates):
            im = _map_with(*plates)
            ImageDraw.Draw(im).polygon([(1200, 510), (1216, 575), (1184, 575)], fill=(40, 220, 60))
            return plate_under_the_ship(im)
        self.assertTrue(at_the_centre((1178, 523, 44, True)))
        self.assertFalse(at_the_centre())

    def test_half_a_plate_is_unsure_never_fine(self):
        self.assertEqual(self._read((600, 500, 56, False)), [UNSURE])

    def test_a_plate_cut_by_the_screens_edge_is_unsure(self):
        self.assertEqual(self._read((2317, 757, 83, False)), [UNSURE])

    def test_a_plate_says_whether_something_lies_over_it(self):
        im = _map_with((600, 500, 105, False), (900, 500, 77, False))
        ImageDraw.Draw(im).rectangle((560, 480, 640, 520), fill=(40, 40, 40))     # a name's corner
        self.assertEqual({(p.box[0] > 800, p.whole) for p in read_plates(im)},
                         {(False, False), (True, True)})


# ── the whole run, over a pretend sea ────────────────────────────────────────

_CENTRE = (1200, 540)


class _Sea:
    """Ports on a line, 300px apart on the map. `points` is what we hold at each."""

    def __init__(self, points, here, interrupt=None, unopenable=(), ship_hides_plate=False):
        self.points, self.here = dict(points), here
        self.names = list(points)
        self.where, self.mode, self.flyout = "port_overworld", "Company LV", False
        self.middle, self.info, self.tab = here, None, "Base"
        self.bound, self.unopenable = None, unopenable
        self.ship_hides_plate = ship_hides_plate
        self.title_misread = False
        self.nameless = lambda pan: False       # views of the map with no port in them
        self.zoomed_out = False         # left that way by somebody; distances would be wrong
        self.days = None                # {port: days by sea from here}; None: nobody knows them
        self.hud = {}                   # what the sea screen says: supply_days, eta_days
        self.pan = (0, 0)               # the view, from the port in the middle, in map px
        self.apart = 300
        self.level = 1.0                # 3.07 when the map is one level closer
        self.covered = {}               # {port: what its half-covered number reads as from afar}
        self.invested, self.sailed, self.sent = [], [], []
        self.acts, self.interrupt = 0, interrupt or (lambda _n, _w: False)
        self.width, self.height, self.size = 2400, 1080, (2400, 1080)

    def act(self, what, effect):
        self.acts += 1
        self.sent.append(what)
        if not self.interrupt(self.acts, self):
            effect()

    def at(self, name):
        off = (self.names.index(name) - self.names.index(self.middle)) * self.apart
        return (_CENTRE[0] + round(off * self.level) - self.pan[0],
                _CENTRE[1] + (29 if self.close else 32 if self.afar else 0) - self.pan[1])

    @property
    def close(self):
        return self.level > 1.0

    @property
    def afar(self):
        return self.level < 1.0

    def zoom(self, level):
        by = level / self.level
        self._set(level=level, zoomed_out=False,
                  pan=(round(self.pan[0] * by), round(self.pan[1] * by)))

    def drag(self, dx, dy, **_):
        self.act("drag", lambda: self._set(pan=(self.pan[0] - round(dx * 2.1),
                                                self.pan[1] - round(dy * 2.1))))

    def plates(self, ignore=(), below=1000):
        out = []
        for n, p in self.points.items():
            x, y = self.at(n)
            if any(a <= x <= c and b <= y <= d for a, b, c, d in ignore):
                continue
            if 0 < x < 2400 and 0 < y < 1080 and not (self.ship_hides_plate and n == self.here):
                plate = Plate((x - 40, y - 21, x + 40, y + 21), LOW if p < below else FINE)
                if not 40 < x < 2360 and p >= below:       # cut off by the edge of the screen
                    plate = Plate(plate.box, UNSURE, whole=False)
                if n in self.covered and not self.close:
                    plate = Plate(plate.box, self.covered[n], whole=False)
                out.append(plate)
                if n == self.here and self.close:          # what the ship leaves of its own number
                    out.append(Plate((x + 10, y - 16, x + 51, y + 27), UNSURE))
        return out

    def moved(self, before, after):
        """None when a frame cannot be matched; the pretend map is always readable."""
        if before.level != after.level:
            return None
        return (before.pan[0] - after.pan[0], before.pan[1] - after.pan[1])

    # ── taps ─────────────────────────────────────────────────────────────────
    def tap_at(self, x, y, *, why="", **_):
        if "mode" in why:
            pick = "pick" in why
            return self.act(why, lambda: self._set(
                **({"mode": "Invest", "flyout": False} if pick else {"flyout": True})))
        if "Invest tab" in why:
            return self.act(why, lambda: self._set(tab="Invest"))
        if "close City Info" in why:
            return self.act(why, lambda: self._set(info=None))
        for n in self.names:
            if n in self.covered and not self.close:
                continue                                   # the tap lands on what covers it
            if abs(self.at(n)[0] - x) < 20 and abs(self.at(n)[1] - y) < 20 and n not in self.unopenable:
                return self.act(f"open {n}", lambda n=n: self._set(info=n, middle=n, pan=(0, 0)))
        self.act(f"tap {x},{y}", lambda: None)

    def tap_element(self, _el, *, why="", **_):
        self.act(why, lambda: self._set(middle=self.here, pan=(0, 0)))
        return True

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)

    def go(self, where):
        self.where, self.info, self.flyout = where, None, False
        self.middle, self.pan = self.here, (0, 0)

    def dispatch(self, intent):
        to = {"OPEN_WORLD_MAP": "world_map", "CLOSE_WORLD_MAP": "port_overworld",
              "EXIT_BUILDING": "port_overworld",
              "ENTER_BUILDING": f"building:{intent.extras.get('name')}"}
        if self.where == "sea" and intent.name == "CLOSE_WORLD_MAP":
            to["CLOSE_WORLD_MAP"] = "sea"
        self.act(intent.name, lambda: self.go(to[intent.name]))
        return {"tapped": True}


@contextlib.contextmanager
def _in(sea):
    from brain.activities import world_map

    def perceive():
        return types.SimpleNamespace(
            state=sea.where, frame=copy.copy(sea), sub_menu=None, scene_type=None,
            port=sea.here if sea.where == "port_overworld" else None)

    def classify(frame, **_):
        return (ctx.MAP_OPEN if not frame.info else
                ctx.DESTINATION_PANEL if frame.title_misread else ctx.LOCATION_INFO)

    def commit(_self, where):
        """`Go to City` on the open panel, or the port found on the map."""
        sea.act(f"sail to {where}", lambda: sea._set(bound=where, info=None, where="sea"))
        return True

    def at_sea(_self, _goal, _state):
        if sea.bound is None:
            return ActivityResult(BLOCKED, {"moving": False}, detail="not moving")

        if sea.hud.get("eta_days") and sea.bound != sea.here:
            return ActivityResult(WORKING, {"moving": True, **sea.hud})

        def arrive():
            sea.here, sea.bound = sea.bound, None
            sea.sailed.append(sea.here)
            sea.go("port_overworld")
        sea.act("the voyage", arrive)
        return ActivityResult(WORKING, {"moving": True})

    def at_the_harbour(_self, _goal, _state):
        sea.act("Supply Departure", lambda: sea.go("sea"))
        return ActivityResult(FINISHED if sea.where == "sea" else WORKING, {})

    def in_the_bureau(_self, goal, _state):
        before = sea.points[sea.here]
        sea.act(f"invest at {sea.here}", lambda: None)
        sea.points[sea.here] = max(before, goal.target)
        sea.invested.append(sea.here)
        return ActivityResult(FINISHED, {"verdict": SUCCESS, "before": before,
                                         "points": sea.points[sea.here], "ducats_spent": 0})

    def notice(_self, _goal, _state):
        sea.act("the notice went", lambda: sea._set(where=sea.behind))
        return ActivityResult(FINISHED, {"gesture": "tap"})

    def chart(name):
        return ((sea.names.index(name) * sea.apart / world_map._PX_PER_UNIT, 0)
                if sea.days and name in sea.names else None)

    def days_to(_origin, place):
        i = round(place[0] * world_map._PX_PER_UNIT / sea.apart)
        return sea.days.get(sea.names[i]) if 0 <= i < len(sea.names) else None

    box = (357, 974, 541, 1038)
    fakes = [
        patch.object(world_map._ctx, "classify", classify),
        patch.object(WorldMapActivity, "_ensure_tab", lambda *_: True),
        patch.object(WorldMapActivity, "_keyboard_is_up", lambda _s: False),
        patch.object(WorldMapActivity, "_commit_departure", commit),
        patch.object(WorldMapActivity, "_panel_is_for", lambda _s, w: sea.info == w),
        patch.object(WorldMapActivity, "_close_panel", lambda _s: sea.tap_at(
            0, 0, why="close City Info")),
        patch.object(WorldMapActivity, "_find_on_screen",
                     lambda _s, w, *_a, **_k: sea.at(w)),
        patch.object(WorldMapActivity, "_tap_at",
                     lambda _s, x, y: sea.tap_at(x, y)),
        patch("vision.omniparser.parse_fast_cached",
              return_value=[types.SimpleNamespace(label="My Location", x1=158, y1=977, x2=347,
                                                  y2=1040)]),
        patch("vision.region_detectors.investment_plates.read_plates",
              side_effect=lambda f, ignore=(), below=1000: f.plates(ignore, below)),
        patch("vision.region_detectors.investment_plates.read_plates_from_afar",
              side_effect=lambda f, ignore=(), below=1000: f.plates(ignore, below)),
        patch("vision.region_detectors.investment_plates.is_from_afar",
              side_effect=lambda f: f.afar),
        patch("vision.region_detectors.investment_plates.plate_under_the_ship",
              side_effect=lambda f: f.middle == f.here),
        patch("vision.region_detectors.map_shift.map_shift", side_effect=sea.moved),
        patch("actions.ui.drag", side_effect=sea.drag),
        patch("actions.ui.zoom_map_to_normal",
              side_effect=lambda **_: sea.act("zoom", lambda: sea.zoom(1.0))),
        patch("actions.ui.zoom_map_in", side_effect=lambda **_: sea.act(
            "zoom back" if sea.afar else "zoom in",
            lambda: sea.zoom(1.0 if sea.afar else 3.07))),
        patch("actions.ui.zoom_map_out",
              side_effect=lambda **_: sea.act("zoom out", lambda: sea.zoom(0.352))),
        patch.object(world_map, "_names_are_drawn", lambda _els: not sea.zoomed_out and not sea.nameless(sea.pan)),
        patch("brain.sea_distance.port_position",
              side_effect=chart),
        patch("brain.sea_distance.sailing_days", side_effect=days_to),
        patch("vision.region_detectors.map_mode.read_map_mode", side_effect=lambda f, _e:
              MapModeCluster(current=f.mode, selector_box=box,
                             options={"Invest": (1, 1, 9, 9)} if f.flyout else {})),
        patch("vision.region_detectors.city_info.read_city_info", side_effect=lambda f, _e=None: f.info and CityInfo(
            port=f.info, invest_tab=(2283, 277), invest_lit=f.tab == "Invest",
            below_1000=f.points[f.info] < 1000 if f.tab == "Invest" else None,
            points=f.points[f.info], close=(2326, 147))),
        patch("actions.ui.tap_at", side_effect=sea.tap_at),
        patch("actions.ui.tap_element", side_effect=sea.tap_element),
        patch("brain.activities.sea.SeaActivity.work", at_sea),
        patch("brain.activities.harbor.HarborActivity.work", at_the_harbour),
        patch("brain.activities.bureau.BureauActivity.work", in_the_bureau),
        patch("brain.activities.transient.TransientActivity.work", notice),
        patch("brain.dispatcher.Dispatcher._dialog_on", lambda _s, _st: None),
        patch("brain.dispatcher.Dispatcher._port_has_finished_drawing", return_value=True),
        patch("brain.dispatcher.Dispatcher._screen_signature",
              staticmethod(lambda st: (st.frame.where, st.frame.info, st.frame.middle,
                                        st.frame.pan, st.frame.level))),
        patch("brain.dispatcher._INTENT_SETTLE_S", {}),
        patch("brain.unexpected_dialog.clear_blockers", return_value={}),
        patch("brain.run_goal.dispatch", side_effect=sea.dispatch),
        patch("brain.run_goal._refined_state", side_effect=perceive)]
    with contextlib.ExitStack() as stack:
        for fake in fakes:
            stack.enter_context(fake)
        yield


def _run(sea, **kw):
    runner = InvestmentRunner(**kw)
    with _in(sea):
        run_task(runner, max_ticks=300)
    return runner


# Jolo's neighbours on 2026-12-12: Lopburi is in sight, and Pegu only from Lopburi.
_EAST = {"Ceylon": 669, "Pegu": 5, "Lopburi": 5, "Brunei": 1000, "Jolo": 2000, "Davao": 3000}


class ItGoesPortToPort(unittest.TestCase):
    def test_the_nearest_first_and_again_until_none_is_low(self):
        sea = _Sea(_EAST, "Jolo")
        r = _run(sea)
        self.assertEqual((r.status, sea.invested), (DONE, ["Lopburi", "Pegu", "Ceylon"]), r.reason)
        self.assertTrue(all(p >= 1000 for p in sea.points.values()))
        self.assertIn("no port in sight", r.reason)

    def test_near_on_the_map_is_not_near_by_sea(self):
        """Beirut, next to Baghdad on the map and 42 days round Africa (live 2026-12-13)."""
        sea = _Sea({"Doha": 5, "Basrah": 2000, "Baghdad": 2000, "Beirut": 5}, "Baghdad")
        sea.days = {"Doha": 3, "Basrah": 1, "Baghdad": 0, "Beirut": 42}
        r = _run(sea)
        self.assertEqual((r.status, sea.invested, sea.sailed), (DONE, ["Doha"], ["Doha"]), r.reason)
        self.assertIn("1 more are further than the supplies last", r.reason)

    def test_a_map_left_zoomed_out_is_put_right_first(self):
        """Even when the first attempt is swallowed by a notice."""
        sea = _Sea({"Doha": 5, "Baghdad": 2000}, "Baghdad",
                   interrupt=lambda n, w: w.sent.count("zoom") == 1 and w.sent[-1] == "zoom")
        sea.zoomed_out = True
        r = _run(sea)
        self.assertEqual((r.status, sea.zoomed_out), (DONE, False))
        self.assertEqual([a for a in sea.sent if a == "zoom" or a.startswith("open D")],
                         ["zoom", "zoom", "open Doha"])

    def test_a_stretch_with_no_port_in_it_is_not_a_wrong_zoom(self):
        """North-east of Taganrog, live 2026-12-17: it set the zoom again and started over."""
        sea = self._line(41, 20, 1)
        sea.nameless = lambda pan: pan[1] < -200
        self.assertEqual(_run(sea).status, DONE)
        self.assertEqual((sea.sent.count("zoom"), sea.sent.count("drag")), (1, 5))

    def test_a_voyage_the_supplies_cannot_last_is_turned_back(self):
        """The same voyage, if the chart had been wrong: 13 days of supplies, 42 to go."""
        sea = _Sea({"Baghdad": 2000, "Beirut": 5}, "Baghdad")
        sea.hud = {"supply_days": 13, "eta_days": 42}
        r = _run(sea)
        self.assertEqual((sea.sailed, sea.invested, sea.here), (["Baghdad"], [], "Baghdad"))
        self.assertIn("42 days away with supplies for 13", r.ports[0]["outcome"])
        self.assertEqual(r.status, DONE)

    def test_one_odd_reading_does_not_turn_it_back(self):
        r = InvestmentRunner()
        r._voyage, r._from, r._bound_for = SailRunner("Beirut"), "Baghdad", "Beirut"
        for eta in (42, 4, 42, 3):
            self.assertFalse(r._cannot_last(ActivityResult(
                WORKING, {"supply_days": 13, "eta_days": eta})))

    def test_a_port_at_1000_is_left_alone(self):
        sea = _Sea({"Brunei": 1000, "Jolo": 1200}, "Jolo")
        self.assertEqual((_run(sea).status, sea.invested, sea.sailed), (DONE, [], []))

    def test_the_line_can_be_2000(self):
        """User, 2026-12-13: keep investing until all the ports in sight are above 2,000."""
        sea = _Sea({"Aden": 1904, "Jolo": 2000, "Brunei": 800}, "Jolo")
        r = _run(sea, below=2000)
        self.assertEqual((r.status, sorted(sea.invested)), (DONE, ["Aden", "Brunei"]), r.reason)
        self.assertEqual(r.reason, "no port in sight is below 2,000")

    def test_no_limit_means_until_none_is_low(self):
        ports = {f"P{i}": 5 for i in range(8)}
        sea = _Sea(ports, "P0")
        r = _run(sea, max_ports=0)
        self.assertEqual((r.status, len(sea.invested)), (DONE, 8), r.reason)

    def test_it_goes_to_the_starting_port_first_and_pays_nothing_for_that(self):
        sea = _Sea({"Toamasina": 5, "Natal": 2000, "Karibib": 2800, "Benguela": 5}, "Natal")
        r = _run(sea, start="Karibib")
        self.assertEqual(sea.sailed[0], "Karibib")
        self.assertEqual(sea.invested[0], "Benguela")
        self.assertNotIn("Karibib", [p["port"] for p in r.ports])
        self.assertEqual(r.status, DONE)

    def test_already_at_the_starting_port_it_does_not_sail(self):
        sea = _Sea({"Karibib": 2800, "Benguela": 5}, "Karibib")
        _run(sea, start="Karibib")
        self.assertEqual(sea.sailed, ["Benguela"])

    def test_the_port_underfoot_needs_no_voyage(self):
        sea = _Sea({"Brunei": 1000, "Jolo": 40}, "Jolo")
        self.assertEqual((_run(sea).status, sea.invested, sea.sailed), (DONE, ["Jolo"], []))

    def test_the_port_under_the_ship_is_not_sailed_away_from(self):
        """Lopburi's `5`, completely covered by the fleet standing in it (live 2026-12-12)."""
        sea = _Sea(_EAST, "Lopburi", ship_hides_plate=True)
        r = _run(sea)
        self.assertEqual((r.status, sea.invested), (DONE, ["Lopburi", "Pegu", "Ceylon"]), r.reason)

    def test_even_when_the_run_starts_on_the_map(self):
        """Pegu, the same evening: nobody had read which port the fleet was in."""
        sea = _Sea(_EAST, "Lopburi", ship_hides_plate=True)
        sea.go("world_map")
        self.assertEqual((_run(sea, max_ports=1).status, sea.invested), (DONE, ["Lopburi"]))

    def test_started_on_the_map_it_first_finds_out_where_it_is(self):
        sea = _Sea({"Doha": 5, "Basrah": 2000, "Baghdad": 2000, "Beirut": 5}, "Baghdad")
        sea.days = {"Doha": 3, "Basrah": 1, "Baghdad": 0, "Beirut": 42}
        sea.go("world_map")
        self.assertEqual((_run(sea).status, sea.sailed), (DONE, ["Doha"]))

    def test_a_rich_port_under_the_ship_is_looked_at_and_left(self):
        sea = _Sea({"Brunei": 1000, "Jolo": 2000}, "Jolo", ship_hides_plate=True)
        r = _run(sea)
        self.assertEqual((r.status, sea.invested, sea.sailed), (DONE, [], []))
        self.assertEqual(r.reason, "no port in sight is below 1,000")

    def _line(self, n, here, *low):
        """Ports 300px apart, named by their place in the line; `low` are the ones to invest in."""
        return _Sea({str(i): 5 if i in low else 1000 for i in range(n)}, str(here))

    def test_with_none_in_sight_it_looks_from_further_away(self):
        """3,000px away: the screen's edge is at 1,200, and one step out at 3,400."""
        for low in (0, 20):
            sea = self._line(21, 10, low)
            _run(sea, max_ports=1)
            self.assertEqual(sea.invested, [str(low)])
            self.assertNotIn("drag", sea.sent)

    def test_a_rectangle_round_the_fleet_and_then_it_ends(self):
        """User, 2026-12-17: north, east or west as it falls out, round in that direction, out and
        back in at each stop, never back to a stop, and no port found ends it."""
        ways = set()
        for _ in range(12):
            sea = self._line(41, 20, 1)              # 5,700px away
            real, seen = sea.drag, []
            sea.drag = lambda dx, dy, **k: (real(dx, dy, **k), seen.append(sea.pan))
            r = _run(sea)
            self.assertEqual((r.status, sea.invested), (DONE, []))
            self.assertEqual(r.reason, "no port in sight is below 1,000")
            side = 1 if seen[1][0] > 0 else -1
            ways.add(side)
            self.assertEqual([(round(x / 700), round(y / 300)) for x, y in seen],
                             [(0, -1), (side, -1), (side, 1), (-side, 1), (-side, -1)])
            self.assertEqual((sea.sent.count("zoom out"), sea.sent.count("zoom back")), (6, 6))
            self.assertEqual(sum("centre on the fleet" in a for a in sea.sent), 1)
        self.assertEqual(ways, {1, -1})

    def test_a_low_port_only_a_stop_shows_is_found(self):
        sea = self._line(41, 20, 7)                  # 3,900px away, past the first wide look
        self.assertEqual((_run(sea).status, sea.invested), (DONE, ["7"]))

    def test_a_drag_that_lands_a_little_off_is_not_put_right(self):
        sea = self._line(41, 20, 1)
        real = sea.drag
        sea.drag = lambda dx, dy, **k: real(dx * 1.1, dy * 0.8, **k)
        self.assertEqual((_run(sea).status, sea.sent.count("drag")), (DONE, 5))

    def test_it_does_not_drag_the_map_while_one_in_sight_is_low(self):
        sea = self._line(21, 10, 12)
        _run(sea, max_ports=1)
        self.assertNotIn("drag", sea.sent)

    def test_a_swipe_that_cannot_be_measured_is_taken_to_have_worked(self):
        """Over the open sea nothing on the map shows how far it went."""
        sea = self._line(41, 20, 7)
        sea.moved = lambda *_: None
        self.assertEqual((_run(sea).status, sea.invested), (DONE, ["7"]))

    def test_the_edge_of_the_world_stops_the_map_and_not_the_search(self):
        sea = self._line(21, 10, 5)
        real = sea.drag
        sea.drag = lambda dx, dy, **k: real(dx, 0, **k)
        self.assertEqual((_run(sea).status, sea.invested), (DONE, ["5"]))

    def test_a_city_info_whose_title_is_misread_is_still_city_info(self):
        """`City Info` came back as `Info` (Massawa, live 2026-12-13)."""
        sea = _Sea(_EAST, "Jolo")
        sea.title_misread = True
        self.assertEqual((_run(sea).status, sea.invested), (DONE, ["Lopburi", "Pegu", "Ceylon"]))

    def test_the_limit_stops_it(self):
        sea = _Sea(_EAST, "Jolo")
        r = _run(sea, max_ports=1)
        self.assertEqual((r.status, sea.invested), (DONE, ["Lopburi"]))

    def test_a_dry_run_names_the_ports_and_goes_nowhere(self):
        sea = _Sea(_EAST, "Lopburi")
        r = _run(sea, dry_run=True)
        self.assertEqual([p["port"] for p in r.ports], ["Lopburi", "Pegu", "Ceylon"])
        self.assertEqual((sea.sailed, sea.invested, r.status), ([], [], DONE))

    def test_a_port_that_cannot_be_opened_is_reported_and_not_called_fine(self):
        sea = _Sea({"Pegu": 5, "Jolo": 2000}, "Jolo", unopenable=("Pegu",))
        r = _run(sea)
        self.assertEqual((r.status, sea.invested), (DONE, []))
        self.assertIn("1 could not be read", r.reason)


class PortsThatOverlapAreLookedAtCloser(unittest.TestCase):
    """Seville's `102,902`, half under Ceuta's name, read as three digits (live 2026-12-16)."""

    def test_a_covered_number_that_reads_low_is_not_believed(self):
        sea = _Sea({"Casablanca": 4, "Tangier": 2000, "Ceuta": 2000, "Seville": 102902}, "Ceuta")
        sea.covered, sea.apart = {"Seville": LOW}, 120           # and it is the nearer
        r = _run(sea)
        self.assertEqual((r.status, sea.invested), (DONE, ["Casablanca"]), r.reason)
        self.assertIn("zoom in", sea.sent)
        self.assertNotIn("open Seville", sea.sent)
        self.assertEqual([a for a in sea.sent if a.startswith("tap ")], [],
                         "nor is the number the ship stands on")
        self.assertNotIn("could not be read", r.reason)

    def test_a_low_one_is_opened_from_close_up_and_sailed_to(self):
        for reading in (LOW, UNSURE):
            sea = _Sea({"Ceuta": 2000, "Malaga": 2000, "Seville": 4, "Faro": 2000}, "Ceuta")
            sea.covered = {"Seville": reading}
            r = _run(sea)
            self.assertEqual((r.status, sea.invested), (DONE, ["Seville"]), r.reason)
            first = sea.sent.index("open Seville")
            self.assertEqual(sea.sent[first - 2:first], ["drag", "zoom in"])
            self.assertEqual(sea.level, 1.0)

    def test_a_covered_number_that_is_nearer_is_looked_at_first(self):
        """Hamburg's 930 under Bremen's number, and Lübeck's 800 in full view further on (live
        2026-12-17). The second time the further one is only seen from afar."""
        for gap in ([], ["a", "b", "c"]):
            for hamburg, first in ((930, "Hamburg"), (2930, "Lübeck")):
                ports = {"Bremen": 2001, "Hamburg": hamburg, **{n: 2000 for n in gap}, "Lübeck": 800}
                sea = _Sea(ports, "Bremen")
                sea.covered = {"Hamburg": UNSURE}
                sea.days = {n: i / 2 for i, n in enumerate(ports)}
                r = _run(sea, max_ports=1)
                self.assertEqual(sea.invested, [first], (r.reason, sea.sent))
                self.assertEqual(sea.sent.count("zoom in"), 1)

    def test_after_that_look_the_map_is_not_dragged_back(self):
        """It went from Hamburg all the way back to Dublin (live 2026-12-17)."""
        ports = {"Dublin": 2009, "a": 2000, "Hamburg": 2011, **{n: 2000 for n in "bcd"}, "Riga": 800}
        sea = _Sea(ports, "Dublin")
        sea.covered, sea.days = {"Hamburg": UNSURE}, {n: i for i, n in enumerate(ports)}
        _run(sea, max_ports=1)
        self.assertEqual(sea.invested, ["Riga"], sea.sent)
        self.assertEqual((sea.sent.count("zoom in"), sea.sent.count("drag")), (1, 1), sea.sent)

    def test_one_cut_off_by_the_edge_gets_no_closer_look(self):
        """Four close looks at numbers it had read in full one drag before (live 2026-12-17)."""
        for apart in (280, 290, 300, 310, 405):
            sea = _Sea({str(i): 1000 for i in range(31)}, "15")
            sea.apart = apart
            r = _run(sea)
            self.assertEqual(r.reason, "no port in sight is below 1,000")
            self.assertNotIn("zoom in", sea.sent)

    def test_the_closer_looks_come_last_and_never_lead_back(self):
        """One used to interrupt the stops and lead back to the fleet (live 2026-12-17)."""
        sea = _Sea({str(i): 1000 for i in range(21)}, "10")
        sea.covered = {"5": LOW, "14": LOW}
        r = _run(sea)
        self.assertEqual((r.status, r.reason), (DONE, "no port in sight is below 1,000"))
        self.assertEqual(sea.sent.count("zoom in"), 2)
        self.assertNotIn("zoom out", sea.sent[sea.sent.index("zoom in"):])
        self.assertEqual(sum("centre on the fleet" in a for a in sea.sent), 1)

    def test_a_place_found_fine_close_up_is_not_zoomed_in_on_again(self):
        """Trieste, 2,006 under Venice's name, at every search since (live 2026-12-17)."""
        sea = _Sea({"Trieste": 2006, "Zadar": 2004, "Varna": 5, "Odesa": 5}, "Zadar")
        sea.covered = {"Trieste": LOW}
        sea.days = {"Trieste": 1, "Zadar": 0, "Varna": 3, "Odesa": 4}
        r = _run(sea)
        self.assertEqual((r.status, sea.invested), (DONE, ["Varna", "Odesa"]), r.reason)
        self.assertEqual(sea.sent.count("zoom in"), 1)

    def test_but_its_low_neighbour_in_full_view_is_still_opened(self):
        sea = _Sea({"Trieste": 2006, "Venice": 5, "Zadar": 2004}, "Zadar")
        sea.days, sea.apart = {"Trieste": 2, "Venice": 1, "Zadar": 0}, 60
        sea.covered = {"Trieste": LOW}
        r = _run(sea)
        self.assertEqual(sea.invested, ["Venice"], r.reason)

    def test_a_number_in_full_view_needs_no_zoom(self):
        sea = _Sea(_EAST, "Jolo")
        _run(sea)
        self.assertNotIn("zoom in", sea.sent)

    def test_one_that_cannot_be_opened_even_so_is_reported(self):
        sea = _Sea({"Ceuta": 2000, "Seville": 4}, "Ceuta", unopenable=("Seville",))
        sea.covered = {"Seville": LOW}
        r = _run(sea)
        self.assertEqual((r.status, sea.invested), (DONE, []))
        self.assertIn("1 could not be read", r.reason)


class WhateverInterruptsIt(unittest.TestCase):
    """The same interruption at every touch of the run in turn."""

    def _at_every_step(self, happen, name, covered=()):
        # Two in sight, and one that only a dragged map shows.
        ports = {str(i): 5 if i in (2, 5, 7) else 1000 for i in range(9)}
        clean = _Sea(ports, "6")
        clean.covered = dict(covered)
        _run(clean)
        self.assertIn("drag", clean.sent)
        for k in range(1, clean.acts + 1):
            sea = _Sea(ports, "6", interrupt=lambda n, w, k=k: n == k and happen(w))
            sea.covered = dict(covered)
            r = _run(sea)
            with self.subTest(name, step=k, was=clean.sent[k - 1]):
                self.assertEqual((r.status, sorted(set(sea.invested))),
                                 (DONE, ["2", "5", "7"]), (r.reason, sea.sent))

    def test_a_swallowed_tap(self):
        for covered in ({}, {"5": LOW, "4": LOW}):
            self._at_every_step(lambda _w: True, "swallowed", covered)

    def test_a_notice_over_everything(self):
        def notice(w):
            if w.where == "transient":
                return False
            w.behind, w.where = w.where, "transient"
            return True
        for covered in ({}, {"5": LOW, "4": LOW}):
            self._at_every_step(notice, "notice", covered)


class ARefusalIsNotOnItsWay(unittest.TestCase):
    def test_a_refused_transition_is_asked_for_again(self):
        """No exit was found on the map at Pegu, so nothing was tapped; then every look waited
        for that tap to land (live 2026-12-12)."""
        sea = _Sea({"Brunei": 1000, "Jolo": 40}, "Jolo")
        real, refusals = sea.dispatch, iter([True])
        sea.dispatch = lambda intent: (
            {"tapped": False} if intent.name == "CLOSE_WORLD_MAP" and next(refusals, False)
            else real(intent))
        self.assertEqual((_run(sea).status, sea.invested), (DONE, ["Jolo"]))


# ── what the runner makes of each ending ─────────────────────────────────────

def _state(where="port_overworld", port="Jolo"):
    return types.SimpleNamespace(state=where, port=port, frame=None)


def _found(port, points=5):
    return ActivityResult(FINISHED, {"port": port, "points": points})


class TheRunnerStopsWhenItShould(unittest.TestCase):
    def _invested(self, verdict, status=FINISHED):
        r = InvestmentRunner()
        r.next_goal(None, _state())
        self.assertIsInstance(r.next_goal(_found("Jolo"), _state("world_map", None)), Invest)
        goal = r.next_goal(ActivityResult(status, {"verdict": verdict, "before": 5,
                                                   "points": 9}), _state("sub_menu:invest"))
        return r, goal

    def test_out_of_money_ends_it(self):
        r, goal = self._invested(STOPPED, BLOCKED)
        self.assertEqual((r.status, goal), (DONE, None))

    def test_money_spent_against_the_rules_ends_it_at_once(self):
        r, goal = self._invested(RULE_BROKEN)
        self.assertEqual((r.status, goal), (FAILED, None))

    def test_a_port_that_failed_is_passed_over(self):
        r, goal = self._invested(None, BLOCKED)
        self.assertEqual((type(goal), goal.skip), (FindLowPort, CLOSED_TO_US + ("Jolo",)))

    def test_two_failures_in_a_row_end_it(self):
        r, _ = self._invested(None, BLOCKED)
        self.assertIsNone(r.next_goal(ActivityResult(BLOCKED, {}, detail="no map"), _state()))
        self.assertEqual(r.status, FAILED)

    def test_a_step_still_working_changes_nothing(self):
        r = InvestmentRunner()
        first = r.next_goal(None, _state())
        self.assertEqual(r.next_goal(ActivityResult(WORKING, {}), _state("world_map")), first)

    def test_the_wrong_port_is_not_paid_for(self):
        r = InvestmentRunner()
        r.next_goal(None, _state())
        r.next_goal(_found("Pegu"), _state("world_map", None))
        self.assertIsInstance(r._voyage, SailRunner)
        r._voyage._course_set = r._voyage._departure_ok = True
        r.next_goal(None, _state("sea", None))
        goal = r.next_goal(None, _state("port_overworld", "Davao"))
        self.assertEqual((type(goal), goal.skip), (FindLowPort, CLOSED_TO_US + ("Pegu",)))
        self.assertIn("Davao", r.ports[0]["outcome"])


if __name__ == "__main__":
    unittest.main()


def test_ports_that_belong_to_another_nation_are_never_chosen():
    """Only a nation's own players may invest in its territory ports, and we sail for Spain
    (user, 2026-12-15). They lie close together, so visiting two ended the run."""
    r = InvestmentRunner()
    goal = r.next_goal(None, types.SimpleNamespace(state="port_overworld", port="Cologne"))
    assert {"Groningen", "Amsterdam", "London"} <= set(goal.skip)
