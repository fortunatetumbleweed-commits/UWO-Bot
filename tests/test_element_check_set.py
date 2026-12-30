"""The element check set: the truth file is sound, and the scorer calls a cut-short box what it is."""
from collections import Counter

import pytest

from tools.element_check_set import COLOURS, Found, false_box, score, truth, verdict
from tools.frame_index import held_back

CARD = {"kind": "card", "box": [358, 198, 789, 433], "state": "plain"}
BUTTON = {"kind": "button", "box": [1000, 900, 1200, 960], "name": "OK"}
TAB = {"kind": "tab", "box": [18, 140, 200, 184], "name": "Purchase", "words": True}


def test_the_truth_is_sound():
    rows = truth()
    assert Counter(r["set"] for r in rows) == {"check": 100, "known": 10, "supply": 3}
    assert len({r["frame"] for r in rows}) == len(rows)
    for r in rows:
        assert r["frame"].startswith("data/sessions/")
        for b in r["boxes"]:
            x1, y1, x2, y2 = b["box"]
            assert b["kind"] in COLOURS and 0 <= x1 < x2 <= 2400 and 0 <= y1 < y2 <= 1080, (r["n"], b)


def test_only_the_check_screens_are_held_back():
    for r in truth():
        assert held_back(r["frame"].split("/")[2]) == (r["set"] == "check"), r["n"]


@pytest.mark.parametrize("box, what, px", [
    ((350, 192, 795, 440), "right", 8),                 # OmniParser's usual margin
    ((358, 198, 789, 369), "cut short", 64),            # the Almond card of 2026-09-10
    ((358, 198, 789, 453), "too big", 20),
    ((420, 250, 560, 290), "part only", 0),             # only its name
    ((796, 198, 1227, 433), "missed", 0),               # the next card
    ((350, 192, 1230, 440), "missed", 0),               # two cards in one box
])
def test_what_becomes_of_a_card(box, what, px):
    assert verdict(CARD, [Found(box)])[:2] == (what, px)


def test_a_bare_word_is_found_by_the_lit_bar_behind_it():
    assert verdict(TAB, [Found((0, 113, 546, 220))])[0] == "right"
    assert verdict(TAB, [Found((0, 208, 423, 346))])[0] == "missed"


@pytest.mark.parametrize("box, why", [
    ((358, 350, 789, 390), "inside a card"),            # the Specialties bar
    ((355, 195, 792, 436), None),
    ((1050, 910, 1150, 950), None),                     # the word on the button
    ((900, 850, 1700, 990), "round something real"),     # wider than the button, and centred off it
    ((700, 690, 1550, 950), "on nothing"),              # the shopkeeper's speech
    ((20, 10, 300, 80), None),                          # the title row
    ((1500, 300, 1700, 400), None),                     # on a panel: could be argued
])
def test_which_boxes_are_false(box, why):
    panel = {"kind": "panel", "box": [1450, 250, 1750, 450]}
    assert false_box(Found(box, "button"), [CARD, BUTTON, panel]) == why


def test_what_is_behind_a_dialog_is_not_judged():
    dialog = {"kind": "dialog", "box": [826, 212, 1575, 1000]}
    assert false_box(Found((358, 198, 789, 433), "button"), [dialog, BUTTON]) is None
    assert false_box(Found((900, 300, 1100, 360), "button"), [dialog, BUTTON]) == "on nothing"


def test_the_table_counts_arrows_apart_and_only_buttons_as_false():
    arrow = {"kind": "button", "box": [283, 584, 320, 621], "name": "> Trade Points"}
    row = {"n": 1, "screen": "market Sell", "boxes": [CARD, BUTTON, arrow]}
    found = {1: [Found((1000, 900, 1200, 960), "button", "OK"), Found((358, 350, 789, 390), "button", "Specialties"),
                 Found((700, 700, 900, 800), "text", "hello")]}
    s = score([row], found, ("card", "button", "arrow"), buttons_only=True)
    assert s["verdicts"] == {"card": {"part only": 1}, "button": {"right": 1}, "arrow": {"missed": 1}}
    assert s["false"] == {"inside a card": 1}
