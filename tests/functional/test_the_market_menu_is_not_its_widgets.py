"""Live 2026-12-14, Benghazi: `Purchase` was on the screen and the menu read was the three widget
boxes beneath it, so the run stopped with one material left to buy.

The left column holds two regions: the menu, on a see-through layer over the scene, and the
widgets, on solid boxes. Separating them by their backgrounds keeps the widgets out of the menu
whatever the word list says."""
import os
import unittest
from unittest import mock

_DIR = "tests/stage_suite/frames/"
_BENGHAZI = _DIR + "benghazi_sell_page_two_goods.png"
_LONDON = _DIR + "london_sell_page_argan_oil.png"
_SVEAR = _DIR + "svear_barter_cannot_exchange.png"
_UNDER_A_CARD = _DIR + "sell_card_butter_596.png"           # a dialog dims the widgets to ~110
_SPLIT = _DIR + "benghazi_trim_whole_stacks_in_cart.png"   # Purchase boxed tight, Sell full-row
_HUTU = _DIR + "hutu_trade_count_four_slots.png"           # a place sign inside Barter's span
_LIT = _DIR + "las_palmas_purchase_lit_row_boxed_with_glow.png"  # Purchase boxed 104 tall, Sell 114 below
_WIDGETS = ("trade points", "trade info", "language effect")


def _load(path):
    if not os.path.exists(path):
        raise unittest.SkipTest("stage frame not available")
    from PIL import Image
    return Image.open(path).convert("RGB")


def _menu(frame, use_pixels=True):
    from vision.omniparser import parse_fast_cached
    from vision.region_detectors.left_menu import detect_left_menu
    menu = detect_left_menu(list(parse_fast_cached(frame)), frame.width, frame.height,
                            frame=frame if use_pixels else None)
    return [l.strip().lower() for l in menu.labels()]


class TheMarketsMenu(unittest.TestCase):

    def test_both_tabs_are_found(self):
        frame = _load(_BENGHAZI)
        from actions.buy_materials import _purchase_menu_item, _sell_menu_item
        (_x, buy_y), (_x2, sell_y) = _purchase_menu_item(frame), _sell_menu_item(frame)
        self.assertAlmostEqual(buy_y, 162, delta=15)
        self.assertAlmostEqual(sell_y, 278, delta=15)

    def test_the_sell_tab_is_found_beside_a_lit_purchase_row(self):
        frame = _load(_LIT)
        from actions.buy_materials import _sell_menu_item
        self.assertAlmostEqual(_sell_menu_item(frame)[1], 275, delta=15)

    def test_the_widgets_lose_even_when_the_words_say_menu(self):
        # The word list that lost the run: Trade Points and Trade Info as menu commands.
        import vision.region_detectors.left_menu as lm
        old = lm._MENU_WORDS + ("trade info", "trade points")
        for path in (_BENGHAZI, _LONDON, _UNDER_A_CARD, _SPLIT):
            frame = _load(path)
            with mock.patch.object(lm, "_MENU_WORDS", old):
                self.assertEqual(_menu(frame), ["purchase", "sell"], path)


class TheRegionsAreTheirBackgrounds(unittest.TestCase):

    def test_every_widget_is_on_a_solid_box_and_no_tab_is(self):
        from vision.omniparser import parse_fast_cached
        from vision.region_detectors.left_menu import opaque_boxes
        for path in (_BENGHAZI, _LONDON):
            frame = _load(path)
            boxes = opaque_boxes(frame)

            def boxed(e):
                return any(x1 <= e.cx <= x2 and y1 <= e.cy <= y2 for x1, y1, x2, y2 in boxes)
            seen = {}
            for e in parse_fast_cached(frame):
                label = (e.label or "").strip().lower()
                if e.cx < 500 and (label in _WIDGETS or label in ("purchase", "sell")):
                    seen[label] = boxed(e)
            self.assertEqual(seen, {"purchase": False, "sell": False, "trade points": True,
                                    "trade info": True, "language effect": True}, path)

    def test_a_village_menu_has_no_solid_box_to_lose(self):
        frame = _load(_SVEAR)
        from vision.region_detectors.left_menu import opaque_boxes
        self.assertEqual(opaque_boxes(frame), [])
        self.assertEqual(_menu(frame)[:5],
                         ["explore", "gifting", "loot", "recruit crew", "barter"])

    def test_a_sign_below_the_menu_is_not_a_row(self):
        frame = _load(_HUTU)
        self.assertEqual(_menu(frame), ["explore", "gifting", "loot", "recruit crew", "barter"])


if __name__ == "__main__":
    unittest.main()
