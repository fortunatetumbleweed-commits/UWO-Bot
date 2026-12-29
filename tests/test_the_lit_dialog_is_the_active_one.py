"""The lit dialog is the active one, and what is darkened is the page behind it (user, 2026-12-28).

Portobelo: the haggling card stood in the middle of the Sell page. Its title covers half of its narrow
bar, so the bar was missed, and the darkened Sell panel was taken for the dialog instead.
"""

from __future__ import annotations

from types import SimpleNamespace as NS

from PIL import Image, ImageDraw

from vision.region_detectors import dialog as D

LIT_BAR, DIM_BAR = (72, 47, 36), (35, 23, 17)


def _screen(*, card=True, title=True):
    img = Image.new("RGB", (2400, 1080), (20, 20, 24))
    d = ImageDraw.Draw(img)
    d.rectangle([1802, 121, 2353, 170], fill=DIM_BAR)              # the Sell panel, darkened
    d.rectangle([1802, 171, 2353, 1040], fill=(110, 110, 110))
    if card:
        d.rectangle([886, 196, 1514, 245], fill=LIT_BAR)
        d.rectangle([886, 246, 1514, 660], fill=(240, 238, 234))
        if title:                                                  # the letters, over half the bar
            d.rectangle([1010, 212, 1390, 229], fill=(235, 235, 235))
    return img


def test_a_bar_half_covered_by_its_title_is_found_first():
    assert D.find_title_bars(_screen())[0].bbox == (886, 196, 1514, 246)


def test_the_card_is_the_lit_one():
    els = [NS(cx=1200, cy=y) for y in (300, 400, 500)]
    assert D._card_cluster(_screen(), els)[0] == (886, 196, 1515, 661)


def test_a_darkened_bar_alone_is_no_dialog():
    els = [NS(cx=2000, cy=y) for y in (300, 400, 500)]
    assert D._card_cluster(_screen(card=False), els) == (None, els)


def test_strips_of_two_cards_are_not_joined():
    """A card over a wider, darkened one: two bars, seven rows apart."""
    img = Image.new("RGB", (2400, 1080), (20, 20, 24))
    d = ImageDraw.Draw(img)
    d.rectangle([321, 110, 1700, 159], fill=DIM_BAR)
    d.rectangle([420, 167, 1600, 216], fill=LIT_BAR)
    assert D.find_title_bars(img)[0].bbox == (420, 167, 1600, 217)


def test_a_lit_button_beside_the_card_is_its_button_and_a_darkened_one_is_not():
    img = _screen()
    d = ImageDraw.Draw(img)
    d.rectangle([1567, 580, 1880, 680], fill=(170, 200, 215))
    d.rectangle([984, 911, 1199, 979], fill=(91, 91, 91))

    def el(label, x1, y1, x2, y2):
        return NS(label=label, element_type="button", x1=x1, y1=y1, x2=x2, y2=y2,
                  cx=(x1 + x2) / 2, cy=(y1 + y2) / 2, width=x2 - x1, height=y2 - y1)
    els = [el("No", 1567, 580, 1880, 680), el("Cancel", 984, 911, 1199, 979)]
    assert [b.label for b in D._lit_buttons(els, 2400, 1080, img)] == ["No"]


def test_a_lit_card_on_a_darkened_screen_is_a_dialog_with_no_button_read():
    """The number keypad: its X is sometimes missed and its keys are pictures."""
    from unittest import mock
    els = [NS(label="icon", element_type="icon", x1=1000, y1=y, x2=1120, y2=y + 110, cx=1060, cy=y + 55,
              width=120, height=110) for y in (270, 385, 500)]
    els.append(NS(label="Enter Number", element_type="text", x1=1093, y1=205, x2=1311, y2=240, cx=1202,
                  cy=222, width=218, height=35))
    with mock.patch("actions.ui.chrome_is_dimmed", return_value=True):
        d = D.detect_dialog(els, 2400, 1080, frame=_screen())
    assert d is not None and d.bbox == (886, 196, 1515, 661)
    with mock.patch("actions.ui.chrome_is_dimmed", return_value=None):
        assert D.detect_dialog(els, 2400, 1080, frame=_screen()) is None
