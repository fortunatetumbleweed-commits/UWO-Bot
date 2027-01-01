"""Entering a building is one goal for every building — market, harbour, Bureau, or the next.

User, 2026-12-11: the bot needs a generic way in. A building can be tapped through its panel
when it is in sight on the overworld, and can always be found in the building list in the
right panel, scrolling down if the port has many. The HOW already existed
(`actions.port_panel.tap_building_entry`: nameplate, list paged down, port map); what was
missing was a goal any caller could state — "be inside the Bureau" — whose completion is read
off the screen, plus the routing out of the wrong building first.
"""

from __future__ import annotations

import types
import unittest
from unittest.mock import patch

from brain.activities.harbor import HarborActivity
from brain.activities.market import MarketActivity
from brain.activities.port import EnterBuilding, screens_of
from brain.dispatcher import FINISHED
from brain.intents import to_intent
from brain.run_goal import run_goal


def _at(where):
    return types.SimpleNamespace(state=where, port="Jolo")


class InsideIsReadOffTheScreen(unittest.TestCase):

    def test_the_landing_page_is_inside(self):
        self.assertTrue(EnterBuilding("bureau").met(_at("building:bureau")))

    def test_a_menu_page_of_the_building_is_inside(self):
        # Measured: the Bureau's Invest page reads `sub_menu:invest`, not the Bureau.
        self.assertTrue(EnterBuilding("Bureau").met(_at("sub_menu:invest")))

    def test_another_building_is_not(self):
        self.assertFalse(EnterBuilding("bureau").met(_at("building:market")))
        self.assertFalse(EnterBuilding("bureau").met(_at("sub_menu:purchase")))

    def test_the_overworld_is_not(self):
        self.assertFalse(EnterBuilding("bureau").met(_at("port_overworld")))

    def test_the_harbour_answers_to_both_spellings(self):
        self.assertTrue(EnterBuilding("harbour").met(_at("building:harbor")))
        self.assertTrue(EnterBuilding("harbor").met(_at("building:harbour")))

    def test_a_building_nobody_listed_is_its_landing_page(self):
        self.assertEqual(screens_of("Shipyard"), ("building:shipyard",))


class TheTableAgreesWithTheActivities(unittest.TestCase):
    """Two lists of where the market is is how ENTER_BUILDING got dispatched inside the
    market on 2026-08-26. The table cannot import the activities (they import its module),
    so it is pinned to them here instead."""

    def test_the_market(self):
        self.assertEqual(set(screens_of("market")), set(MarketActivity.SERVES))

    def test_the_harbour(self):
        self.assertEqual(set(screens_of("harbor")), set(HarborActivity.SERVES))


class OutOfTheWrongBuildingThenIn(unittest.TestCase):

    def test_from_the_overworld_it_goes_in(self):
        intent = to_intent(EnterBuilding("Bureau"), _at("port_overworld"))
        self.assertEqual(intent.name, "ENTER_BUILDING")
        self.assertEqual(intent.extras["name"], "bureau")

    def test_from_another_building_it_leaves_first(self):
        intent = to_intent(EnterBuilding("bureau"), _at("building:market"))
        self.assertEqual(intent.name, "EXIT_BUILDING")

    def test_from_another_buildings_menu_page_it_leaves_first(self):
        intent = to_intent(EnterBuilding("market"), _at("sub_menu:invest"))
        self.assertEqual(intent.name, "EXIT_BUILDING")

    def test_inside_already_nothing_is_dispatched(self):
        self.assertIsNone(to_intent(EnterBuilding("bureau"), _at("sub_menu:invest")))

    def test_a_village_is_never_walked_out_of(self):
        # Leaving a village puts the fleet at sea. There is no building to enter here; the
        # entry is asked for and the village's declared capabilities refuse it.
        for where in ("village", "sub_menu:barter"):
            intent = to_intent(EnterBuilding("bureau"), _at(where))
            self.assertNotEqual(intent.name, "EXIT_BUILDING", where)


