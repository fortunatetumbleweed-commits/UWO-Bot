"""The screens of one Trade List are read several times over, and no two readings need agree.

The rows are Dene's and Bororó's as the parser gave them on 2026-12-31: Pipe's amount cut off by the edge
of the panel, its materials under two spellings, and its own name read as "Tipc" three times of six.
"""
from __future__ import annotations

from unittest import mock

import pytest

from actions import village_check
from actions.village_check import VillageTrade as T, merge_trade_screens

RIGHT = {"Ebony": 52, "Reeves's muntjac": 42, "Guinea Pig": 42}
MISREAD = {"Ebony": 52, "Reeves'$ muntjac": 42, "Guinea Pig": 42}
DENE = [
    [T("Moose", 616, {"Joseon Bow": 83, "Grapefruit": 166, "Feather": 186}), T("Pipe", 8, {}, True)],
    [T("", 0, {"Grapefruit": 166, "Feather": 186}), T("Pipe", 339, {"Ebony": 52}, True)],
    [T("Pipe", 339, dict(RIGHT), True)],
    [T("", 0, {"Epony": 52, "Reeves'$ muntjac": 42, "Guinea Pig": 42}), T("Qulliq", 492, {"Coal": 83}, True)],
    *[[T("Tipc", 339, dict(MISREAD), True), T("Qulliq", 492, {}, True)] for _ in range(3)],
    [T("", 0, {"Reeves'$ muntjac": 42, "Guinea Pig": 42}), T("Qulliq", 492, {"Coal": 83, "Saltpeter": 7}, True)],
    [T("Qulliq", 492, {"Coal": 83, "Saltpeter": 83, "Cinnabar": 83, "Gold Dust": 83}, True)],
]


def merged(screens, known=("Pipe", "Ebony", "Guinea Pig", "Reeves's muntjac")):
    with mock.patch.object(village_check, "_known_names", return_value=set(known)):
        return {t.good: t for t in merge_trade_screens(screens)}


def test_dene():
    got = merged(DENE)
    assert list(got) == ["Moose", "Pipe", "Qulliq"]
    assert (got["Pipe"].obtain, got["Pipe"].locked, got["Pipe"].materials) == (339, True, RIGHT)
    assert got["Moose"].materials == {"Joseon Bow": 83, "Grapefruit": 166, "Feather": 186}
    assert got["Qulliq"].materials == {"Coal": 83, "Saltpeter": 83, "Cinnabar": 83, "Gold Dust": 83}


def test_the_first_reading_of_a_quantity_does_not_outlive_the_others():
    """Nor the last one, which is what used to win."""
    rows = [T("Pipe", 339, {"Ebony": q}) for q in (52, 52, 5)]
    assert merged([[r] for r in rows])["Pipe"].materials == {"Ebony": 52}


def test_with_nothing_known_the_spelling_read_most_often_is_kept():
    got = merged(DENE, known=())
    assert set(got) in ({"Moose", "Pipe", "Qulliq"}, {"Moose", "Tipc", "Qulliq"})
    pipe = got.get("Pipe") or got["Tipc"]
    assert pipe.obtain == 339 and pipe.materials == MISREAD


def test_a_known_name_never_read_right_is_still_found():
    assert set(merged([[T("Pipe", 339, dict(MISREAD))]])["Pipe"].materials) == set(RIGHT)


@pytest.mark.parametrize("screens", [
    # Alike, and on one screen: two materials of one recipe, two goods of one village.
    [[T("Silverware", 700, {"Corn": 90, "Acorn": 90}), T("Silverwear", 700, {"Topaz": 90, "Opal": 90})]],
    # The same materials, but another amount or other quantities.
    [[T("Moose", 616, {"Topaz": 90, "Opal": 90})], [T("Bison", 859, {"Topaz": 90, "Opal": 90})]],
    [[T("Moose", 616, {"Topaz": 90, "Opal": 90})], [T("Bison", 616, {"Topaz": 90, "Opal": 80})]],
    # One material in common is no evidence.
    [[T("Moose", 616, {"Topaz": 90})], [T("Bison", 616, {"Topaz": 90})]]])
def test_two_goods_stay_two(screens):
    got = merged(screens)
    want = {t.good: t.materials for s in screens for t in s}
    assert {g: t.materials for g, t in got.items()} == want


def test_the_chain_reads_what_it_looks_up():
    """From the screens, the way the world map merges them, to the offer the plan is made of."""
    from types import SimpleNamespace as NS

    from brain import barter_chain_command as cc
    from brain.activities.world_map import WorldMapActivity
    act = WorldMapActivity.__new__(WorldMapActivity)
    act._merge_fn, act._screens = None, DENE
    trades = act._merge_screens()
    check = NS(status="done", reason="", rounds_remaining=5, barters_total=5, barters_used=0, amity_grade="Neutral",
               trades=trades, trade_for=lambda g: next((t for t in trades if t.good == g), None))
    with mock.patch("brain.run_goal.run_task", return_value=check):
        offer, _whole, _grade, locked = cc._read("Dene Village", "Pipe")
    assert offer.obtain == 339 and offer.materials == RIGHT and locked
