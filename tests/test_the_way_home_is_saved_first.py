"""A route planned in one port to be sailed from another, and kept until it has been; and the parts of a
stage that keep a later stage's cargo aboard."""
from __future__ import annotations

import types
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from actions import overflow_dialog
from brain import barter_chain_command as cc
from brain.activities import route_planner as rpl
from brain.activities.route_planner import PlanRoute
from brain.activities.village import Barter
from brain.barter_chain import CannotPlan
from brain.barter_runner import FAILED
from brain.dispatcher import BLOCKED, FINISHED
from brain.mission import MissionTail, Opportunity, build_barter_graph
from tests.test_a_barter_over_two_days import VILLAGE, activity
from tests.test_a_route_is_planned_in_the_game import _plan, _Screen
from tests.test_overflow_dialog import _discard_frame, _overflow_frame

ROUTE = PlanRoute(to="D", origin="A", leg_days=12, leaves_from="V", stops=("C", "D"))


# ── the planner, given its stops ─────────────────────────────────────────────

def test_the_first_leg_is_not_judged_by_its_length():
    planning, _, _ = _plan(_Screen({"C": (40, True), "D": (10, True)}), ROUTE)
    assert planning.stops == ["C", "D"] and planning.days == [40, 10]


@pytest.mark.parametrize("legs, words", [
    ({"C": (40, True), "D": (15, True)}, "C to D"),        # a later leg is
    ({"C": (9, False), "D": (10, True)}, "A to C"),        # and red refuses the first one too
    ({"C": (9, True), "D": (10, False)}, "C to D")])
def test_a_leg_that_is_no_good_ends_it(legs, words):
    screen = _Screen(legs)
    planning, result, _ = _plan(screen, ROUTE)
    assert result.status == BLOCKED and words in result.detail
    assert not any("save" in (t[2] or "") for t in screen.taps if len(t) > 2)


@pytest.fixture
def routes(tmp_path, monkeypatch):
    monkeypatch.setattr(rpl, "_BOT_ROUTES", tmp_path / "routes.json")


def test_it_survives_the_routes_planned_after_it(routes):
    names = ["Sailing Route 1", "Sailing Route 2", "Sailing Route 3"]
    rpl._write_bot_routes(names)
    rpl.reserve_route("Dene Village", "Port Said", names[0], [4, 6, 5])
    rpl.keep_route("London", "Jakarta", names[1], 9)
    rows = [(n, None) for n in names]
    assert [n for n, _ in rpl._may_delete(rows)] == [names[2], names[1]]
    assert rpl.route_from("Dene Village", "Port Said") == (names[0], [4, 6, 5])
    rpl.release_routes()
    assert names[0] in [n for n, _ in rpl._may_delete(rows)]
    assert rpl.route_from("Dene Village", "Port Said") == (names[0], [4, 6, 5])    # still good next time
    rpl._write_bot_routes(names[1:])
    assert rpl.route_from("Dene Village", "Port Said") is None


# ── a stage and the cargo of the next ────────────────────────────────────────

def test_a_stage_stops_at_the_rounds_the_later_ones_take():
    a = activity(5)
    goal = Barter("Ruby", "V", most_rounds=1)
    a.work(goal, VILLAGE)
    assert len(a.spent) == 1
    a._committed = 1
    assert a.work(goal, VILLAGE).status == FINISHED and len(a.spent) == 1


@pytest.mark.parametrize("leftovers, makes, rounds", [(True, 124, 1), (True, 832, 0), (False, 124, 0), (True, 0, 0)])
def test_what_is_left_of_the_materials_makes_one_smaller_round(leftovers, makes, rounds):
    """Amis, 2027-01-01: after the round of 832 the panel offered 124 more, and the bot sailed without them."""
    a = activity(5)
    goal = Barter("Ruby", "V", most_rounds=1, leftovers=leftovers)
    a._reading = lambda: NS(output_quantity=832, materials=[], amity_grade="Neutral")
    a.work(goal, VILLAGE)
    a._committed = 1
    a._reading = lambda: NS(output_quantity=makes, materials=[], amity_grade="Neutral")
    a.work(goal, VILLAGE)
    assert len(a.spent) == 1 + rounds
    a._committed = 1 + rounds
    assert a.work(goal, VILLAGE).status == FINISHED and len(a.spent) == 1 + rounds