class OneRuleForEveryBuilding(unittest.TestCase):
    """User, 2026-12-12: each goal is achieved in a building, and from any other building the
    way there is out to the overworld, where the building list is, then in.

    The goals come from the registry, so the next building's activity is held to this the day
    it is registered, with no branch to add and no test to write.
    """

    def _goals(self):
        from brain.activities.bureau import Invest
        from brain.activities.harbor import Depart, LoadSupplies, RecruitCrew
        from brain.activities.immigration import UseCanal
        from brain.activities.market import FreeHold, Hold, LookAtGood, SellHold, TrimHold
        return {"market": [Hold({"Iron": 200}), FreeHold(), TrimHold({}), SellHold(),
                           LookAtGood("Iron")],
                "harbor": [Depart("Faro"), RecruitCrew(), LoadSupplies()], "bureau": [Invest(2_000)],
                "immigration office": [UseCanal("Suez")]}

    def test_out_of_any_other_building_then_in(self):
        goals = self._goals()
        wrong = {"market": "sub_menu:invest", "harbor": "sub_menu:sell",
                 "bureau": "sub_menu:departure", "immigration office": "sub_menu:sell"}
        for building, asked in goals.items():
            for goal in asked:
                # ...a building some activity serves, and two nobody does.
                for where in (wrong[building], "building:tavern", "sub_menu:tax"):
                    self.assertEqual(to_intent(goal, _at(where)).name, "EXIT_BUILDING",
                                     (str(goal), where))
                entry = to_intent(goal, _at("port_overworld"))
                self.assertEqual((entry.name, entry.extras["name"]),
                                 ("ENTER_BUILDING", building))
                for where in screens_of(building):
                    self.assertIsNone(to_intent(goal, _at(where)), (str(goal), where))

    def test_every_registered_building_is_covered_above(self):
        from brain.intents import _building_for
        from brain.run_goal import default_activities
        served = {type(a): a for l in default_activities().values() for a in l}
        in_buildings = {g for a in served.values() for g in (getattr(a, "GOALS", None) or ())
                        if any(p.startswith("building:") for p in a.SERVES)
                        and all(":" in p for p in a.SERVES)}
        asked = [g for gs in self._goals().values() for g in gs]
        self.assertEqual({type(g) for g in asked}, in_buildings)
        for building, gs in self._goals().items():
            for g in gs:
                self.assertEqual(_building_for(g)[0], building)

    def test_a_building_nobody_could_name_is_not_left_on_a_guess(self):
        # It may be the right one, and leaving the market drops the cart.
        for where in ("building", "sub_menu"):
            for gs in self._goals().values():
                self.assertNotEqual(to_intent(gs[0], _at(where)).name, "EXIT_BUILDING")

    def test_no_page_of_a_village_is_left_for_a_building(self):
        for where in ("village", "sub_menu:barter", "sub_menu:gifting", "sub_menu:loot",
                      "sub_menu:explore", "sub_menu:recruit crew"):
            for gs in self._goals().values():
                self.assertNotEqual(to_intent(gs[0], _at(where)).name, "EXIT_BUILDING", where)


class TheRunEndsWhenTheScreenSaysSo(unittest.TestCase):

    def test_already_inside_costs_no_tap(self):
        with patch("brain.intents.dispatch") as dispatched:
            res = run_goal(EnterBuilding("bureau"), max_ticks=3,
                           perceive=lambda: _at("sub_menu:invest"), activities={})
        self.assertEqual(res.status, FINISHED)
        dispatched.assert_not_called()

    def test_it_walks_out_and_in_and_stops_inside(self):
        seen = ["building:market", "port_overworld", "building:bureau"]
        sent = []

        def _dispatch(intent):
            sent.append(intent.name)
            seen.pop(0)
            return {"tapped": True}

        with patch("brain.run_goal.dispatch", side_effect=_dispatch), \
                patch("brain.run_goal._sleep_jittered"):
            res = run_goal(EnterBuilding("bureau"), max_ticks=12,
                           perceive=lambda: _at(seen[0]), activities={})
        self.assertIsNotNone(res, f"never finished; dispatched {sent}")
        self.assertEqual(res.status, FINISHED)
        self.assertEqual(sent, ["EXIT_BUILDING", "ENTER_BUILDING"])


if __name__ == "__main__":
    unittest.main()
