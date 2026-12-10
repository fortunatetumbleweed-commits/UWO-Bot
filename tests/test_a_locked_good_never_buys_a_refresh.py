"""A locked good is not an empty shelf, and no blue gem restocks it.

Live 2026-12-10 at Davao, order {Rambutan: 10}. Rambutan carries the red `Unlock Condition
(0/1)` bar, and the reader now marks it `conditional`. The dispatcher's buy path then listed
it among the EMPTY shelves — `tile_in_stock` is False for a gated good — and tapped the
restock and its OK eleven times: 643 blue gems, the price rising from 1 to 120, for a shelf
that can never fill. The older `buy_to_goal` loop has excluded gated goods from refreshes
since 2026-08-24; this path never did.
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

from brain.activities.market import Hold
from brain.activities.market_buy import on_purchase_page
from brain.market_ledger import MarketLedger
from brain.market_state import MarketState


class Tile:
    def __init__(self, name, qty, *, conditional=False):
        self.name, self.available_qty = name, qty
        self.sold_out, self.is_active = (qty == 0), True
        self.conditional = conditional
        self.season = None


RESTOCK = types.SimpleNamespace(cx=1516, cy=160, timer="00.29.55", currency="blue_gem")


def _tick(tiles, orders, taps):
    commit = types.SimpleNamespace(cx=2076, cy=997, verb="Purchase")
    state = MarketState(ledger=MarketLedger())
    state.ledger.seed({})
    with mock.patch("vision.market_reader.read_market_page_omni", return_value=tiles), \
         mock.patch("actions.buy_materials._find_purchase_commit", return_value=commit), \
         mock.patch("actions.buy_materials._cost_of", return_value=0), \
         mock.patch("actions.buy_materials._find_material_tile", return_value=None), \
         mock.patch("actions.market_actions._is_bulk_mode_on", return_value=True), \
         mock.patch("memory.market_kb.note_season"), \
         mock.patch("vision.region_detectors.market_restock.find_restock_button",
                    return_value=RESTOCK):
        return on_purchase_page(state, Hold(orders=orders), "Davao",
                                frame=object(), capture_fn=lambda: object(),
                                tap_fn=lambda *a: taps.append(a),
                                omni_fn=lambda _f: [], set_bulk_fn=lambda *a: None)


class ALockedGoodNeverBuysARefresh(unittest.TestCase):

    def test_the_davao_case_taps_nothing_and_says_why(self):
        taps = []
        res = _tick([Tile("Rambutan", 166, conditional=True)], {"Rambutan": 10}, taps)
        self.assertEqual([], taps, "the restock at (1516,160) must not be tapped")
        self.assertEqual("finished", res.get("do"))
        self.assertEqual(["Rambutan"], res.get("locked"))

    def test_a_locked_good_does_not_justify_a_refresh_for_another(self):
        """A refresh is market-wide; a locked good must not be the reason one is bought."""
        taps = []
        res = _tick([Tile("Rambutan", 166, conditional=True), Tile("Bronze", 0)],
                    {"Rambutan": 10}, taps)
        self.assertEqual([], taps)
        self.assertEqual("finished", res.get("do"))

    def test_a_genuinely_empty_shelf_still_refreshes(self):
        taps = []
        res = _tick([Tile("Bronze", 0)], {"Bronze": 10}, taps)
        self.assertEqual("refreshed", res.get("do"))
        self.assertEqual([(1516, 160)], [t[:2] for t in taps])


if __name__ == "__main__":
    unittest.main()
