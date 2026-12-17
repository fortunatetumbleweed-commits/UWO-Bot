"""Lübeck's own City Info, whose name the text reader gives as `Libeck` (live 2026-12-17)."""
import unittest
from pathlib import Path

_FRAME = Path(__file__).resolve().parents[1] / "stage_suite" / "frames" / "city_info_lubeck.png"


@unittest.skipUnless(_FRAME.exists(), "captured frame not present")
class ThePanelOfAPortWithAnAccent(unittest.TestCase):
    def test_it_is_luebecks_and_nobody_elses(self):
        from PIL import Image
        from actions.sail_actions import location_panel_is_for
        frame = Image.open(_FRAME).convert("RGB")
        self.assertTrue(location_panel_is_for(frame, "Lübeck"))
        for other in ("Hamburg", "Copenhagen", "Faro"):
            self.assertFalse(location_panel_is_for(frame, other), other)


if __name__ == "__main__":
    unittest.main()
