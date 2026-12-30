"""No room for a material is answered by selling the excess, and then buying on.

Live 2026-12-14 at Porto. Whole shelves of Honey and Butter left 708 and 1,394 over the plan,
the hold took 623 of 1,538 Flour, and the next tile tap loaded nothing. That was reported as
"the tile is not taking taps" and the mission ended there — with the trim that would have made
room waiting for the gathers to finish.

User: *"just sell excessives, since we have that at the end, just need to wire that at any step
if no room"*, and *"they are all part of a goal rather than a strict sequence"*.
"""
from __future__ import annotations

import os
import types
import unittest
from unittest import mock

from brain.activities.market import FreeHold, Hold, MarketActivity, TrimHold
from brain.dispatcher import ActivityResult, BLOCKED, FINISHED, WORKING
from brain.mission import SubTask
from brain.mission_runner import DONE, RUNNING, MissionRunner

PLAN = {"Flour": 1538, "Honey": 1192, "Butter": 596}
AT_PORTO = types.SimpleNamespace(state="port_overworld", location="port_overworld", port="Porto")


def _runner():
    """Honey and Butter bought, each past its plan; standing in Porto for the Flour."""
    legs = [SubTask(f"gather:{port}", "gather", port, params={"port": port, "orders": {m: PLAN[m]}})
            for port, m in (("Groningen", "Honey"), ("Nantes", "Butter"), ("Porto", "Flour"))]
    legs[0].done = legs[1].done = True
    r = MissionRunner(subtasks=legs, coords={}, good="Holiday Cookie", village="Svear Village",
                      keep=("Water", "Food", *PLAN))
    r._materials_aboard = {"honey": 1900, "butter": 1990}
    with mock.patch.object(MissionRunner, "_per_round_needs", return_value={}):
        assert isinstance(r.next_goal(None, AT_PORTO), Hold)
    return r


def _no_room(flour=623):
    return ActivityResult(FINISHED, {"cargo_full": True, "port": "Porto", "materials": {
        "Flour": {"have": flour, "want": 1538, "state": "short"}}}, detail="buy at Porto")


TRIMMED = ActivityResult(FINISHED, {"trimmed": {"Honey": 708, "Butter": 1394},
                                    "owned": {"honey": 1192, "butter": 596, "flour": 623}})
FREED = ActivityResult(FINISHED, {"sold": []})


@mock.patch.object(MissionRunner, "_per_round_needs", return_value={})
@mock.patch.object(MissionRunner, "_another_source", return_value=None)
class TheMissionMakesRoomAndAsksAgain(unittest.TestCase):

    def test_no_room_is_free_then_trim_then_the_same_goods(self, *_):
        r = _runner()
        self.assertIsInstance(r.next_goal(_no_room(), AT_PORTO), FreeHold)
        trim = r.next_goal(FREED, AT_PORTO)
        self.assertIsInstance(trim, TrimHold)
        self.assertEqual(dict(trim.keep_qty), PLAN,
                         "every material down to the PLAN, the finished legs' included")
        again = r.next_goal(TRIMMED, AT_PORTO)
        self.assertIsInstance(again, Hold)
        self.assertEqual(dict(again.orders), {"Flour": 1538})
        self.assertFalse(r.subtasks[2].done, "the leg is not over because the hold was full")

    def test_the_counts_follow_the_trim(self, *_):
        r = _runner()
        for result in (_no_room(), FREED, TRIMMED):
            r.next_goal(result, AT_PORTO)
        self.assertEqual(r._materials_aboard["honey"], 1192)
        self.assertEqual(r._materials_aboard["butter"], 596)

    def test_no_excess_left_ends_the_leg_instead_of_trimming_again(self, *_):
        r = _runner()
        for result in (_no_room(), FREED, TRIMMED):
            r.next_goal(result, AT_PORTO)
        self.assertIsNone(r.next_goal(_no_room(900), AT_PORTO))
        self.assertEqual(r.status, DONE)

    def test_a_trim_that_sold_nothing_is_not_repeated(self, *_):
        r = _runner()
        unsold = ActivityResult(FINISHED, {"trimmed": {}, "owned": {"honey": 1900,
                                                                    "butter": 1990}})
        for result in (_no_room(), FREED, unsold):
            r.next_goal(result, AT_PORTO)
        self.assertIsNone(r.next_goal(_no_room(), AT_PORTO))

    def test_a_new_excess_makes_room_again(self, *_):
        r = _runner()
        for result in (_no_room(), FREED, TRIMMED):
            r.next_goal(result, AT_PORTO)
        r._materials_aboard["butter"] = 900            # bought past the plan since
        self.assertIsInstance(r.next_goal(_no_room(900), AT_PORTO), FreeHold)

    def test_a_refused_trim_does_not_end_the_mission(self, *_):
        r = _runner()
        r.next_goal(_no_room(), AT_PORTO)
        refused = ActivityResult(BLOCKED, {}, detail="the Sell tab would not open")
        self.assertIsInstance(r.next_goal(refused, AT_PORTO), TrimHold)
        self.assertIsInstance(r.next_goal(refused, AT_PORTO), Hold)
        self.assertEqual(r.status, RUNNING)

    def test_an_ordinary_result_trims_nothing(self, *_):
        r = _runner()
        going = ActivityResult(WORKING, {"materials": {"Flour": {"have": 623, "want": 1538,
                                                                 "state": "short"}}})
        self.assertIsInstance(r.next_goal(going, AT_PORTO), Hold)


