"""The drawn numbers: which frames may be used, and that they are set as the game sets them."""
import random

import numpy as np

from tools import train_number_reader as t


def _starts(text):
    """Where each piece of ink begins, left to right."""
    used = t.number_ink(text).max(axis=0) > 0.5
    return [i for i in range(1, len(used)) if used[i] and not used[i - 1]]


def _row(run, held_back=False):
    return {"run": run, "held_back": held_back}


def test_nothing_from_a_test_set_or_a_silverware_day_is_trained_on():
    tested = next(iter(t._tested_runs()))
    assert t.may_train_on(_row("trace_barter_cmd_2026-11-20T10-00-00"))
    assert not t.may_train_on(_row("trace_barter_cmd_2026-11-20T10-00-00", held_back=True))
    assert not t.may_train_on(_row(tested))
    assert not t.may_train_on(_row("trace_barter_cmd_2026-12-30T11-00-00"))


def test_digits_stand_as_far_apart_as_in_the_game():
    a, b, c = _starts("888")
    assert 28 <= c - a <= 30 and 14 <= b - a <= 15
    assert len(_starts("8,888")) == 5
    assert _starts("8,888")[-1] == _starts("8")[-1]             # the last digit never moves


def test_a_number_has_a_black_outline_and_a_stroke_has_none():
    ground = np.full((*t.STRIP, 3), 180, np.uint8)
    plain = t.draw("8", ground, random.Random(0))
    assert t.is_outlined(plain)
    line = t.stroke(t.STRIP, 100, random.Random(0))[..., None]
    assert not t.is_outlined((ground * (1 - line) + 255 * line).astype(np.uint8))


def test_strokes_change_only_the_picture_and_not_the_digits():
    ground = np.full((*t.STRIP, 3), 60, np.uint8)
    plain, beside = (t.draw("146", ground, random.Random(3), beside=b) for b in (False, True))
    digits = t.number_ink("146") > 0.95
    assert (plain[digits] == beside[digits]).all() and (plain != beside).any()


def test_amounts_begin_with_a_1_about_four_times_in_ten():
    rng = random.Random(0)
    some = [t.an_amount(rng) for _ in range(3000)]
    assert 0.36 < sum(a[0] == "1" for a in some) / len(some) < 0.45
    assert all(sum(len(a.replace(",", "")) == n for a in some) > 600 for n in (1, 2, 3, 4))
