"""Discarding re-flows the Cargo row, so the dumps must run RIGHT TO LEFT.

The tiles are located during the probe, before anything is dumped. Emptying one removes it
and every tile to its RIGHT slides left — so a coordinate taken earlier now lands on its
neighbour, and the plan taps the wrong thing from the second dump onward.

Live 2026-09-10 at Hutu Village, last round. The row was

    Water(623)  Food(751)  Pig(878)  Raisin(1007)  Output(1136)

and the plan was [Pig 141, Raisin 141, Water 2, Food 10]. Pig went first and its tile was
removed, so Raisin slid into 878 — and the tap at the remembered 1007 hit the OUTPUT tile,
which is inert, opened nothing, and logged "expected Raisin, got None". Water and Food still
worked because they sit LEFT of Pig, where nothing moved. 141 Raisin stayed aboard and 141
more Bambara Groundnut were dropped for want of the room they would have freed.

Rightmost first makes every remaining coordinate stay valid with no re-read: a removal only
moves tiles that come after it. Same defect CLAUDE.md records for the sell grid — "selling
re-flows the grid, so the fix is sell-page -> scroll -> repeat, never read-all-then-tap".
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

from actions.overflow_dialog import clear_overflow


def _el(label, x1, y1=522, w=130, h=128):
    return types.SimpleNamespace(label=label, element_type="button",
                                 x1=x1, x2=x1 + w, y1=y1, y2=y1 + h,
                                 cx=x1 + w // 2, cy=y1 + h // 2)


# The Hutu row, left to right.
ROW = [("Water", 194, 557), ("Food", 202, 687), ("Pig", 141, 813),
       ("Raisin", 141, 942), ("Bambara Groundnut", 4274, 1070)]


class _Card:
    def __init__(self):
        self.pending = 612
        self.receive = _el("Receive", 1140, 900)
        self.tiles = [types.SimpleNamespace(qty=q, element=_el(str(q), x))
                      for _n, q, x in ROW]
        self.cargo_used, self.cargo_capacity = 4952, 4952
        self.free_space = 0


def _run(taps):
    """Drive a last-round clear, recording the ORDER goods were tapped for discard.

    Keyed by POSITION, not quantity: Pig and Raisin both hold 141 — which is exactly the
    ambiguity that makes re-locating a good after a dump impossible, and why ordering is
    the fix rather than a re-read."""
    by_x = {x: n for n, _q, x in ROW}

    def _probe(_capture, _tap, state, **_kw):
        return [{"name": by_x[t.element.x1], "qty": t.qty, "tile": t} for t in state.tiles
                if by_x[t.element.x1] != "Bambara Groundnut"]

    def _read_discard(_els):
        # Whatever the plan asked for, so only the ORDER is under test here.
        return types.SimpleNamespace(name=_read_discard.expect, selected=None, held=None,
                                     qty_field=None, ok=_el("Ok", 1300), cancel=None)

    def _tap_element(el, **kw):
        # ONLY THE TILE TAP counts — the confirm button carries a `discard 141 Pig` why of
        # its own, and counting both would double every entry.
        name = by_x.get(getattr(el, "x1", None))
        if name is not None:
            _read_discard.expect = name
            taps.append(name)

    _read_discard.expect = None
    with mock.patch("actions.overflow_dialog.read_overflow", return_value=_Card()), \
         mock.patch("actions.overflow_dialog.probe_tiles", _probe), \
         mock.patch("actions.overflow_dialog.read_discard", _read_discard):
        return clear_overflow(
            output_good="Bambara Groundnut",
            needs_per_round={"Pig": 218, "Raisin": 188},
            reserves={"water": 192, "food": 192},
            last_round=True,
            capture_fn=lambda: object(), tap_fn=lambda *a: None,
            omni_fn=lambda _f: [],
            ui_mod=types.SimpleNamespace(tap_element=_tap_element),
            type_qty_fn=lambda *a, **k: True)


class TheDumpsRunRightToLeft(unittest.TestCase):

    def test_RAISIN_IS_TAPPED_BEFORE_PIG(self):
        """Pig sits left of Raisin, so dumping Pig first is what moved Raisin's tile."""
        taps = []
        _run(taps)
        self.assertIn("Pig", taps)
        self.assertIn("Raisin", taps)
        self.assertLess(taps.index("Raisin"), taps.index("Pig"),
                        f"Pig was dumped before Raisin, which slides Raisin's tile: {taps}")

    def test_every_planned_good_is_still_dumped(self):
        """Reordering must not drop one — the whole point is that all of them land."""
        taps = []
        _run(taps)
        self.assertEqual(sorted(taps), sorted(["Pig", "Raisin", "Water", "Food"]))

    def test_the_order_is_strictly_right_to_left(self):
        taps = []
        _run(taps)
        x = {n: pos for n, _q, pos in ROW}
        self.assertEqual(taps, sorted(taps, key=lambda n: x[n], reverse=True))


