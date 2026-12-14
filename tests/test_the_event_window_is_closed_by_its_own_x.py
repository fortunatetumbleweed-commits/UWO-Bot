"""`Joyful Holidays` stopped the first investment voyage (live 2026-12-12). The daily news in front
of it closed; its own white X, at the end of its tab bar, was never looked for."""
import types
from unittest import mock

from PIL import Image, ImageDraw

from brain import unexpected_dialog as ud


def _el(label, x1, y1, x2, y2):
    return types.SimpleNamespace(label=label, x1=x1, y1=y1, x2=x2, y2=y2)


# As parsed off frame_0026 of that run, the overgrown `Perk` box included.
_TABS = [_el("Season", 603, 26, 917, 113), _el("Perk", 291, 49, 608, 287),
         _el("Event", 1026, 56, 1120, 88), _el("Competition", 1286, 51, 1481, 94)]
_X = _el("icon", 2024, 34, 2089, 111)
_HAMBURGER = _el("icon", 2300, 20, 2365, 75)


def _frame(x=True):
    im = Image.new("RGB", (2400, 1080), (45, 33, 26))
    d = ImageDraw.Draw(im)
    if x:
        d.line((2037, 52, 2075, 90), fill="white", width=5)
        d.line((2075, 52, 2037, 90), fill="white", width=5)
    for y in (27, 46, 65):
        d.rectangle((2307, y, 2360, y + 7), fill="white")
    return im


def test_the_x_on_the_tab_bar_is_found():
    assert ud.find_event_window_close_x(_frame(), _TABS + [_HAMBURGER, _X]) == (2056, 72)


def test_the_hamburger_is_never_taken_for_it():
    assert ud.find_event_window_close_x(_frame(x=False), _TABS + [_HAMBURGER, _X]) is None


def test_no_tab_bar_no_answer():
    assert ud.find_event_window_close_x(_frame(), [_X]) is None


def test_the_news_and_the_window_behind_it_go_in_one_visit():
    taps = []
    window = "perk season event competition attendance time"
    with mock.patch.object(ud, "_ocr_text", side_effect=[window, window, "lopburi"]), \
            mock.patch.object(ud, "find_announcement_close_x", side_effect=[(1810, 219), None]), \
            mock.patch.object(ud, "find_event_window_close_x", return_value=(2056, 72)), \
            mock.patch("time.sleep"):
        r = ud.clear_blockers(_frame(), tap_fn=lambda x, y: taps.append((x, y)),
                              back_fn=lambda: taps.append("back"), capture_fn=_frame)
    assert r["cleared"] and taps == [(1810, 219), (2056, 72)]
