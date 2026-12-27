"""User, 2026-12-26: "if it has just bought it at the port, like this time the bot had bought copper plate
at Venice, so it is available at the port, the bot can just refresh"."""
import types
import unittest

from brain.activities.market_buy import _MAX_MISSING_REFRESHES
from tests.test_a_scarce_season_is_recorded_and_respected import Tile, _run, _state

_OTHER = [Tile("Pig", 400)]


def _after_buying():
    st = _state()
    st.bought_here.add("raisin")
    return st


class AMissingGoodIsAnEmptyShelf(unittest.TestCase):
    def test_it_refreshes(self):
        self.assertEqual(_run(_after_buying(), _OTHER)["do"], "refreshed")

    def test_the_gems_are_bounded(self):
        st = _after_buying()
        done = [_run(st, _OTHER)["do"] for _ in range(6)]
        self.assertEqual(done.count("refreshed"), _MAX_MISSING_REFRESHES)
        self.assertEqual(done[-1], "finished")

    def test_never_with_red_gems(self):
        red = types.SimpleNamespace(cx=1, cy=1, timer="", currency="red_gem")
        self.assertEqual(_run(_after_buying(), _OTHER, refresh=red)["do"], "finished")

    def test_a_good_not_bought_on_this_visit_is_still_another_ports(self):
        self.assertEqual(_run(_state(), _OTHER)["do"], "finished")

    def test_a_good_already_met_costs_nothing(self):
        st = _after_buying()
        st.ledger.seed({"raisin": 1755})
        self.assertEqual(_run(st, _OTHER)["do"], "finished")

    def test_the_result_card_records_it(self):
        from unittest import mock
        from brain.activities.market import Hold, MarketActivity
        act = MarketActivity(capture_fn=lambda: object(), tap_fn=lambda *a: None, omni_fn=lambda _f: [])
        act._state = _state()
        act._state.purchase_in_flight = ("Copper Plate", 263)
        with mock.patch.object(act, "_read_result_goods", return_value=[]), \
             mock.patch("brain.commit_actions.tap_one_positive", return_value=True):
            act._on_result(Hold(orders={"Copper Plate": 287}), "Venice")
        self.assertIn("copper plate", act._state.bought_here)


if __name__ == "__main__":
    unittest.main()
