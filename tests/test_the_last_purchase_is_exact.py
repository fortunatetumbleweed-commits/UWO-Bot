"""The last purchase takes what is still needed, not the shelf.

Live 2026-12-24 at Lübeck: 972 of 1,295 Flour aboard, a shelf of 486, and the bot bought all 486. The
163 it did not need went back through a trim leg of three minutes (user: "it could just buy what is
needed at the last round, that would save the trimming step").
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

from brain.activities import market_buy_exact
from brain.activities.market import Hold, MarketActivity
from brain.activities.market_buy import on_goods_info, on_purchase_page
from brain.market_ledger import MarketLedger
from brain.market_state import MarketState


def _tile(name, qty):
    return types.SimpleNamespace(name=name, available_qty=qty, sold_out=(qty == 0),
                                 conditional=False, season=None)


def _state(**held):
    s = MarketState()
    s.ledger = MarketLedger()
    s.ledger.seed(held)
    return s


def _page(state, orders, rows, *, bulk_on, cost=0):
    """One step on the purchase page: (result, taps, what the bulk box was set to)."""
    taps, box = [], []
    commit = types.SimpleNamespace(cx=1959, cy=997, verb="purchase", cost=str(cost))
    where = {"Flour": (1566, 316), "Butter": (700, 316)}
    with mock.patch("vision.market_reader.read_market_page_omni", return_value=rows), \
         mock.patch("actions.buy_materials._find_purchase_commit", return_value=commit), \
         mock.patch("actions.buy_materials._find_material_tile",
                    side_effect=lambda els, m: where[m]), \
         mock.patch("actions.market_actions._is_bulk_mode_on", return_value=bulk_on), \
         mock.patch("brain.activities.market_buy._note_seasons"), \
         mock.patch("brain.activities.market_buy._safe_total", return_value=None):
        out = on_purchase_page(state, types.SimpleNamespace(orders=orders), "Lübeck",
                               frame=object(), capture_fn=lambda: object(),
                               tap_fn=lambda *a: taps.append(a), omni_fn=lambda f: [],
                               set_bulk_fn=lambda on, _f: box.append(on))
    return out, taps, box


class WhichPurchasesAreExact(unittest.TestCase):

    def test_a_shelf_over_the_need_turns_the_box_off_first(self):
        s = _state(flour=972)
        _out, taps, box = _page(s, {"Flour": 1295}, [_tile("Flour", 486)], bulk_on=True)
        self.assertEqual(([], [False]), (taps, box))

    def test_then_the_tile_is_tapped_for_the_323_still_needed(self):
        s = _state(flour=972)
        _out, taps, _box = _page(s, {"Flour": 1295}, [_tile("Flour", 486)], bulk_on=False)
        self.assertEqual([(1566, 316)], taps)
        self.assertEqual(("Flour", 323), (s.exact_good, s.exact_qty))

    def test_a_shelf_under_the_need_is_taken_whole(self):
        s = _state(flour=486)
        out, taps, _box = _page(s, {"Flour": 1295}, [_tile("Flour", 486)], bulk_on=True)
        self.assertEqual("staged", out["do"])
        self.assertIsNone(s.exact_good)

    def test_a_shelf_that_is_exactly_the_need_is_taken_whole(self):
        s = _state(flour=809)
        out, _taps, _box = _page(s, {"Flour": 1295}, [_tile("Flour", 486)], bulk_on=True)
        self.assertEqual("staged", out["do"])

    def test_whole_shelves_go_first_and_only_they_are_tapped(self):
        s = _state(flour=0, butter=0)
        _out, taps, _box = _page(s, {"Butter": 434, "Flour": 1295},
                                 [_tile("Butter", 1692), _tile("Flour", 486)], bulk_on=True)
        self.assertEqual([(1566, 316)], taps, "Flour whole now; Butter exactly, afterwards")

    def test_a_shelf_nobody_could_read_is_not_called_too_big(self):
        s = _state(flour=972)
        out, _taps, _box = _page(s, {"Flour": 1295}, [_tile("Flour", None)], bulk_on=True)
        self.assertNotEqual("opened the goods card", out["do"])
        self.assertIsNone(s.exact_good)


class TheCardAndTheKeypad(unittest.TestCase):

    def _open(self):
        s = _state(flour=972)
        s.exact_good, s.exact_qty = "Flour", 323
        return s

    def _card(self, state, field):
        taps = []
        with mock.patch("actions.sell_goods._find_qty_field", return_value=field), \
             mock.patch("vision.overlay.detect_overlay",
                        return_value=types.SimpleNamespace(bbox=(0, 0, 9, 9))):
            out = on_goods_info(state, None, frame=object(),
                                tap_fn=lambda *a: taps.append(a), omni_fn=lambda f: [])
        return out, taps

    def test_the_amount_is_tapped_and_not_max(self):
        _out, taps = self._card(self._open(), (1526, 719, 486))
        self.assertEqual([(1526, 719)], taps)

    def test_a_card_that_offers_less_goes_back_to_the_bulk_tap(self):
        s = self._open()
        out, taps = self._card(s, (1526, 719, 200))
        self.assertEqual(("dismiss", []), (out["do"], taps))
        self.assertIn("flour", s.exact_refused)
        after, _taps, _box = _page(s, {"Flour": 1295}, [_tile("Flour", 486)], bulk_on=True)
        self.assertEqual("staged", after["do"], "whole, and the trim sells the rest as before")

    def _type(self, state, ok):
        taps, typed = [], []
        with mock.patch("actions.sail_actions._find_button", return_value=(1313, 945)):
            out = market_buy_exact.on_keypad(
                state, frame=object(), capture_fn=lambda: object(),
                tap_fn=lambda *a: taps.append(a),
                type_qty_fn=lambda n, **_k: typed.append(n) or ok)
        return out, taps, typed

    def test_the_amount_is_typed_and_loaded(self):
        s = self._open()
        _out, taps, typed = self._type(s, True)
        self.assertEqual(([323], [(1313, 945)]), (typed, taps))
        self.assertTrue(s.exact_loaded)

    def test_an_amount_that_would_not_confirm_is_not_loaded(self):
        s = self._open()
        out, taps, _typed = self._type(s, False)
        self.assertEqual(("dismiss", []), (out["do"], taps))

    def test_the_keypad_is_the_buys_only_when_it_opened_one(self):
        import brain.market_context as ctx
        act = MarketActivity(capture_fn=lambda: object(), tap_fn=lambda *a: None,
                             omni_fn=lambda f: [])
        goal = Hold(orders={"Flour": 1295})
        with mock.patch.object(act, "_classify", return_value=ctx.QUANTITY_DIALOG), \
             mock.patch.object(act, "_port_name", return_value=""), \
             mock.patch.object(act, "_frame", return_value=object()), \
             mock.patch("brain.activities.market_buy_exact.on_keypad",
                        return_value={"do": "loaded the exact amount"}) as typed:
            self.assertIsNone(act.on_dialog(None, goal))
            act._state.exact_good, act._state.exact_qty = "Flour", 323
            self.assertIsNotNone(act.on_dialog(None, goal))
        typed.assert_called_once()


class AfterItIsLoaded(unittest.TestCase):

    def _loaded(self):
        s = _state(flour=972)
        s.exact_good, s.exact_qty, s.exact_loaded = "Flour", 323, True
        s.exact_bulk_off = True
        s.shelf_before_cart = (("Flour", 486),)
        return s

    def test_the_price_commits_it(self):
        s = self._loaded()
        out, taps, _box = _page(s, {"Flour": 1295}, [_tile("Flour", 163)], bulk_on=False,
                                cost=58000)
        self.assertEqual(("committed", [(1959, 997)]), (out["do"], taps))
        self.assertIsNone(s.exact_good)

    def _confirm(self, committed, card):
        act = MarketActivity()
        act._state.exact_committed = committed
        with mock.patch.object(act, "_classify", return_value="confirm_dialog"), \
                mock.patch.object(act, "_frame", return_value=object()), \
                mock.patch("brain.activities.market._ctx.confirm_card_purchase", return_value=card), \
                mock.patch("brain.commit_actions.tap_one_positive", return_value=True):
            act._on_our_dialog(Hold(orders={card[0]: 147}), "Hangzhou")
        return act._state.purchase_in_flight

    def test_the_amount_typed_outweighs_the_card(self):
        """Live 2026-12-25 at Hangzhou: 147 typed, 147 aboard, and the card read as 447."""
        self.assertEqual(("Pottery", 147), self._confirm(("Pottery", 147), ("Pottery", 447)))

    def test_a_whole_shelf_or_another_good_goes_by_the_card(self):
        self.assertEqual(("Diamond", 151), self._confirm(None, ("Diamond", 151)))
        self.assertEqual(("Diamond", 151), self._confirm(("Pottery", 147), ("Diamond", 151)))

    def test_what_was_typed_is_kept_for_the_card_only_when_it_was_loaded(self):
        s = self._loaded()
        _page(s, {"Flour": 1295}, [_tile("Flour", 163)], bulk_on=False, cost=58000)
        self.assertEqual(("Flour", 323), s.exact_committed)
        _page(s, {"Flour": 1295}, [_tile("Flour", 163)], bulk_on=False, cost=58000)
        self.assertIsNone(s.exact_committed)

    def test_a_price_that_did_not_read_never_loads_it_twice(self):
        s = self._loaded()
        does = []
        for _ in range(4):
            out, taps, box = _page(s, {"Flour": 1295}, [_tile("Flour", 163)], bulk_on=False)
            self.assertEqual(([], []), (taps, box))
            does.append(out["do"])
        self.assertEqual(["waited"] * 3 + ["blocked"], does)

    def test_the_box_goes_back_on_however_the_visit_ends(self):
        for why in ("goal met", "nothing here is still wanted"):
            act = MarketActivity(capture_fn=lambda: object(), tap_fn=lambda *a: None,
                                 omni_fn=lambda f: [])
            act._state = _state(flour=1295)
            act._state.exact_bulk_off = True
            with mock.patch.object(act, "_frame", return_value=object()), \
                 mock.patch("brain.activities.market_buy.on_purchase_page",
                            return_value={"do": "finished", "why": why}), \
                 mock.patch("brain.activities.market.remember_the_hold"), \
                 mock.patch("actions.market_actions._ensure_bulk_mode") as box:
                res = act._on_purchase_page(Hold(orders={"Flour": 1295}), "Lübeck")
            self.assertEqual("finished", res.status)
            self.assertIs(True, box.call_args[0][0])
            self.assertFalse(act._state.exact_bulk_off)


if __name__ == "__main__":
    unittest.main()
