"""A cart that did not read is a reason to look again, never a reason to pay.

Live 2026-10-11 at Calais, gathering Azurite for the Çaydanlik barter. The shelf held 145,
the bot staged every one of them, and the cart showed `145` beside a lit `58,000 Purchase`.
It then refreshed the shelf TEN TIMES — 445 blue gems, 96,261,578,663 ducats untouched,
`bought_total: 0` — and never once tapped Purchase.

    18:05:16  tap (1448,314)   stage Azurite -> 145 into the cart
    18:05:30  tap (1399,160)   restock
    18:06:11  tap (1307,826)   Replenish Stock -> OK
    ...                        x9 more, the price escalating 40 -> 60 -> 70 -> 80 -> 99
    (1959,996) — Purchase — is never tapped in the whole run

TWO CAUSES, ONE ENUMERATED, TWICE OVER — Guiding Principle #3 in both halves:

  * the pill cropped and re-OCR'd as `00o Purchase 58,C`. `_split_verb_cost` files a token
    as the cost only when it is ALL digits, so `58,C` was filed as a VERB and the cost came
    out EMPTY. `_cost_of` turns that into 0, which is also what an empty cart returns.
  * a shelf tile with no stock means the shop is out — or that WE took it. Having staged all
    145, the bot read its own cart's contents as an empty shop and paid to refill it.

The clean `58,000` was in the parse the whole time, as its own text element inside the very
same bbox (measured: `'58,000'` @ (1959,996), `'Purchase'` @ (2112,997)). Only our second
look at the pixels was bad — so ask the parse before trusting a re-OCR, and when the cart
cannot be read at all, refuse the gem.
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

from brain.activities.market import Hold
from brain.activities.market_buy import _cart_reading_is_doubtful, on_purchase_page
from brain.market_ledger import MarketLedger
from brain.market_state import MarketState
from vision.region_detectors.commit_button import _cost_from_elements, _split_verb_cost


def _el(label, cx, cy):
    return types.SimpleNamespace(content=label, label=label, cx=cx, cy=cy)


class OneBadGlyphLosesTheWholePrice(unittest.TestCase):
    """The root cause, pinned as measured."""

    def test_the_calais_pill_yields_no_cost(self):
        verb, cost = _split_verb_cost("00o Purchase 58,C")
        self.assertEqual("", cost, "this is the 0 that was read as an empty cart")
        self.assertIn("58,C", verb, "the price was filed as part of the verb")

    def test_a_clean_pill_still_splits(self):
        self.assertEqual(("Purchase", "58,000"), _split_verb_cost("58,000 Purchase"))


class ThePriceIsRecoveredFromTheParse(unittest.TestCase):
    """The number was never missing from the frame — only from our re-OCR of it."""

    BBOX = (1683, 958, 2235, 1034)      # the Calais pill, measured

    def test_the_clean_element_inside_the_pill_is_used(self):
        els = [_el("58,000", 1959, 996), _el("Purchase", 2112, 997)]
        self.assertEqual("58,000", _cost_from_elements(els, *self.BBOX))

    def test_an_element_outside_the_pill_is_not(self):
        """`881/4,924` and the gem counters are numbers too, and none of them is the price."""
        els = [_el("111,044", 1651, 46), _el("3,967", 1847, 50), _el("145", 1754, 326)]
        self.assertEqual("", _cost_from_elements(els, *self.BBOX))

    def test_an_empty_cart_recovers_nothing(self):
        """A pill reading just `Purchase` must keep reporting an empty cart."""
        self.assertEqual("", _cost_from_elements([_el("Purchase", 2112, 997)], *self.BBOX))


class AnUnreadableCartIsNotAnEmptyOne(unittest.TestCase):
    """Digits stranded in the verb are the tell — a clean empty pill reads `Purchase`."""

    def test_the_calais_verb_is_doubtful(self):
        self.assertTrue(_cart_reading_is_doubtful(
            types.SimpleNamespace(verb="00o Purchase 58,C")))

    def test_a_clean_verb_is_not(self):
        self.assertFalse(_cart_reading_is_doubtful(types.SimpleNamespace(verb="Purchase")))


class APriceReadInPiecesIsStillAPrice(unittest.TestCase):
    """Live 2026-12-24 at Bremen: `94,770` re-OCR'd as `770 94,` with 486 Flour in the cart."""

    def _detect(self, elements, text):
        from PIL import Image
        from vision.region_detectors import commit_button as cb
        pill = types.SimpleNamespace(element_type="button", label="", content="", cx=2077,
                                     cy=998, x1=1802, y1=960, x2=2352, y2=1036)
        with mock.patch.object(cb, "read_text", return_value=text), \
             mock.patch.object(cb, "yellow_fraction", return_value=0.37), \
             mock.patch.object(cb, "_drop_anything_inside_a_goods_tile",
                               side_effect=lambda out, *_: out):
            return cb.detect_commit_buttons([pill] + elements,
                                            Image.new("RGB", (2400, 1080)))[0]

    def test_the_parse_mends_it(self):
        got = self._detect([_el("94,770", 2077, 998)], "770 94, Purchase")
        self.assertEqual("94,770", got.cost)

    def test_unmended_it_is_doubtful_and_never_a_number(self):
        from actions.buy_materials import _cost_of
        got = self._detect([], "770 94, Purchase")
        self.assertEqual(0, _cost_of(got))
        self.assertTrue(_cart_reading_is_doubtful(got))

    def test_a_zero_price_is_an_empty_cart(self):
        self.assertFalse(_cart_reading_is_doubtful(
            types.SimpleNamespace(verb="Purchase", cost="0")))


