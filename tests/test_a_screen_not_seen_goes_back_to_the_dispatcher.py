"""An activity that cannot see what it needs hands back, so the right activity can be chosen.

User, 2026-12-12: "make it a rule for any activity that if it still does not recognise it,
return to the dispatcher, so the dispatcher can dispatch to the right activity."

BLOCKED ends the leg, so answering BLOCKED for a failed look lost the leg to a notice fading
out. The activity says UNREAD; the dispatcher looks and routes again, and only tells the task
runner after `_MAX_UNREAD_LOOKS` in a row.
"""
from __future__ import annotations

import ast
import re
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from brain.dispatcher import (_MAX_UNREAD_LOOKS, ActivityResult, BLOCKED, Dispatcher, FINISHED,
                              UNREAD, UNRECOGNISED)
from brain.run_goal import run_goal

_ACTIVITIES = Path(__file__).resolve().parents[1] / "brain/activities"


class _Act:
    def __init__(self, name, results, clears=False):
        self.name, self.results, self.calls = name, list(results), 0
        self.CLEARS_SCREEN = clears

    def work(self, _goal, _state):
        self.calls += 1
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


def _unread():
    return ActivityResult(UNREAD, {"port": "Jolo"}, detail="could not read the Sell grid")


def _done():
    return ActivityResult(FINISHED, {"sold": 1})


def _goal(where, **activities):
    """Run one goal over a scripted list of screens; the last one repeats."""
    seen = list(where)

    def perceive():
        return types.SimpleNamespace(state=seen.pop(0) if len(seen) > 1 else seen[0],
                                     frame=None, dialog=None)

    with patch("brain.unexpected_dialog.clear_blockers", return_value={}):
        return run_goal("sell", perceive=perceive, activities=activities)


class TheDispatcherCountsTheLooks(unittest.TestCase):
    def test_one_bad_look_does_not_end_the_order(self):
        market = _Act("market", [_unread(), _done()])
        self.assertEqual(_goal(["market"], market=market).status, FINISHED)
        self.assertEqual(market.calls, 2)

    def test_the_activity_for_what_is_REALLY_there_gets_the_next_step(self):
        """The case it exists for: a notice came up over the market."""
        market = _Act("market", [_unread(), _done()])
        notice = _Act("transient", [ActivityResult(FINISHED, {"gesture": "tap"})], clears=True)
        r = _goal(["market", "transient", "market"], market=market, transient=notice)
        self.assertEqual((r.status, notice.calls, market.calls), (FINISHED, 1, 2))

    def test_it_ends_as_BLOCKED_with_its_reason_not_as_a_silent_stall(self):
        market = _Act("market", [_unread()])
        r = _goal(["market"], market=market)
        self.assertEqual((r.status, r.detail), (BLOCKED, "could not read the Sell grid"))
        self.assertEqual(r.observed["port"], "Jolo")
        self.assertEqual(market.calls, _MAX_UNREAD_LOOKS)

    def _dispatcher(self):
        return Dispatcher(perceive=lambda: None, activities={}, next_goal=lambda *_: None,
                          to_intent=lambda *_: None, dispatch=lambda _: None)

    def test_only_looks_IN_A_ROW_on_the_same_screen_count(self):
        d = self._dispatcher()
        market, village = (types.SimpleNamespace(state=s) for s in ("market", "village"))
        for _ in range(_MAX_UNREAD_LOOKS - 1):
            self.assertEqual(d._look_again(_unread(), market).status, UNRECOGNISED)
        self.assertEqual(d._look_again(_unread(), village).status, UNRECOGNISED)
        d._look_again(_done(), village)
        self.assertEqual(d._look_again(_unread(), village).observed["unread_looks"], 1)


class NoActivityCallsAFailedLookARefusal(unittest.TestCase):
    """The rule for the NEXT activity: a BLOCKED whose reason is "I could not see it" is the
    defect. Two keep it on purpose — each has already handed back for its own bounded looks."""

    _ALREADY_LOOKED = {"goods appear staged but no Sell button can be found",
                       "that this pass could not price"}
    _FAILED_LOOK = re.compile(r"could not (be )?(read|found|located|select)|cannot see|"
                              r"\bno \w+( \w+)? (button|control)|has no \w+ button", re.I)

    def _texts(self, node):
        return " ".join(n.value for n in ast.walk(node)
                        if isinstance(n, ast.Constant) and isinstance(n.value, str))

    def _blocked(self, tree):
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "ActivityResult" \
                    and n.args and getattr(n.args[0], "id", "") == "BLOCKED":
                yield n
            if isinstance(n, ast.Dict) and any(
                    getattr(k, "value", None) == "do" and getattr(v, "value", None) == "blocked"
                    for k, v in zip(n.keys, n.values)):
                yield n

    def test_the_scan_sees_the_refusals_and_none_is_a_failed_look(self):
        found, wrong = 0, []
        for path in sorted(_ACTIVITIES.glob("*.py")):
            for n in self._blocked(ast.parse(path.read_text())):
                found += 1
                said = self._texts(n)
                if self._FAILED_LOOK.search(said) \
                        and not any(ok in said for ok in self._ALREADY_LOOKED):
                    wrong.append(f"{path.name}:{n.lineno}: {said}")
        self.assertGreater(found, 10, "the scan is not reading the activities any more")
        self.assertEqual(wrong, [], "answer UNREAD; the dispatcher will look and route again")


if __name__ == "__main__":
    unittest.main()
