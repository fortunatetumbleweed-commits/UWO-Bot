"""Bremen, 2026-12-25: the Flour card says 1/505, and the parse gives 505 alone."""
import os
import unittest

from PIL import Image

_FRAME = "tests/stage_suite/frames/bremen_flour_card_1_of_505.png"


@unittest.skipUnless(os.path.exists(_FRAME), "stage frame not available")
class TheAmount(unittest.TestCase):
    def test_it_is_tapped_though_its_slash_was_lost(self):
        from brain.activities.market_buy_exact import on_goods_info
        from brain.market_state import MarketState
        from vision.omniparser import parse_fast_cached
        state, taps = MarketState(), []
        state.exact_good, state.exact_qty = "Flour", 308
        out = on_goods_info(state, frame=Image.open(_FRAME).convert("RGB"),
                            tap_fn=lambda *a: taps.append(a), omni_fn=parse_fast_cached)
        self.assertEqual(out["do"], "opened the keypad")
        (x, y), = taps
        self.assertTrue(1291 < x < 1767 and 691 < y < 747, (x, y))


if __name__ == "__main__":
    unittest.main()
