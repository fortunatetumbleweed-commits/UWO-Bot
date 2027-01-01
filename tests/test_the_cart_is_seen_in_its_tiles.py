"""The cart is what the right panel shows in colour, not what the price reads as.

Live 2026-12-24 at Bremen: 486 Flour in the cart, `94,770` read as `770 94,`, a cost of 0, and two
refreshes bought for a shelf that was empty because the bot had just taken it.
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

from PIL import Image, ImageDraw

from brain.activities.market_buy import on_purchase_page
from brain.market_ledger import MarketLedger
from brain.market_state import MarketState
from vision.region_detectors.cart import cart_tiles


def _panel(*, crosses=(), ribbon=False):
    im = Image.new("RGB", (2400, 1080), (215, 205, 195))
    d = ImageDraw.Draw(im)
    for right, top in crosses:
        d.rectangle([right - 120, top, right - 1, top + 119], fill=(70, 60, 50))
        d.rectangle([right - 28, top, right - 1, top + 27], fill=(215, 40, 45))
        d.line([right - 22, top + 6, right - 7, top + 21], fill="white", width=3)
        d.line([right - 7, top + 6, right - 22, top + 21], fill="white", width=3)
    if ribbon:                               # the season ribbon, on a shop tile
        d.rectangle([1742, 202, 1770, 230], fill=(215, 40, 45))
    return im


_CARGO = types.SimpleNamespace(label="Cargo", x1=1822)


class TheTiles(unittest.TestCase):

    def test_one_tile_per_red_x(self):
        im = _panel(crosses=[(1933, 267), (2070, 267)])
        self.assertEqual([(1813, 267, 1933, 387), (1950, 267, 2070, 387)],
                         cart_tiles(im, [_CARGO]))

    def test_no_x_is_an_empty_cart(self):
        self.assertEqual([], cart_tiles(_panel(ribbon=True), [_CARGO]))

    def test_no_panel_is_not_an_empty_cart(self):
        self.assertIsNone(cart_tiles(_panel(), []))


def _tick(state, *, cart, verb="Purchase", cost="", qty=0):
    commit = types.SimpleNamespace(cx=1959, cy=997, verb=verb, cost=cost)
    rows = [types.SimpleNamespace(name="Flour", available_qty=qty, sold_out=qty == 0,
                                  conditional=False)]
    taps = []
    with mock.patch("vision.market_reader.read_market_page_omni", return_value=rows), \
         mock.patch("vision.region_detectors.cart.goods_in_cart", return_value=cart), \
         mock.patch("actions.buy_materials._find_purchase_commit", return_value=commit), \
         mock.patch("actions.buy_materials._find_material_tile", return_value=(1566, 316)), \
         mock.patch("actions.market_actions._is_bulk_mode_on", return_value=True), \
         mock.patch("brain.activities.market_buy._note_seasons"), \
         mock.patch("brain.activities.market_buy._safe_total", return_value=None):
        out = on_purchase_page(state, types.SimpleNamespace(orders={"Flour": 1295}), "Bremen",
                               frame=object(), capture_fn=lambda: object(),
                               tap_fn=lambda *a: taps.append(a), omni_fn=lambda f: [],
                               set_bulk_fn=lambda *a: None)
    return out, taps


def _state():
    s = MarketState()
    s.ledger = MarketLedger()
    return s


class WhatTheBuyDoesWithIt(unittest.TestCase):

    def test_a_loaded_cart_is_bought_though_its_price_did_not_read(self):
        out, taps = _tick(_state(), cart=["Flour"], cost="770 94,")
        self.assertEqual(("committed", [(1959, 997)]), (out["do"], taps))

    def test_a_picture_that_matched_nothing_is_still_a_loaded_cart(self):
        out, _taps = _tick(_state(), cart=["?"])
        self.assertEqual("committed", out["do"])

    def test_the_price_is_still_believed_when_the_tiles_were_not_seen(self):
        for unseen in ([], None):
            out, _taps = _tick(_state(), cart=unseen, cost="94,770")
            self.assertEqual("committed", out["do"])

    def test_an_empty_cart_is_filled(self):
        out, taps = _tick(_state(), cart=[], qty=486)
        self.assertEqual(("staged", [(1566, 316)]), (out["do"], taps))

    def test_a_loaded_cart_without_its_button_buys_no_refresh(self):
        s, does = _state(), []
        for _ in range(4):
            out, taps = _tick(s, cart=["Flour"], verb="")
            self.assertEqual([], taps)
            does.append(out["do"])
        self.assertEqual(["unread"] * 4, does)               # the dispatcher counts the looks


if __name__ == "__main__":
    unittest.main()
