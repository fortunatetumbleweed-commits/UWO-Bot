"""Two things the Bureau activity must never get wrong: which `Invest` is the menu's, and who
may press the one that pays. The goal itself is in `tests/test_investing_is_a_goal.py`.
"""
from __future__ import annotations

import types
import unittest
from pathlib import Path
from unittest.mock import patch

from brain.activities import bureau

_FRAMES = Path(__file__).resolve().parents[1] / "data/learn/investment/sessions/invest"
_MAKASSAR = (Path(__file__).resolve().parents[1]
             / "data/sessions/trace_investment_2026-12-26T11-33-09")


def _el(label, x1, y1, x2, y2):
    return types.SimpleNamespace(label=label, x1=x1, y1=y1, x2=x2, y2=y2)


class OnlyTheLegPressesInvest(unittest.TestCase):
    """Live 2026-12-12: a dry run left 50 bronze staged; the next run's Bureau entry went
    through the dispatcher, which pressed the dialog's gold button — read as "Ok" — at
    (1200,963). That is `Invest`. A swallowed tap is all that kept it from spending."""

    def test_the_rules_will_not_answer_the_invest_dialog(self):
        from brain.game_rules import answer_dialog
        for line in ("Total Investment", "Regular Investment",
                     "Bronze Exploration Sponsorship Letter", "Silver Share Certificate"):
            self.assertIsNone(answer_dialog(["Ok"], ["Industry", line, "Min", "Max"]), line)
        self.assertEqual(answer_dialog(["Ok"], ["Rank Up"]), "Ok")


class TheLandingPageIsOneMenuTapAway(unittest.TestCase):
    def _menu(self, items):
        return types.SimpleNamespace(items=items)

    def _item(self, label, selected=False):
        return {"label": label, "bbox": (150, 130, 250, 190), "cx": 200, "cy": 160,
                "is_locked": False, "is_selected": selected}

    def test_the_menus_invest_is_found(self):
        frame = types.SimpleNamespace(width=2400, height=1080)
        with patch("vision.region_detectors.left_menu.detect_left_menu",
                   return_value=self._menu([self._item("Invest"), self._item("Tax")])):
            el = bureau._invest_menu_item(frame, [])
        self.assertEqual((el.x1, el.y1, el.x2, el.y2), (150, 130, 250, 190))

    def test_a_lit_invest_is_already_open(self):
        frame = types.SimpleNamespace(width=2400, height=1080)
        with patch("vision.region_detectors.left_menu.detect_left_menu",
                   return_value=self._menu([self._item("Invest", selected=True)])):
            self.assertIsNone(bureau._invest_menu_item(frame, []))

    def test_a_category_rows_invest_is_not_the_menu(self):
        # The Invest page's gold category buttons say `Invest` too; they are not in the
        # left column, so the detector does not return them.
        frame = types.SimpleNamespace(width=2400, height=1080)
        with patch("vision.region_detectors.left_menu.detect_left_menu",
                   return_value=self._menu([self._item("Tax")])), \
                patch("vision.region_detectors.left_menu.text_after_the_star",
                      return_value="Tax"):
            self.assertIsNone(bureau._invest_menu_item(frame, [_el("Invest", 1900, 400,
                                                                       2100, 460)]))


class TheStarIsNotALetter(unittest.TestCase):
    """Live at Makassar 2026-12-26: `✦Invest` came back as `AInvest`, the row was not found
    again, and the port was passed over for the rest of the run."""

    def _row(self, first_mark_height):
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (2400, 1080), (40, 30, 25))
        d = ImageDraw.Draw(im)
        mid = 161
        d.rectangle((134, mid - first_mark_height // 2, 143, mid + first_mark_height // 2),
                    fill=(180, 180, 180))
        for x in (151, 165, 185, 205):                       # letters, 24px tall
            d.rectangle((x, 149, x + 8, 172), fill=(180, 180, 180))
        return im

    def _read(self, im):
        from vision.region_detectors.left_menu import text_after_the_star
        with patch("vision.ocr.read_text", side_effect=lambda c: f"{c.width}px") as read:
            return text_after_the_star(im, (129, 143, 257, 181)), read

    def test_the_star_is_cut_off(self):
        text, read = self._read(self._row(first_mark_height=12))
        self.assertEqual(text, f"{257 + 5 - 145}px")          # from just past the star
        read.assert_called_once()

    def test_a_first_letter_is_never_cut_off(self):
        text, read = self._read(self._row(first_mark_height=24))
        self.assertEqual(text, "")
        read.assert_not_called()

    def _find(self, items, words):
        frame = types.SimpleNamespace(width=2400, height=1080)
        with patch("vision.region_detectors.left_menu.detect_left_menu",
                   return_value=types.SimpleNamespace(items=items)), \
                patch("vision.region_detectors.left_menu.text_after_the_star",
                      side_effect=lambda f, b: words[b]) as again:
            return bureau._invest_menu_item(frame, []), again

    def test_only_a_menu_without_an_invest_is_read_again(self):
        a, b = (129, 143, 257, 181), (149, 257, 215, 293)
        el, _ = self._find([{"label": "AInvest", "bbox": a}, {"label": "Tax", "bbox": b}],
                           {a: "Invest", b: "Tax"})
        self.assertEqual((el.x1, el.y1), (129, 143))
        el, again = self._find([{"label": "Invest", "bbox": a}, {"label": "Tax", "bbox": b}], {})
        self.assertEqual((el.x1, el.y1), (129, 143))
        again.assert_not_called()

    def test_a_lit_row_is_not_read_again(self):
        el, again = self._find([{"label": "AInvest", "bbox": (1, 2, 3, 4), "is_selected": True}], {})
        self.assertIsNone(el)
        again.assert_not_called()

    @unittest.skipUnless((_MAKASSAR / "frame_0316.png").exists(), "recording not on disk")
    def test_on_the_makassar_frame(self):
        import json
        from PIL import Image
        from vision.omniparser import DetectedElement
        read = json.loads((_MAKASSAR / "frame_0316.json").read_text())["omni"]
        el = bureau._invest_menu_item(Image.open(_MAKASSAR / "frame_0316.png").convert("RGB"),
                                      [DetectedElement(**e) for e in read])
        self.assertEqual((el.x1, el.y1, el.x2, el.y2), (129, 143, 257, 181))


@unittest.skipUnless((_FRAMES / "frame_0002.png").exists(), "recording not on disk")
class OnTheRecordedFrames(unittest.TestCase):
    """2026-12-08 Manila: frame 2 is the Bureau's landing page, frame 3 its Invest page."""

    def _menu_item(self, name):
        from PIL import Image
        from vision.omniparser import parse_fast_cached
        im = Image.open(_FRAMES / name).convert("RGB")
        return bureau._invest_menu_item(im, list(parse_fast_cached(im)))

    def test_the_landing_page_offers_it(self):
        el = self._menu_item("frame_0002.png")
        self.assertIsNotNone(el)
        self.assertLess(el.x2, 600)                      # the left column

    def test_the_invest_page_does_not(self):
        self.assertIsNone(self._menu_item("frame_0003.png"))


if __name__ == "__main__":
    unittest.main()
