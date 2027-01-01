"""A single digit in the keypad's wide field read as nothing, was taken for an empty field and typed
again: 4 became 44, and the discard was given up (Qashqai, 2027-01-01)."""
import unittest
from pathlib import Path

_FRAME = Path(__file__).resolve().parents[1] / "stage_suite/frames/keypad_a_lone_4.png"


@unittest.skipUnless(_FRAME.exists(), "needs the captured frame")
class TestALoneDigit(unittest.TestCase):

    def test_it_is_read(self):
        from PIL import Image

        from actions.market_actions import detect_keypad_grid, keypad_display_value
        frame = Image.open(_FRAME).convert("RGB")
        self.assertEqual(keypad_display_value(frame), 4)
        self.assertIn("close", detect_keypad_grid(frame))


if __name__ == "__main__":
    unittest.main()
