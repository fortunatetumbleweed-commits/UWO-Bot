"""The world map one step out, and numbers with their first digit hidden (live 2026-12-17)."""
import unittest
from pathlib import Path

from vision.region_detectors.investment_plates import (LOW, is_from_afar, read_plates,
                                                       read_plates_from_afar)

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"
_AFAR, _BUTTON = (_FRAMES / f"map_{n}.png" for n in ("from_afar", "marseille_behind_a_button"))


def _open(path):
    from PIL import Image
    return Image.open(path).convert("RGB")


@unittest.skipUnless(_AFAR.exists() and _BUTTON.exists(), "captured frames not present")
class TheMapFromAfar(unittest.TestCase):
    def test_every_low_number_in_the_open_is_read_and_nothing_else(self):
        """Ireland 668, Luebeck 800, the Red Sea 800, the Gulf 800. `2,011` behind a castle is none."""
        low = [p.centre for p in read_plates_from_afar(_open(_AFAR)) if p.verdict == LOW and p.whole]
        self.assertEqual(len(low), 4, low)
        for (x, y), (a, b) in zip(sorted(low), ((894, 116), (1241, 119), (1770, 943), (2151, 897))):
            self.assertTrue(abs(x - a) <= 3 and abs(y - b) <= 3, low)

    def test_the_two_levels_are_told_apart(self):
        self.assertTrue(is_from_afar(_open(_AFAR)))
        self.assertFalse(is_from_afar(_open(_BUTTON)))

    def test_a_number_behind_a_button_is_not_whole(self):
        """Marseille's `2,801` read as `801`, and was opened."""
        self.assertEqual([p.centre for p in read_plates(_open(_BUTTON))
                          if p.verdict == LOW and p.whole], [])


if __name__ == "__main__":
    unittest.main()
