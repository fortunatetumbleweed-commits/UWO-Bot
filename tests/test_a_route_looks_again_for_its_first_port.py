"""The port a route starts from is looked for more than once. Live 2026-12-29 at Doha the one look
came while the city was still loading, the daily news came up next, and the leg was given up."""
import unittest
from types import SimpleNamespace

from brain.activities.sea import ArriveAshore
from brain.dispatcher import FINISHED
from brain.route_runner import _WHERE_LOOKS, FAILED, RouteRunner

_LOOKED = SimpleNamespace(status=FINISHED, observed={"port": None}, detail="")


def _seen(state="port_overworld", port=None):
    return SimpleNamespace(state=state, port=port)


class TestTheFirstPortIsLookedForAgain(unittest.TestCase):

    def test_the_name_read_after_two_blank_looks_starts_the_route(self):
        runner = RouteRunner("Edinburgh", canals=False)
        self.assertIsInstance(runner.next_goal(None, _seen()), ArriveAshore)
        self.assertIsInstance(runner.next_goal(_LOOKED, _seen("transient")), ArriveAshore)
        goal = runner.next_goal(_LOOKED, _seen(port="Doha"))
        self.assertNotIsInstance(goal, ArriveAshore)
        self.assertNotEqual(runner.status, FAILED)

    def test_it_does_not_look_for_ever(self):
        runner = RouteRunner("Edinburgh", canals=False)
        looks = 0
        while runner.next_goal(_LOOKED if looks else None, _seen()) is not None:
            looks += 1
            self.assertLess(looks, 30)
        self.assertEqual(looks, _WHERE_LOOKS)
        self.assertEqual(runner.status, FAILED)


if __name__ == "__main__":
    unittest.main()