@pytest.mark.parametrize("last, spare", [(True, None), (False, [(900, 700)])])
def test_an_overflow_never_takes_a_later_stages_goods(last, spare):
    """Ebony is for Dene, and here it is a material of this barter as well."""
    tiles = [("Water", 400), ("Food", 400), ("Ebony", 900), ("Goat", 300)]
    showing, tapped = [None], []

    def capture():
        return showing[0]

    def omni(frame):
        return (_overflow_frame(200, [q for _, q in tiles]) if frame is None
                else _discard_frame(frame, dict(tiles)[frame], dict(tiles)[frame]))

    def tap(e, **kw):
        why = kw.get("why", "")
        tapped.append(why)
        if e.label in ("Cancel", "Ok", "Receive"):
            showing[0] = None
        else:
            showing[0] = next(n for n, q in tiles if f"{q:,}" == e.label)

    with mock.patch("vision.number_reader.compare"), mock.patch("vision.number_reader.picture_of_tile"):
        got = overflow_dialog.clear_overflow(
            output_good="Guinea Pig", needs_per_round={"Ebony": 52, "Goat": 126}, last_round=last,
            spare=spare, reserves={"water": 390, "food": 390}, keep=("Ebony",), capture_fn=capture,
            tap_fn=lambda *a: None, omni_fn=omni, ui_mod=types.SimpleNamespace(tap_element=tap),
            type_qty_fn=lambda *a, **k: True)
    assert not any("discard Ebony" in w for w in tapped), tapped
    assert any("discard Goat" in w for w in tapped) is last
    assert "Ebony" not in str(got["discarded"])


def test_without_selling_does_not_sell():
    graph = build_barter_graph(Opportunity(kind="seasonal_barter", good="Pipe", sell_port="Suez",
                                           village="Dene Village", rounds=1, recipe=None),
                               NS(purchases={}, keep={}), MissionTail(kind="sail_only", value="Suez"))
    assert graph[-1].kind == "sail_to_sell" and graph[-1].params["keep_aboard"]


# ── reading a village ────────────────────────────────────────────────────────

def read(**kw):
    seen = dict(status="done", reason="", rounds_remaining=5, barters_used=2, barters_total=5, amity_grade="Neutral",
                trades=[NS(good="Pipe", obtain=339, locked=False,
                           materials={"Ebony": 52, "Guinea Pig": 42, "Reeves'$ muntjac": 42})])
    seen.update(kw)
    runner = NS(**seen, trade_for=lambda g: next((t for t in seen["trades"] if t.good == g), None))
    with mock.patch("brain.run_goal.run_task", return_value=runner):
        return cc._read("Dene Village", "Pipe")


def test_a_misread_material_is_the_good_the_other_village_makes():
    offer, whole_day, grade, locked = read()
    assert set(offer.materials) == {"Ebony", "Guinea Pig", "Reeves's muntjac"} and offer.obtain == 339
    # Pipe takes Friendly, which gifts bring: 7 rounds, two of them played.
    assert (offer.rounds, grade, locked, whole_day) == (5, "Neutral", False, 7)


@pytest.mark.parametrize("wrong", [dict(status=FAILED, reason="not found"), dict(rounds_remaining=None),
                                   dict(trades=[NS(good="Qulliq", obtain=1, materials={})])])
def test_a_village_that_does_not_read_stops_it(wrong):
    with pytest.raises(CannotPlan):
        read(**wrong)


def test_the_villages_come_from_the_kb_and_never_one_not_entered():
    from brain.barter_command import parse_barter_command
    from brain.sea_distance import ice_open
    with ice_open():
        stages = cc._stages_of(parse_barter_command("barter Pipe at Dene Village, and sail to Suez"))
    assert stages[0] == ("Pipe", "Dene Village")
    assert sorted(stages[1:]) == [("Guinea Pig", "Bororó Village"),     # in the order of the recipe
                                  ("Reeves's muntjac", "Amis Village")]
