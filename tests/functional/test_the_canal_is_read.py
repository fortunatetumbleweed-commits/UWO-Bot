"""The Immigration Office at both ends of Suez, from the first crossing by hand (2026-12-26)."""
import unittest
from pathlib import Path

from vision.region_detectors import canal_office as co

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"
_PATHS = {n: _FRAMES / f"canal_{n}.png" for n in
          ("suez_free", "question_free", "port_said_tickets", "unticked", "question_tickets", "no_cargo",
           "port_said_buildings")}


def _open(name):
    from PIL import Image
    return Image.open(_PATHS[name]).convert("RGB")


def _parse(frame):
    from vision.omniparser import parse_fast_cached
    return list(parse_fast_cached(frame))


@unittest.skipUnless(all(p.exists() for p in _PATHS.values()), "captured frames not present")
class TheCanalIsRead(unittest.TestCase):
    def test_the_card_says_from_where_to_where_and_whether_the_cargo_goes(self):
        for name, here, there, ticked in (("suez_free", "Suez", "Port Said", True),
                                          ("port_said_tickets", "Port Said", "Suez", True),
                                          ("unticked", "Port Said", "Suez", False)):
            with self.subTest(name):
                f = _open(name)
                card = co.read_canal_card(f, _parse(f))
                self.assertEqual((card.here, card.there, card.ticked), (here, there, ticked))
                self.assertLess(abs(card.tick_at[0] - 1950), 15)
                self.assertLess(abs(card.tick_at[1] - 777), 15)
                self.assertIsNone(co.read_canal_question(f, _parse(f)))

    def test_no_goods_aboard_is_told_from_an_unticked_box(self):
        for name, cargo in (("no_cargo", 0), ("unticked", 1810), ("port_said_tickets", 1810)):
            f = _open(name)
            self.assertEqual(co.read_canal_card(f, _parse(f)).cargo, cargo, name)

    def test_every_fee_on_the_question_is_read(self):
        for name, fees in (("question_free", (co.FREE,)), ("question_tickets", (co.GOLD, co.GOLD))):
            with self.subTest(name):
                f = _open(name)
                q = co.read_canal_question(f, _parse(f))
                self.assertEqual(q.fees, fees)
                self.assertLess(q.cancel.cx, q.ok.cx)

    def test_the_office_is_known_with_its_dialog_up_and_without(self):
        from vision.screen_classifier import classify_screen
        for name, state in (("port_said_tickets", "building"), ("question_free", "building:office"),
                            ("question_tickets", "building:office")):
            f = _open(name)
            self.assertEqual(classify_screen(f, elements=_parse(f)).state, state, name)

    def _with_the_icon(self, box):
        """The tickets' question with the second fee's picture replaced by one from the top bar."""
        f = _open("question_tickets")
        els = _parse(f)
        f.paste((152, 125, 86), (1170, 588, 1206, 620))
        f.paste(f.crop(box).resize((30, 30)), (1172, 589))
        return co.read_canal_question(f, els).fees

    def test_a_red_gem_is_told_from_a_blue_one(self):
        self.assertEqual(self._with_the_icon((2088, 28, 2132, 72)), (co.GOLD, co.RED_GEM))
        self.assertEqual(self._with_the_icon((1915, 28, 1958, 72)), (co.GOLD, co.BLUE_GEM))

    def test_a_fee_with_no_known_picture_is_unread(self):
        f = _open("question_tickets")
        els = _parse(f)
        f.paste((152, 125, 86), (1160, 588, 1206, 620))
        self.assertEqual(co.read_canal_question(f, els).fees, (co.GOLD, co.UNKNOWN))

    def test_the_office_is_seen_on_the_last_row_at_port_said(self):
        from actions.port_panel import _building_row
        from vision.ocr import read_building_menu
        at = _building_row(read_building_menu(_open("port_said_buildings")), "immigration office")
        self.assertIsNotNone(at)
        self.assertGreater(at[1], 990)


if __name__ == "__main__":
    unittest.main()
