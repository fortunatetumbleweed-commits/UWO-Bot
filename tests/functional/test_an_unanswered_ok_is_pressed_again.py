"""Edinburgh, 2026-12-29: the first press on a sale's OK was not answered, and left it paler."""
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite/frames"
_BEFORE, _AFTER = (_FRAMES / f"sale_result_ok_{n}.png" for n in ("0065", "0067"))


@unittest.skipUnless(_BEFORE.exists() and _AFTER.exists(), "recorded frames are not here")
class TestTheCardThatStayed(unittest.TestCase):

    def test_both_looks_press_the_same_ok(self):
        from brain.commit_actions import tap_one_positive
        pressed = []
        with patch("brain.commit_actions.time.sleep"):
            for path in (_BEFORE, _AFTER):
                frame = Image.open(path).convert("RGB")
                self.assertTrue(tap_one_positive(goal_keywords=["ok", "confirm"],
                                                 capture_fn=lambda f=frame: f,
                                                 tap_fn=lambda x, y: pressed.append((x, y))))
        self.assertEqual(len(pressed), 2)
        for x, y in pressed:
            self.assertTrue(1092 < x < 1308 and 828 < y < 903, pressed)


if __name__ == "__main__":
    unittest.main()
