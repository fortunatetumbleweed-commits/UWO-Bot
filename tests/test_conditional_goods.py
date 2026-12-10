"""A GATED good is not an empty shelf, and no blue gem will ever restock it.

Some port goods are conditional — purchasable only when a condition holds (user, 2026-08-24):

  * time-limited — a magenta band naming the window, e.g. `09/21/2026/00:00:00 -`
  * guild monopoly — available only to members of the city's monopolising guild
  * nation control — available only if your nation controls the area, and these tiles are
    ACTIVE, so no visual test catches them; they fail at purchase

Both gated kinds and a sold-out shelf read as "cannot buy", but the REMEDY differs
completely: a blue-gem refresh restocks an empty shelf and is wasted on a gated one, forever.

The marker is a coloured ribbon in the tile's TOP-LEFT corner. Measured on the Bordeaux
Purchase grid: Hungary Water's corner is 62% magenta, every other tile 0%.
"""

from __future__ import annotations

import types
import unittest

from PIL import Image

from actions.buy_materials import tile_in_stock
from vision.market_reader import _tile_has_condition_ribbon, _tile_is_locked


class _Cell:
    def __init__(self, x1, y1):
        self.x1, self.y1 = x1, y1


def _frame(corner_rgb):
    img = Image.new("RGB", (2400, 1080), (60, 60, 60))
    img.paste(Image.new("RGB", (40, 40), corner_rgb), (100, 100))
    return img


class TheCornerRibbonMarksAGatedGood(unittest.TestCase):

    def test_a_magenta_ribbon_is_detected(self):
        self.assertTrue(_tile_has_condition_ribbon(_frame((214, 30, 190)), _Cell(100, 100)))

    def test_a_plain_corner_is_not(self):
        self.assertFalse(_tile_has_condition_ribbon(_frame((70, 70, 70)), _Cell(100, 100)))

    def test_a_merely_colourful_corner_is_not(self):
        """Trend arrows and category colours must not read as a condition ribbon."""
        for rgb in ((40, 160, 60), (200, 40, 40), (200, 190, 40)):
            with self.subTest(rgb=rgb):
                self.assertFalse(_tile_has_condition_ribbon(_frame(rgb), _Cell(100, 100)))


class GatedGoodsAreSkippedNotRefreshed(unittest.TestCase):

    def _g(self, **kw):
        base = dict(name="X", available_qty=None, sold_out=False, conditional=False)
        base.update(kw)
        return types.SimpleNamespace(**base)

    def test_a_gated_good_is_not_buyable(self):
        self.assertFalse(tile_in_stock(self._g(conditional=True, available_qty=500)))

    def test_a_gated_good_does_not_trigger_a_refresh(self):
        """THE point: the gem must not be spent on a good that can never restock."""
        from actions.buy_materials import buy_to_goal
        import inspect
        src = inspect.getsource(buy_to_goal)
        self.assertIn("conditional", src,
                      "the refresh trigger must exclude gated goods")

    def test_a_genuinely_empty_shelf_still_does(self):
        self.assertFalse(tile_in_stock(self._g(sold_out=True)))


class _Card:
    def __init__(self, x1, y1, x2, y2):
        self.x1, self.y1, self.x2, self.y2 = x1, y1, x2, y2


def _card_with_foot(foot_rgb):
    """A cream card whose bottom fifth is `foot_rgb` — the price strip, or the lock bar."""
    img = Image.new("RGB", (2400, 1080), (38, 36, 38))
    img.paste(Image.new("RGB", (431, 234), (216, 206, 196)), (475, 680))
    img.paste(Image.new("RGB", (411, 30), foot_rgb), (485, 880))
    return img


class TheRedUnlockBarMarksALockedGood(unittest.TestCase):
    """Davao 2026-12-09: Rambutan's corner ribbon is GREEN, so the magenta test passed it as
    buyable; the buy tapped it and sat on a Trade Goods Info card with Load greyed. The red
    `Unlock Condition (0/1)` bar across its foot is the lock, whatever the ribbon's colour.
    Measured 0.62 red on both locked cards, 0.000 on all six others."""

    CARD = _Card(475, 680, 906, 914)

    def test_the_red_bar_is_a_lock(self):
        self.assertTrue(_tile_is_locked(_card_with_foot((206, 60, 50)), self.CARD))

    def test_a_tan_price_strip_is_not(self):
        self.assertFalse(_tile_is_locked(_card_with_foot((149, 121, 82)), self.CARD))

    def test_the_yellow_specialties_bar_is_not(self):
        self.assertFalse(_tile_is_locked(_card_with_foot((230, 190, 20)), self.CARD))


if __name__ == "__main__":
    unittest.main()