# The Svear row of 2026-12-13, left to right, with the y1 the parser really gave each tile.
SVEAR = [("Water", 368, 557, 524), ("Food", 368, 687, 524), ("Flour", 583, 814, 523),
         ("Honey", 140, 943, 522), ("Butter", 226, 1069, 522), ("Ginger", 226, 1198, 523)]


class _SvearHold:
    """The card as the game runs it: a dump hands over as much as it frees.

    `pending` reads None once it is 0 because the parser never returns that digit."""

    def __init__(self):
        self.waiting, self.free, self.tapped, self.looks = 330, 0, [], 0
        self.open = False
        self.receive = _el("Receive", 1140, 900)
        self.elements = {n: _el(str(q), x, y1=y) for n, q, x, y in SVEAR}

    def card(self):
        from actions.overflow_dialog import CargoTile, OverflowState, _reading_order
        self.looks += 1
        names = {id(e): n for n, e in self.elements.items()}
        qty = {n: q for n, q, _x, _y in SVEAR}
        return OverflowState(
            pending=self.waiting or None, cargo_used=5373 - self.free, cargo_capacity=5373,
            tiles=[CargoTile(qty[names[id(e)]], e)
                   for e in _reading_order(self.elements.values())],
            receive=self.receive)

    def tap(self, el, **_kw):
        if el is self.receive:
            self.tapped.append("Receive")
        elif el.label == "Ok":
            freed = {n: q for n, q, _x, _y in SVEAR}[self.tapped[-1]]
            self.open = False                       # the card closes
            taken = min(freed, self.waiting)
            self.waiting -= taken
            self.free += freed - taken
        else:
            self.open = True
            self.tapped.append(next(n for n, e in self.elements.items() if e is el))


class ItStopsWhenEverythingIsAboard(unittest.TestCase):
    """User, 2026-12-14, of frame 119: "all the cookies are already loaded, there is no need
    to continue to check. It can simply receive"."""

    def _clear(self):
        hold = _SvearHold()
        probe = lambda _c, _t, state, **_kw: [
            {"name": n, "qty": t.qty, "tile": t}
            for t in state.tiles for n, e in hold.elements.items() if e is t.element]
        discard = lambda _els: hold.open and types.SimpleNamespace(
            name=hold.tapped[-1], selected={n: q for n, q, _x, _y in SVEAR}[hold.tapped[-1]], held=None, qty_field=None,
            ok=_el("Ok", 1300), cancel=None)
        with mock.patch("actions.overflow_dialog.read_overflow", lambda _e: hold.card()), \
             mock.patch("actions.overflow_dialog.probe_tiles", probe), \
             mock.patch("actions.overflow_dialog.read_discard", lambda els: discard(els) or None):
            res = clear_overflow(
                output_good="Holiday Cookie",
                needs_per_round={"Flour": 191, "Honey": 148, "Butter": 74, "Ginger": 74},
                reserves={"water": 368, "food": 368}, last_round=True,
                capture_fn=lambda: object(), tap_fn=lambda *a: None, omni_fn=lambda _f: [],
                ui_mod=types.SimpleNamespace(tap_element=hold.tap),
                type_qty_fn=lambda *a, **k: True)
        return hold, res

    def test_it_receives_as_soon_as_nothing_waits(self):
        hold, res = self._clear()
        # 226 + 226 cover the 330; Honey and Flour are never opened.
        self.assertEqual(hold.tapped, ["Ginger", "Butter", "Receive"])
        self.assertEqual(res["sacrificed"], 0)

    def test_a_PIXEL_of_y_does_not_change_the_order(self):
        """It ran Ginger, FLOUR, then missed Butter and Honey, whose tiles had slid left."""
        hold, _res = self._clear()
        self.assertEqual(hold.tapped[:2], ["Ginger", "Butter"])


if __name__ == "__main__":
    unittest.main()
