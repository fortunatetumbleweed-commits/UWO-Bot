"""Claude's view of a decision is asked beside the rules and never decides or stops anything
(`docs/strategy_by_llm.md`, step 2). Offline: nobody is asked."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from brain import strategy_advice as advice
from brain import strategy_questions as questions
from brain.activities import village
from brain.activities.market import LookAtGood
from brain.activities.world_map import ReadEventSchedule
from brain.bazaar_runner import BazaarSale
from brain.dispatcher import FINISHED, ActivityResult


@pytest.fixture
def rows(tmp_path, monkeypatch):
    path = tmp_path / "decisions.jsonl"
    monkeypatch.setattr(advice, "ROWS", path)
    monkeypatch.setattr(advice, "_consult", lambda row: {"choice": "b", "why": "9 beats 3"})
    yield lambda: [json.loads(line) for line in path.read_text().splitlines()]
    advice.finish({})


QUESTION = {"goal": "g", "facts": ["f"], "options": {"a": "A", "b": "B"}, "rule": "a"}


def test_nothing_is_asked_unless_a_run_turned_it_on():
    assert advice._run is None
    assert advice.ask("x", lambda: pytest.fail("the question was put together")) is None


def test_both_choices_and_what_came_of_it_are_kept(rows):
    advice.start("run")
    advice.came_of(advice.ask("x", lambda: dict(QUESTION)), "sold")
    advice.finish({"ok": True})
    got = {k: v for r in rows() for k, v in r.items()}
    assert (got["rule"], got["choice"], got["came_of"]) == ("a", "b", "sold")
    assert got["run_ended"] == {"ok": True}


def test_the_run_does_not_wait_for_the_answer(rows, monkeypatch):
    goes_on = threading.Event()
    monkeypatch.setattr(advice, "_consult",
                        lambda row: goes_on.wait(5) and {"choice": "b", "why": ""})
    advice.start("run")
    advice.ask("x", lambda: dict(QUESTION))     # back before the answer, or the event is never set
    goes_on.set()
    advice.finish({})
    assert rows()[0]["choice"] == "b"


@pytest.mark.parametrize("question", [lambda: 1 / 0, lambda: {**QUESTION, "rule": "c"}])
def test_a_question_that_cannot_be_put_stops_nothing(rows, question):
    advice.start("run")
    assert advice.ask("x", question) is None


def test_no_answer_is_kept_as_no_answer(rows, monkeypatch):
    def down(row):
        raise ConnectionError("no internet")
    monkeypatch.setattr(advice, "_consult", down)
    advice.start("run")
    advice.ask("x", lambda: dict(QUESTION))
    advice.finish({})
    assert rows()[0]["choice"] is None


# ── what goes overboard ─────────────────────────────────────────────────────
def hold(plan, found, **kw):
    given = dict(good="Balas Ruby", pending=256, to_come=512, rounds_after=2, last_round=False,
                 spare=[(200, 23), (90, 0)], needs={"Diamond": 30}, reserve=160, now=0.0, leave_by=None)
    return questions.full_hold(plan=[NS(name=n, qty=q) for n, q in plan],
                               found=[{"name": n, "qty": q} for n, q in found], **{**given, **kw})


def test_the_ruby_overflow_offers_all_the_supplies_too():
    """2027-01-01 09:11: the rules threw out the water alone, and the user wanted all the excess."""
    q = hold([("Water", 273)], [("Water", 433), ("Food", 432)])
    assert q["rule"] == "one_supply"
    assert "273 Water and 272 Food" in q["options"]["all_supply"]
    assert "545 of the 768" in q["options"]["all_supply"]


def test_all_the_supplies_are_recognised_as_the_rules_choice():
    assert hold([("Water", 273), ("Food", 272)],
                [("Water", 433), ("Food", 432)])["rule"] == "all_supply"


def test_supplies_nobody_looked_at_are_said_to_be_unknown():
    q = hold([("Diamond", 23)], [("Diamond", 212)])
    assert q["rule"] == "materials" and "not known" in q["options"]["all_supply"]


def test_nothing_discarded():
    assert hold([], [])["rule"] == "receive"


def test_supplies_at_the_floor_are_not_offered():
    q = hold([], [("Water", 160), ("Food", 150)])
    assert "all_supply" not in q["options"]


def test_a_mixed_choice_is_still_among_the_options():
    q = hold([("Water", 273), ("Diamond", 23)], [("Water", 433), ("Food", 432), ("Diamond", 212)])
    assert q["rule"] in q["options"] and "273 Water and 23 Diamond" in q["options"][q["rule"]]


def test_the_village_asks_about_a_full_hold(rows, monkeypatch):
    def clear(on_choice, **_kw):
        on_choice([], [])
        return {"ok": True, "sacrificed": 5, "discarded": [], "reason": "r"}
    monkeypatch.setattr("actions.overflow_dialog.clear_overflow", clear)
    advice.start("run")
    village._default_jettison("Mastic", {"Wine": 190}, last_round=False, rounds_after=2)(5)
    advice.finish({})
    assert any(r.get("kind") == "full hold" for r in rows())
    assert any((r.get("came_of") or {}).get("sacrificed") == 5 for r in rows())


# ── another round, or leave ─────────────────────────────────────────────────
def at_the_village(leave_in):
    act = village.VillageActivity()
    act._leave_by = time.time() + leave_in
    act._in_time = act._rounds_in_time(False)
    act._tick_reading = NS(materials=[NS(label="Wine", have=158, need=193)], output_quantity=400)
    return act


@pytest.mark.parametrize("leave_in, rule", [(60, "round"), (10, "leave"), (-30, "leave")])
def test_asked_once_a_round_when_the_clock_is_close(rows, leave_in, rule):
    advice.start("run")
    act = at_the_village(leave_in)
    for _look in range(3):
        act._ask_about_another_round(village.Barter("Mastic"), NS(rounds_remaining=2), False)
    advice.finish({})
    asked = [r for r in rows() if r.get("kind") == "another round"]
    assert [r["rule"] for r in asked] == [rule]


def test_not_asked_while_there_is_plenty_of_time(rows, monkeypatch):
    monkeypatch.setattr(advice, "ask", lambda *a: pytest.fail("asked"))
    at_the_village(3600)._ask_about_another_round(village.Barter("Mastic"), NS(), False)


def test_the_reading_before_goes_along(rows):
    """158 Wine after 1,351 less 193: only the reading before shows that it is a misread."""
    advice.start("run")
    act = at_the_village(100)
    act._materials_before = ["Wine 1351/193"]
    act._ask_about_another_round(village.Barter("Mastic"), NS(rounds_remaining=0), False)
    advice.finish({})
    assert "1351/193" in " ".join(rows()[0]["facts"])


def test_past_the_moment_to_leave_is_said_as_after():
    q = questions.another_round(good="Mastic", in_time=0, round_s=46, now=100.0, leave_by=80.0,
                                margin_s=300, rounds_played=5, brings=400, funded=2, materials=[],
                                before=[])
    assert "1 min 06 s after" in q["options"]["round"] and "0 min 20 s after" in q["options"]["leave"]


# ── the event schedule, or the market ───────────────────────────────────────
def test_the_sale_asks_twice_and_does_what_it_always_did(rows):
    now = datetime(2027, 1, 1, 15, 44, tzinfo=timezone.utc)
    sale = BazaarSale("Dublin", "Balas Ruby", clock=lambda: now,
                      listed_until=(now + timedelta(minutes=16)).timestamp())
    advice.start("run")
    assert isinstance(sale.next_goal(None, None), LookAtGood)
    then = sale.next_goal(ActivityResult(FINISHED, {"category": "Jewelry", "index": 154}), None)
    assert isinstance(then, ReadEventSchedule)
    sale.next_goal(ActivityResult(FINISHED, {"events": []}), None)
    advice.finish({})
    got = rows()
    assert [r["kind"] for r in got if "kind" in r].count("event or market") == 1
    page = next(r for r in got if r.get("kind") == "sell or schedule")
    assert page["rule"] == "schedule" and "154%" in " ".join(page["facts"])
    assert sum("came_of" in r for r in got) == 2
