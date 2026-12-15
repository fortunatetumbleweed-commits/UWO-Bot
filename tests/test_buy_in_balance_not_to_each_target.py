"""A round consumes ALL its materials, so the barter is capped by the SCARCEST.

Live 2026-09-06, the Hutu run:

    Pig     bought 1,828   used 1,099   left 729
    Raisin  bought 1,100   used 1,099   left 1

Raisin capped the barter at 6 rounds, so 729 Pig — 40% of what was bought — was carried to
the village and back unused: money, gems, hold space, and the Faro refreshes that fetched it.
The plan bought each material to its own padded 1,755 as though they were independent.

WHAT THIS DOES NOT FIX, and the numbers above are exactly that case: Pig was gathered FIRST,
before Raisin's shortfall could be known, so no cap could have seen it coming. This bites when
the scarce material is gathered first, or when a later leg would top up one already past the
cap. Knowing in advance that Madeira's Raisin is thin is the season flag's job
(`docs/low_stock_as_a_planning_input.md`); the two are meant to compound.

THE LIMIT NEVER RAN LIVE UNTIL 2026-12-14. These tests handed it `{"Pig": 183, ...}`, while the
saved recipe is `{"good", "obtain", "materials", "amity"}`; live it failed on every call and said
so only at DEBUG. So the recipe here goes through the real `mission_progress.start`.
"""

from __future__ import annotations

import types
import unittest
from contextlib import contextmanager
from unittest import mock

from brain.mission_runner import MissionRunner

RECIPE = {"Pig": 183, "Raisin": 183}        # per round, at max amity


def _runner(orders, aboard):
    m = MissionRunner.__new__(MissionRunner)
    m.subtasks = [types.SimpleNamespace(kind="gather", id="gather:Faro", done=False,
                                        params={"orders": dict(orders)})]
    m._materials_aboard = dict(aboard)
    return m


@contextmanager
def _with_recipe(materials):
    """The recipe exactly as `barter_command` pins it, through the real save."""
    from brain import mission_progress
    saved = {}
    with mock.patch.object(mission_progress, "remember", lambda key, value: saved.update(value)):
        mission_progress.start("San Village", "Bambara Groundnut", 6,
                               recipe={"good": "Bambara Groundnut", "obtain": 739,
                                       "materials": dict(materials), "amity": "Neutral"}
                               if materials else None)
    with mock.patch.object(mission_progress, "current", return_value=saved):
        yield


class TheWantIsCappedByTheScarcestMaterial(unittest.TestCase):

    def test_a_FINISHED_material_caps_the_one_still_being_bought(self):
        """Raisin's gathers are done at 1,100, so Pig past 1,100 can never be bartered."""
        m = _runner({"Pig": 1755}, {"raisin": 1100, "pig": 457})
        with _with_recipe(RECIPE):
            self.assertEqual(m._everything_still_wanted(), {"Pig": 1100})

    def test_the_cap_follows_the_recipe_when_the_amounts_differ(self):
        m = _runner({"Pig": 1755}, {"raisin": 881})
        with _with_recipe({"Pig": 218, "Raisin": 248}):
            self.assertEqual(m._everything_still_wanted(), {"Pig": 775})   # 881 * 218 / 248

    def test_the_extra_is_kept_when_nothing_is_short(self):
        """San, 2026-12-14: 6 rounds of 248 plus 15%. Raisin came in full, so Pig is not cut."""
        m = _runner({"Pig": 1712}, {"raisin": 1712})
        with _with_recipe({"Raisin": 248, "Pig": 248}):
            self.assertEqual(m._everything_still_wanted(), {"Pig": 1712})

    def test_A_MATERIAL_STILL_BEING_BOUGHT_IS_NOT_A_CONSTRAINT(self):
        """Neither on itself nor on the others: it can still catch up."""
        m = _runner({"Pig": 1755, "Raisin": 1755}, {"raisin": 1464, "pig": 200})
        with _with_recipe(RECIPE):
            self.assertEqual(m._everything_still_wanted(), {"Pig": 1755, "Raisin": 1755})

    def test_leftovers_of_one_material_do_not_close_its_leg(self):
        """Some Pig left over and no Raisin yet: holding Pig back to what is aboard closed the
        Gijón leg without a voyage, and the mission would have bartered one round."""
        m = _runner({"Pig": 1712}, {"pig": 472, "raisin": 0})
        m.completed = []
        m.subtasks.append(types.SimpleNamespace(kind="gather", id="gather:Madeira", done=False,
                                                params={"orders": {"Raisin": 1712}}))
        with _with_recipe({"Raisin": 248, "Pig": 248}):
            m._settle_gathers_already_aboard()
        self.assertEqual([t.done for t in m.subtasks], [False, False])

    def test_an_UNREAD_or_ZERO_material_yields_no_cap(self):
        """A misread must not cancel the rest of the gather."""
        for aboard in ({"pig": 500}, {"pig": 500, "raisin": 0}):
            m = _runner({"Pig": 1755}, aboard)
            with _with_recipe(RECIPE):
                self.assertEqual(m._everything_still_wanted(), {"Pig": 1755})

    def test_NO_RECIPE_means_no_cap(self):
        """A cap computed from a guess is worse than none."""
        m = _runner({"Pig": 1755}, {"raisin": 1100})
        with _with_recipe(None):
            self.assertEqual(m._everything_still_wanted(), {"Pig": 1755})

    def test_nothing_aboard_yet_means_no_cap(self):
        m = _runner({"Pig": 1755, "Raisin": 1755}, {})
        with _with_recipe(RECIPE):
            self.assertEqual(m._everything_still_wanted(), {"Pig": 1755, "Raisin": 1755})


if __name__ == "__main__":
    unittest.main()