class ThePlanIsLoweredToWhatTheHoldCarries(unittest.TestCase):
    """2026-12-30, Naples: Wine and Coffee for 13 rounds left room for 6 rounds of Silverware."""
    RECIPE = {"Silverware": 46, "Coffee": 166, "Wine": 166}

    def _at_genoa(self):
        leg = SubTask(id="gather:Genoa", kind="gather", location="Genoa",
                      params={"port": "Genoa", "orders": {"Silverware": 610}})
        return MissionRunner(subtasks=[leg], coords={}, good="Mastic", village="Nubia Village",
                             keep=("Water", "Food", *self.RECIPE))

    def _full(self, silver):
        return ActivityResult(FINISHED, {"cargo_full": True, "port": "Genoa", "materials": {
            "Silverware": {"have": silver, "want": 610, "state": "short"}}})

    def test_it_sells_the_others_down_and_buys_the_short_one(self):
        at = types.SimpleNamespace(state="port_overworld", location="port_overworld", port="Genoa")
        r = self._at_genoa()
        nothing = ActivityResult(FINISHED, {"trimmed": {}, "owned": {
            "wine": 2203, "coffee": 2203, "silverware": 301}})
        with mock.patch.object(MissionRunner, "_per_round_needs", return_value=self.RECIPE), \
                mock.patch.object(MissionRunner, "_another_source", return_value=None):
            r.next_goal(None, at)
            for result in (self._full(301), FREED, nothing):       # the plan first, as before
                r.next_goal(result, at)
            self.assertIsInstance(r.next_goal(self._full(301), at), FreeHold)
            trim = r.next_goal(FREED, at)
            self.assertEqual(dict(trim.keep_qty), {"Silverware": 572, "Coffee": 2067, "Wine": 2067})
            sold = ActivityResult(FINISHED, {"owned": {"wine": 2067, "coffee": 2067,
                                                       "silverware": 301}})
            self.assertEqual(dict(r.next_goal(sold, at).orders), {"Silverware": 572})
            self.assertIsNone(r.next_goal(self._full(560), at), "balanced: not lowered again")


class TheMarketSaysWhichItWas(unittest.TestCase):
    """An empty cart after staging: a tap that did not land, or a hold with no room."""

    def _third_try(self, counter):
        from tests.test_buying_is_one_action_per_tick import _Goal, _run, _state, _tile
        s, goal, rows = _state(), _Goal({"Flour": 1538}), [_tile("Flour", 347)]
        with mock.patch("actions.buy_materials._read_cargo_used_cap", return_value=counter):
            for _ in range(3):
                out, _taps = _run(s, goal, rows, cost=0)
        return out

    def test_less_space_than_the_shelf_is_no_room(self):
        out = self._third_try((5309, 5373))
        self.assertEqual((out["do"], out.get("cargo_full")), ("finished", True))

    def test_plenty_of_space_is_a_dead_tile(self):
        self.assertEqual(self._third_try((1200, 5373))["do"], "blocked")

    def test_an_unread_counter_makes_no_claim(self):
        self.assertEqual(self._third_try(None)["do"], "blocked")

    def test_it_reaches_the_mission(self):
        act = MarketActivity(capture_fn=lambda: object(), tap_fn=lambda *a: None,
                             omni_fn=lambda _f: [])
        res = act._as_result({"do": "finished", "why": "no room", "cargo_full": True},
                             Hold(orders={"Flour": 1538}), "Porto", what="buy")
        self.assertTrue(res.observed["cargo_full"])


class ThePortoFrame(unittest.TestCase):
    STAGE = "tests/stage_suite/frames/porto_hold_full_cart_empty.png"

    def test_the_hold_has_no_room_for_the_flour(self):
        if not os.path.exists(self.STAGE):
            self.skipTest("stage frame not available")
        from PIL import Image
        from brain.activities.market_buy import _no_room_for
        goods = {"flour": types.SimpleNamespace(available_qty=347)}
        self.assertTrue(_no_room_for(Image.open(self.STAGE).convert("RGB"), goods, ["Flour"]))


if __name__ == "__main__":
    unittest.main()
