"""The check set for numbers: the truth file is sound, and a reading is judged by the mistake it makes."""
import pytest

from tools import number_check_set as ncs
from tools.frame_index import held_back


def test_the_truth_file_is_sound():
    rows = ncs.truth()
    assert [r["n"] for r in rows] == list(range(1, len(rows) + 1))
    for r in rows:
        assert r["frame"].startswith("data/sessions/") and held_back(r["frame"].split("/")[2])
        x1, y1, x2, y2 = r["box"]
        assert 0 <= x1 < x2 <= 2400 and 0 <= y1 < y2 <= 1080
        assert ncs.numbers(r["value"])


def test_the_spoon_set_is_for_testing_only_and_has_both_failures():
    rows = ncs.truth(ncs.SPOON)
    assert [r["n"] for r in rows] == list(range(1, len(rows) + 1))
    assert all(r["use"] == "testing only" and not r["frame"].startswith("/") for r in rows)
    assert {"146", "166"} <= {r["value"] for r in rows if r["good"] == "Silverware"}
    assert any(r["value"][0] != "1" for r in rows if r["good"] == "Silverware")


@pytest.mark.parametrize("value, read, what", [
    ("146", "46", "lost first digit"), ("166", "1166", "added first digit"),
    ("3,129", "3.129", "right"), ("99%", "990", "added digit"), ("75", "78", "wrong digit"),
    ("202", "2021", "added digit"), ("9", "Agd", "missing"), ("0/2", "/2", "part missing"),
    ("4,625/4,924(94%)", "4,625/4,924 (94%)", "right"), ("14", "14 Days of Sailing Left", "right"),
    ("781(+181)", "Trade Quantity 781(+181)", "right")])
def test_the_kind_of_mistake(value, read, what):
    assert ncs.verdict(value, read) == what


def _el(label, *box):
    return dict(zip(("x1", "y1", "x2", "y2"), box), label=label)


GOOD = {"kind": "good", "box": [1704, 215, 1823, 259]}


def test_a_thumbnail_number_joined_to_the_line_beside_it():
    assert ncs.saved_reading(GOOD, [_el("Trade Quantity 604(+254)", 1827, 181, 2167, 219),
                                    _el("604] Total Amity Change+4,304", 1767, 219, 2177, 263)]) == "604"


def test_the_whole_tile_may_carry_the_number_and_a_neighbour_may_not():
    assert ncs.saved_reading(GOOD, [_el("988", 1700, 130, 1825, 262)]) == "988"
    assert ncs.saved_reading(GOOD, [_el("797", 1826, 215, 1958, 259)]) == ""


def test_the_page_shows_the_value_and_not_what_was_read():
    row = {"n": 1, "kind": "stock", "value": "356", "box": [0, 0, 9, 9], "frame": "f", "colour": "green"}
    page = ncs.page([row], {1: b"png"})
    assert "<b>356</b>" in page and "no. 1" in page and "http" not in page
