"""Bremen, 2026-12-24: the purchase page before and after 486 Flour went in the cart."""
import os
import types
import unittest

_FRAMES = "tests/stage_suite/frames"


def _open(name):
    from PIL import Image
    path = os.path.join(_FRAMES, name)
    if not os.path.exists(path):
        raise unittest.SkipTest(f"stage frame not available: {path}")
    return Image.open(path).convert("RGB")


# Where the shop tiles are tapped: the middle of each card.
_SHOP = [types.SimpleNamespace(name="Quill", tap_x=1130, tap_y=316),
         types.SimpleNamespace(name="Flour", tap_x=1566, tap_y=316),
         types.SimpleNamespace(name="Knit", tap_x=1566, tap_y=556)]
_CARGO = types.SimpleNamespace(label="Cargo", x1=1822)


class TheCart(unittest.TestCase):

    def test_the_flour_is_seen_and_named(self):
        from vision.region_detectors.cart import goods_in_cart
        self.assertEqual(["Flour"],
                         goods_in_cart(_open("bremen_flour_in_cart.png"), [_CARGO], _SHOP))

    def test_the_goods_already_aboard_are_not_in_the_cart(self):
        from vision.region_detectors.cart import goods_in_cart
        self.assertEqual([], goods_in_cart(_open("bremen_empty_cart.png"), [_CARGO], _SHOP))


if __name__ == "__main__":
    unittest.main()
