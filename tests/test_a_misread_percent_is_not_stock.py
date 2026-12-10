"""The price index's "%" misread as "0/" is still the index (2026-12-09, Davao).

OmniParser read Pearl's `97%` as `970/`. The index row sits at the bottom-left of the card,
under the thumbnail, so the number fell in the image column — where the tile parser takes
the LARGEST number as the shelf's stock. 970 beat the real badge, 117, and Pearl was
reported with 970 in stock. Elements are the ones parsed from that frame.
"""

from __future__ import annotations

import types
import unittest

from vision.market_reader import _parse_tile_from_button


def _el(label, x1, y1, x2, y2, kind="text"):
    return types.SimpleNamespace(label=label, element_type=kind, x1=x1, y1=y1, x2=x2, y2=y2,
                                 cx=(x1 + x2) // 2, cy=(y1 + y2) // 2)


PEARL = _el("Pearl", 907, 196, 1347, 435, kind="button")


def _pearl(index_text):
    return [_el("Jewelry", 1049, 249, 1162, 294), _el("117", 992, 298, 1042, 328),
            _el("29,160", 1140, 386, 1228, 418), _el(index_text, 932, 388, 984, 414)]


class AMisreadPercentIsNotStock(unittest.TestCase):

    def test_the_badge_stays_the_stock(self):
        good = _parse_tile_from_button(PEARL, _pearl("970/"), "purchase", row_h=239)
        self.assertEqual(good.available_qty, 117)

    def test_and_the_index_is_read_from_it(self):
        good = _parse_tile_from_button(PEARL, _pearl("970/"), "purchase", row_h=239)
        self.assertEqual(good.index_pct, 97)

    def test_a_clean_percent_reads_the_same(self):
        good = _parse_tile_from_button(PEARL, _pearl("97%"), "purchase", row_h=239)
        self.assertEqual((good.available_qty, good.index_pct, good.buy_price), (117, 97, 29160))


if __name__ == "__main__":
    unittest.main()
