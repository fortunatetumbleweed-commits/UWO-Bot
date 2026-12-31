"""The days left at sea and the ☰ menu's water and food: read whole, or not at all."""
import subprocess
import sys

import numpy as np
import pytest

from vision import line_number_reader as lr

with np.load(lr._SHAPES_FILE) as _kept:
    SHAPES = dict(_kept)


def _put(ink, shape, x, y):
    part = ink[y:y + shape.shape[0], x:x + shape.shape[1]]
    np.maximum(part, shape, out=part)


def _number(ink, text, last, foot):
    """`text` with its last digit's middle at `last`; where its first digit's middle is."""
    x = last
    for i, c in enumerate(reversed(text)):
        if c == ",":
            _put(ink, SHAPES["c44"], round(x + 15.5 / 2 - 3.75) - 9, foot - 22)
            x -= lr._COMMA
            continue
        _put(ink, SHAPES[f"c{ord(c)}"], round(x) - 9, foot - 22)
        first, x = x, x - 15.5
    return first


def _coloured(ink, ground, colour):
    return (np.array(ground) + ink[..., None] * (np.array(colour) - np.array(ground))).astype(np.uint8)


def _at_sea(days, colour=(245, 245, 245), ground=(20, 70, 110), ship=True):
    ink = np.zeros((300, 700), np.float32)
    first = _number(ink, days, 194, 213)
    _put(ink, SHAPES["days"], 210, 191)
    frame = _coloured(ink, ground, colour)
    if ship:
        x = round(first - lr._SHIP_AT)
        frame[187:220, x:x + 35] = (SHAPES["ship"] * 255)[..., None]
    return frame


LINE = (150, 178, 466, 229)


@pytest.mark.parametrize("days", ["0", "2", "5", "9", "11", "12", "14", "41", "47", "104"])
def test_the_days_are_read(days):
    assert lr.read_days(_at_sea(days), LINE).value == int(days)


def test_the_last_days_are_in_orange_and_in_red():
    assert lr.read_days(_at_sea("5", (235, 130, 25), (0, 80, 90)), LINE).value == 5
    assert lr.read_days(_at_sea("2", (235, 40, 40), (70, 40, 60)), LINE).value == 2


def test_the_ship_is_not_a_digit_and_without_it_there_is_no_answer():
    """12 days were read as 412: the 4 was the ship."""
    assert lr.read_days(_at_sea("12"), LINE).value == 12
    assert lr.read_days(_at_sea("12", ship=False), LINE).value is None


def test_one_box_does_for_the_whole_voyage():
    for days in ("9", "10", "38"):
        assert lr.read_days(_at_sea(days), (120, 175, 500, 235)).value == int(days)


def _menu(text, ground=(35, 35, 40)):
    ink = np.zeros((650, 900), np.float32)
    _number(ink, text, 766, 530)
    return _coloured(ink, ground, (245, 245, 245))


@pytest.mark.parametrize("text", ["0", "7", "84", "344", "370", "377", "1,255"])
@pytest.mark.parametrize("label", [(516, 504, 588, 536), (468, 490, 787, 544)])
def test_food_is_read_from_the_word_or_from_its_whole_cell(text, label):
    """344 and 370 were read as 0: the box held the word alone."""
    assert lr.read_supply(_menu(text), label).value == int(text.replace(",", ""))


def test_a_box_out_of_place_never_gives_a_part_of_the_number():
    for text in ("377", "1,255"):
        for off in range(-150, 151, 5):
            got = lr.read_supply(_menu(text), (468 + off, 490, 787 + off, 544)).value
            assert got in (None, int(text.replace(",", "")))


def test_nothing_is_read_where_nothing_is():
    empty = np.full((650, 900, 3), 40, np.uint8)
    assert lr.read_days(empty, LINE).value is None
    assert lr.read_supply(empty, (516, 504, 588, 536)).value is None


def test_it_needs_no_torch():
    code = "import sys, vision.line_number_reader; sys.exit('torch' in sys.modules or 'cv2' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


def test_at_sea_this_reader_decides_and_the_text_reader_only_where_it_is_unsure():
    """Live 2026-12-30 the text reader said 43 with 3 days left, and nothing at all for the orange line."""
    from types import SimpleNamespace
    from unittest import mock

    from PIL import Image

    from actions import sail_actions

    def days(frame, text):
        big = np.zeros((1080, 2400, 3), np.uint8)
        big[:300, :700] = frame
        said = [SimpleNamespace(label=text, element_type="text", x1=0, y1=0, x2=0, y2=0)] if text else []
        with mock.patch.object(sail_actions, "_ocr_frame", return_value=[]):
            return sail_actions.read_sea_hud(Image.fromarray(big), elements=said)["supply_days"]

    orange = _at_sea("3", (235, 130, 25), (0, 80, 90))
    assert days(orange, "43 Days of Sailing Left") == 3
    assert days(orange, "") == 3
    assert days(np.zeros((300, 700, 3), np.uint8), "12 Days of Sailing Left") == 12
