"""The village panel's scrollbar is found whichever way round the phone is.

Live 2026-12-13 the phone lay in the other landscape, everything was drawn 118px further right,
and the bar was looked for at fixed x. The trade list was read in full and then scrolled until
the run gave up, because the list could never be seen to end.
"""
import numpy as np
import pytest
from PIL import Image

from vision.list_position import bar_position, content_shift, panel_right_edge, scrollbar_thumb

VIEWPORT = (367, 982)


def _panel(edge: int, thumb=(801, 970), rows_from: int = 400) -> Image.Image:
    """Village Info as it is drawn: beige panel, white cards, a thin white bar at the right."""
    a = np.zeros((1080, 2400, 3), dtype=np.uint8)
    a[118:1035, edge - 557:edge + 1] = (216, 206, 196)
    for k, y in enumerate(range(rows_from, 960, 107)):
        a[y:y + 100, edge - 550:edge - 30] = 250 - 8 * k
    a[thumb[0]:thumb[1] + 1, edge - 16:edge - 9] = 252
    return Image.fromarray(a)


@pytest.mark.parametrize("edge", [2238, 2356])
def test_the_panel_and_its_bar_are_found(edge):
    frame = _panel(edge)
    assert panel_right_edge(frame) == edge
    assert scrollbar_thumb(frame, VIEWPORT) == (801, 970)
    assert bar_position(scrollbar_thumb(frame, VIEWPORT), VIEWPORT)[1]


@pytest.mark.parametrize("edge", [2238, 2356])
def test_movement_is_measured_inside_the_panel(edge):
    still = content_shift(_panel(edge), _panel(edge))
    assert still[0] == 0
    moved = content_shift(_panel(edge, rows_from=440), _panel(edge, rows_from=400))
    assert moved[0] == 40


def test_no_panel_is_no_bar():
    blank = Image.new("RGB", (2400, 1080), "black")
    assert panel_right_edge(blank) is None
    assert scrollbar_thumb(blank, VIEWPORT) is None
