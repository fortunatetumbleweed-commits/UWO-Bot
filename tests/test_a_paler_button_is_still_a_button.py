"""A button that was pressed and did not answer is drawn paler. It is still read, and pressed again."""
import unittest

from vision.omniparser import DetectedElement, _put_together

_DIMS = (2400, 1080)


def _icon(x1=1092, y1=828, x2=1308, y2=903):
    return DetectedElement("icon", "icon", x1, y1, x2, y2, 0.6)


def _text(label, conf, x1=1178, y1=852, x2=1224, y2=882):
    return DetectedElement(label, "text", x1, y1, x2, y2, conf)


class TestFaintText(unittest.TestCase):

    def _read(self, icons, texts):
        return [(e.label, e.element_type) for e in _put_together(icons, texts, _DIMS)]

    def test_a_faint_word_names_the_button_it_is_in(self):
        self.assertEqual(self._read([_icon()], [_text("OK", 0.385)]), [("OK", "button")])

    def test_a_faint_number_or_mark_names_nothing(self):
        for said in ("1039", "100%/", '@"|'):
            self.assertEqual(self._read([_icon()], [_text(said, 0.39)]), [("icon", "icon")])

    def test_faint_text_is_never_text_by_itself(self):
        self.assertEqual(self._read([], [_text("OK", 0.385)]), [])

    def test_two_texts_inside_name_nothing(self):
        two = [_text("OK", 0.385), _text("No", 0.3, 1100, 852, 1140, 882)]
        self.assertEqual(self._read([_icon()], two), [("icon", "icon")])

    def test_a_panel_is_not_a_button(self):
        self.assertEqual(self._read([_icon(0, 0, 2000, 1000)], [_text("OK", 0.385)]),
                         [("icon", "icon")])

    def test_sure_text_comes_first(self):
        self.assertEqual(self._read([_icon()], [_text("OK", 0.47)]), [("OK", "button")])


if __name__ == "__main__":
    unittest.main()
