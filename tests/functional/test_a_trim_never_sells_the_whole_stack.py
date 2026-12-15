"""Live 2026-12-14, Benghazi. The idle lock swallowed the tap that turns `Put In Bulk` off, and
the trim of 417 spare Mutton put all 1,287, and all 875 Almond, in the sell cart.
"""
import os
import unittest
from types import SimpleNamespace

from brain.activities.market_trim import on_sell_page
from brain.market_state import MarketState

_FRAMES = "tests/stage_suite/frames/"
_KEEP = {"Almond": 870, "Mutton": 870, "Myrrh": 435}


class OnTheRealScreens(unittest.TestCase):

    def _look(self, name, state):
        if not os.path.exists(_FRAMES + name):
            self.skipTest("stage frame not available")
        from PIL import Image
        from vision.omniparser import parse_fast_cached
        taps, bulk = [], []
        out = on_sell_page(state, SimpleNamespace(keep_qty=dict(_KEEP)),
                           frame=Image.open(_FRAMES + name).convert("RGB"),
                           tap_fn=lambda x, y: taps.append((x, y)),
                           omni_fn=parse_fast_cached,
                           set_bulk_fn=lambda on, _f: bulk.append(on))
        return out, taps, bulk

    def test_the_box_is_read_again_before_any_tile_is_tapped(self):
        state = MarketState()
        state.trim_bulk_off = True                   # what it believed
        out, taps, bulk = self._look("benghazi_trim_bulk_still_on.png", state)
        self.assertEqual((taps, bulk, out["do"]), ([], [False], "waited"))

    def test_whole_stacks_in_the_cart_are_never_sold(self):
        state = MarketState()
        state.trim_bulk_off = True
        state.trim_staged["Mutton"] = 417            # even if it believes it staged the surplus
        for _ in range(3):
            out, taps, _bulk = self._look("benghazi_trim_whole_stacks_in_cart.png", state)
            self.assertEqual(taps, [])
        self.assertEqual(out["do"], "finished")


if __name__ == "__main__":
    unittest.main()
