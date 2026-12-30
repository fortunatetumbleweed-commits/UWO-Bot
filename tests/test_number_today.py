"""Judging the bot's own readers: what part of a printed value each one gives back, and the summary."""
from tools.number_today import NO_READER, judge, report, wanted


def _row(value, kind="stock"):
    return {"n": 1, "value": value, "kind": kind, "colour": "white"}


def test_the_part_of_the_value_the_reader_gives_back():
    assert wanted(_row("20(-3)/20", "supply count")) == "3"
    assert wanted(_row("14/20", "supply count")) == "0"
    assert wanted(_row("4,952(+52)/4,952", "used/capacity")) == "4,952/4,952"
    assert wanted(_row("4,625/4,924(94%)", "used/capacity")) == "4,625/4,924"
    assert wanted(_row("781(+181)", "trade quantity")) == "781"
    assert wanted(_row("1,375")) == "1,375"


def test_a_number_nobody_reads_is_not_a_mistake():
    assert judge(_row("12", "days left"), NO_READER) == NO_READER
    assert judge(_row("12", "days left"), "") == "missing"
    assert judge(_row("146"), "46") == "lost first digit"


def test_the_summary_counts_by_reader_and_lists_only_what_went_wrong():
    rows = [{**_row(v), "n": n, "read": r, "reader": "here", "verdict": judge(_row(v), r)}
            for n, (v, r) in enumerate([("146", "146"), ("146", "46"), ("9", ""), ("7", NO_READER)])]
    text = report(rows)
    assert "right   1  nothing   1  wrong   1  no reader   1  here" in text
    assert len(text.splitlines()) == 3 and "read '46': lost first digit" in text
