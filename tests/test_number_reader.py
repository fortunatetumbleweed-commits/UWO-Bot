"""The amount on a thumbnail: read whole, or not at all."""
import random
import subprocess
import sys

import numpy as np
import pytest

from tools import train_number_reader as t
from vision import number_reader as nr

AT = (40, 40)                                    # where the picture stands in the made-up frame


def _frame(strip):
    """The strip in its place on a thumbnail, on a cream card."""
    frame = np.full((220, 260, 3), (216, 206, 196), np.uint8)
    x, y = AT[0] + nr._LARGE.last_at[0] - 92, AT[1] + nr._LARGE.last_at[1] - 9
    frame[y:y + 42, x:x + 119] = strip[:42]
    return frame


def _read(strip, dx=0, dy=0):
    return nr.read_number(_frame(strip), (AT[0] + dx, AT[1] + dy))


def _ground(light=70):
    return np.full((*t.STRIP, 3), light, np.uint8)


@pytest.mark.parametrize("text", ["0", "1", "7", "11", "46", "142", "166", "990", "1,111", "1,181", "2,021", "1235"])
@pytest.mark.parametrize("colour", ["white", "green", "red"])
def test_the_number_is_read(text, colour):
    for dim in (1, 0.5):
        assert _read(t.draw(text, _ground(), random.Random(0), colour, dim=dim)).value == int(text.replace(",", ""))


def test_a_bright_stroke_beside_the_number_is_never_a_digit():
    rng = random.Random(4)
    for _ in range(150):
        text = t.an_amount(rng)
        read = _read(t.draw(text, _ground(rng.randint(20, 160)), rng, "white", beside=True))
        assert read.value in (None, int(text.replace(",", "")))


def test_a_narrower_comma_does_not_lose_the_thousand(monkeypatch):
    """The overflow card sets its comma two pixels closer: 3,910 was read as 910, and surely."""
    monkeypatch.setattr(t, "_COMMA", 6.4)
    for text in ("3,910", "1,869", "2,574"):
        assert _read(t.draw(text, _ground(), random.Random(0))).value == int(text.replace(",", ""))


def test_a_box_far_off_gives_nothing_and_not_a_part_of_the_number():
    strip = t.draw("1,234", _ground(), random.Random(0))
    for off in range(-80, 81, 4):
        for at in ((off, 0), (0, off)):
            assert _read(strip, *at).value in ((1234,) if abs(off) <= 8 else (None, 1234))


def test_nothing_is_read_where_nothing_is():
    read = _read(_ground())
    assert read.value is None and read.why


def test_the_box_of_a_tile_is_taken_from_its_right_edge():
    assert nr.picture_of_tile((1700, 263, 1833, 390))[0] == nr.picture_of_tile((1745, 263, 1833, 390))[0]


def test_it_needs_no_torch():
    code = "import sys, vision.number_reader; sys.exit('torch' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


def _card(ground=(240, 238, 236)):
    """A light card on a dark screen with two pictures on it, and a third behind it, dimmed."""
    frame = np.full((600, 900, 3), 30, np.uint8)
    frame[50:450, 100:800] = ground
    for x, y in ((150, 100), (400, 100)):
        frame[y:y + 121, x:x + 121] = 60
        frame[y + 20:y + 60, x + 20:x + 90] = 230                     # a light thing in the picture
    frame[470:596, 100:800] = [v // 2 for v in ground]
    frame[472:593, 200:321] = 20
    return frame


def test_pictures_are_found_on_a_light_card_and_not_behind_it():
    assert nr.thumbnails(_card()) == [(150, 100, 271, 221), (400, 100, 521, 221)]
    assert nr.thumbnails(_card((216, 206, 196)), within=(300, 60, 700, 400)) == [(400, 100, 521, 221)]


def test_the_picture_beside_a_line_is_the_nearest_on_its_left():
    from types import SimpleNamespace as Line
    found = nr.thumbnails(_card())
    assert nr.picture_beside(found, Line(x1=540, y1=140, x2=700, y2=165)) == found[1]
    assert nr.picture_beside(found, Line(x1=540, y1=300, x2=700, y2=330)) is None


def _small(text, beside=False, seed=0):
    """A material's tile on a Trade List: the same number, 0.74 as large, at its own place."""
    from PIL import Image
    strip = t.draw(text, _ground(), random.Random(seed), "white", beside)
    strip = np.asarray(Image.fromarray(strip).resize((88, 33), Image.BICUBIC))
    frame = np.full((200, 200, 3), 230, np.uint8)
    frame[101:131, 44:131] = strip[:30, :87]
    return frame, (40, 40, 131, 131)


@pytest.mark.parametrize("text", ["7", "26", "88", "100", "101", "146", "166", "1,014"])
def test_the_smaller_number_of_a_trade_list_is_read(text):
    assert nr.read_number(*_small(text)).value == int(text.replace(",", ""))


def test_a_stroke_beside_the_smaller_number_is_never_a_digit():
    rng = random.Random(8)
    for seed in range(100):
        text = t.an_amount(rng)
        assert nr.read_number(*_small(text, True, seed)).value in (None, int(text.replace(",", "")))


def test_the_smaller_pictures_are_found_apart_from_the_larger():
    frame = _card()
    frame[300:391, 200:291] = 60
    assert nr.thumbnails(frame, side=91) == [(200, 300, 291, 391)]
    assert len(nr.thumbnails(frame)) == 2


def test_beside_the_old_reader_it_only_writes_to_the_log():
    from loguru import logger
    from vision.number_reader import Reading, compare
    said = []
    sink = logger.add(lambda m: said.append(str(m)), format="{message}")
    try:
        assert compare("t", 277, None, (), lambda f, b: Reading(277)) is None and not said
        compare("t", 211, None, (), lambda f, b: Reading(277))
        assert "today 211, by shape 277" in said[-1]
        compare("t", 5, None, (), lambda f, b: 1 / 0)            # it never stops a run
        assert "not compared" in said[-1]
    finally:
        logger.remove(sink)
