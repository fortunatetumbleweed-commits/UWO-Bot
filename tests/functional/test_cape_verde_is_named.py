"""Cape Verde at 668, two days from Arguin, was skipped: its flag read as an `I` and the box of an
icon as a word, so the header named no port (live 2026-12-13)."""
import unittest
from pathlib import Path

_FRAME = Path(__file__).resolve().parents[1] / "stage_suite" / "frames" / "city_info_cape_verde.png"


@unittest.skipUnless(_FRAME.exists(), "captured frame not present")
class TheHeaderIsRead(unittest.TestCase):
    def test_cape_verde(self):
        from PIL import Image
        from vision.region_detectors.city_info import read_city_info
        self.assertEqual(read_city_info(Image.open(_FRAME).convert("RGB")).port, "Cape Verde")


if __name__ == "__main__":
    unittest.main()
