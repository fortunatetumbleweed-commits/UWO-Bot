"""`Sailing Route 4` with 3 stops is not `Sailing Route 3` (live 2026-12-29, Hangzhou).

The close-up of the row came back as "Sailing Route" and, from the orange patch beside it, "3". The
two were joined, the kept route was "not in the route list", and the run stopped."""
from types import SimpleNamespace
from unittest import mock

from PIL import Image, ImageDraw

from vision.region_detectors.route_planner import route_rows_read_closely

ORANGE = (250, 160, 20)


def _frame():
    frame = Image.new("RGB", (2400, 1080), (30, 40, 45))
    ImageDraw.Draw(frame).rectangle((375, 251, 411, 281), fill=ORANGE)       # the count, row two
    return frame


def _row(label, y1):
    return SimpleNamespace(label=label, x1=149, x2=677, y1=y1, y2=y1 + 64, cx=413, cy=y1 + 32)


def _names(reads):
    """The rows' names, when the close-ups of row two give `reads` in turn."""
    left = list(reads)

    def ocr(crop, min_conf=0.3):
        orange = crop.getpixel((244, crop.height // 2)) == ORANGE
        return (left.pop(0) if left else reads[-1]) if orange else []

    rows = [_row("Sailing Route 2", 110), _row("Sailing Route 3", 238 + 64)]
    with mock.patch("actions.sail_actions._ocr_frame", side_effect=ocr):
        return [name for name, _ in route_rows_read_closely(_frame(), rows)]


COUNT = ("3", 1.0, 244, 28)


def test_a_dropped_number_is_read_again():
    names = _names([[("Sailing Route", 0.9, 109, 29), COUNT],
                    [("Sailing Route 4", 0.9, 120, 31), COUNT]])
    assert "Sailing Route 4" in names
    assert names.count("Sailing Route 3") == 1


def test_a_number_never_read_is_not_made_up_from_the_count():
    names = _names([[("Sailing Route", 0.9, 109, 29), COUNT]])
    assert names.count("Sailing Route 3") == 1