class Tile:
    def __init__(self, name, qty, active=True):
        self.name, self.available_qty = name, qty
        self.sold_out, self.is_active = (qty == 0), active
        self.season = None


class TheEmptyShelfBranchRefusesToPayOnADoubtfulCart(unittest.TestCase):
    """The branch that spent the 445 gems, driven from both sides."""

    def _tick(self, verb, taps):
        commit = types.SimpleNamespace(cx=1959, cy=996, verb=verb)
        state = MarketState(ledger=MarketLedger())
        state.ledger.seed({"azurite": 0})
        with mock.patch("vision.market_reader.read_market_page_omni",
                        return_value=[Tile("Azurite", 0)]), \
             mock.patch("actions.buy_materials._find_purchase_commit", return_value=commit), \
             mock.patch("actions.buy_materials._cost_of", return_value=0), \
             mock.patch("actions.buy_materials._find_material_tile", return_value=None), \
             mock.patch("actions.market_actions._is_bulk_mode_on", return_value=True), \
             mock.patch("memory.market_kb.note_season"), \
             mock.patch("vision.region_detectors.market_restock.find_restock_button",
                        return_value=types.SimpleNamespace(cx=1399, cy=160, timer="00.29.55")):
            return on_purchase_page(state, Hold(orders={"Azurite": 1015}), "Calais",
                                    frame=object(), capture_fn=lambda: object(),
                                    tap_fn=lambda *a: taps.append(a),
                                    omni_fn=lambda _f: [], set_bulk_fn=lambda *a: None)

    def test_a_doubtful_cart_taps_nothing(self):
        taps = []
        res = self._tick("00o Purchase 58,C", taps)
        self.assertEqual("waited", res.get("do"))
        self.assertEqual([], taps, "the restock at (1399,160) must not be tapped")

    def test_a_loaded_cart_whose_button_did_not_read_is_looked_at_again(self):
        """It answered BLOCKED after three looks, which ended the purchase. The dispatcher counts
        the looks (user, 2026-12-12), so every one of them is the same answer and taps nothing."""
        taps = []
        with mock.patch("vision.region_detectors.cart.goods_in_cart", return_value=["Azurite"]):
            for _look in range(5):
                res = self._tick("", taps)
                self.assertEqual("unread", res.get("do"))
        self.assertEqual([], taps)

    def test_a_readable_empty_cart_is_still_allowed_to_refresh(self):
        """The guard must not cost the bot the refreshes it is right to buy."""
        taps = []
        res = self._tick("Purchase", taps)
        self.assertNotEqual(
            "the cart did not read, so an empty shelf proves nothing yet", res.get("why"),
            "a clean empty pill is a genuine empty cart and must reach the refresh logic")


if __name__ == "__main__":
    unittest.main()
