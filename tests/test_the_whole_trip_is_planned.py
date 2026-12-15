"""User, 2026-12-14: "Narvik is nearest, but the bot needs to buy Myrrh, that is close to Antalya,
so go to Antalya for mutton will save the overall sailing time".
"""
import unittest
from types import SimpleNamespace

from brain.gathering_solver import plan_gathering
from brain.mission_runner import MissionRunner
from brain.sea_distance import port_position, sailing_days, village_position

SOURCES = {"Mutton": ["Antalya", "Hormuz", "Jeddah", "Narvik", "Reykjavík"],
           "Almond": ["Lisboa", "Málaga", "Palma", "Valencia"],
           "Myrrh": ["Alexandria", "Benghazi"]}
COORDS = {p: port_position(p) for ports in SOURCES.values() for p in ports}


def _trip(start):
    return plan_gathering(list(SOURCES), SOURCES, COORDS, port_position(start),
                          end=village_position("Berber Village"), days_fn=sailing_days).route


class ArganOil(unittest.TestCase):

    def test_mutton_comes_from_antalya(self):
        for start in ("Kokkola", "Bergen", "London"):
            self.assertIn("Antalya", _trip(start), start)

    def test_but_from_narvik_when_the_fleet_is_already_there(self):
        self.assertEqual(_trip("Narvik")[0], "Narvik")

    def test_the_runner_keeps_to_the_trip(self):
        """From Palma, Málaga is nearer but it is next to the village: Antalya comes first."""
        legs = [SimpleNamespace(id=f"gather:{p}", kind="gather", location=p)
                for p in ("Málaga", "Antalya")]
        here = port_position("Palma")
        runner = MissionRunner(subtasks=legs, coords=COORDS, good="Argan Oil",
                               village="Berber Village", days_fn=sailing_days)
        nearest = min(legs, key=lambda t: runner._distance(here, t.location))
        self.assertEqual(nearest.location, "Málaga")
        self.assertEqual(runner._first_of_the_trip(here, legs).location, "Antalya")


if __name__ == "__main__":
    unittest.main()
