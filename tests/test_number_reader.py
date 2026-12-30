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
    x, y = AT[0] + nr._LAST_AT[0] - 92, AT[1] + nr._LAST_AT[1] - 9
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
