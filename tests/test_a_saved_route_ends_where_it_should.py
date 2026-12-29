"""A saved route is sailed only when it ends where the leg goes (live 2026-12-29).

'Sailing Route 4', kept for Qashqai Village, had been changed in the game to end at Ohlone. The bot
chose it by name and crossed the Pacific. Its panel named Ohlone before anything was committed."""
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from brain.activities import route_planner as planner
from brain.activities.world_map import ChooseDestination, WorldMapActivity
from brain.activities.route_planner import PlanRoute
from brain.dispatcher import BLOCKED, FINISHED, UNREAD, ActivityResult
from brain.route_runner import RouteRunner
from vision.region_detectors.route_planner import route_end


def _panel(end, *more):
    """The labels of the panel, where OmniParser put them on the real screens."""
    return [NS(label=t, cx=x, cy=y) for t, x, y in
            ((end, 1116, 929), ("None", 1363, 929), ("Go to", 1258, 1009), ("City", 1301, 1012), *more)]


def test_the_end_is_read_past_the_names_on_the_map():
    assert route_end(_panel("Hangzhou", ("Quan", 979, 905), ("icon", 1476, 930), ("5,874", 981, 932),
                            ("Amis", 1101, 1027))) == "Hangzhou"
    assert route_end([NS(label="None", cx=1363, cy=929)]) == ""


@pytest.mark.parametrize("end, status, committed", [
    ("Qashqai Village", FINISHED, True), ("Ohlone", BLOCKED, False), ("icon", UNREAD, False)])
def test_only_the_right_route_is_committed(end, status, committed):
    activity = WorldMapActivity()
    commit = mock.Mock(return_value=True)
    with mock.patch.object(activity, "_commit_departure", commit), \
            mock.patch.object(activity, "_frame", return_value=None), \
            mock.patch("vision.omniparser.parse_fast_cached", return_value=_panel(end)):
        result = activity._on_panel(ChooseDestination("Sailing Route 4", "route", "Qashqai Village"))
    assert result.status == status
    assert commit.called is committed


def test_a_route_that_ends_elsewhere_is_forgotten_and_the_way_planned_again(tmp_path, monkeypatch):
    monkeypatch.setattr(planner, "_BOT_ROUTES", tmp_path / "routes.json")
    planner.keep_route("Hangzhou", "Qashqai Village", "Sailing Route 4")
    planner.keep_route("Doha", "Edinburgh", "Sailing Route 3")
    runner = RouteRunner(to="Qashqai Village", keep=True, canals=False)
    here = NS(state="port_overworld", port="Hangzhou")
    goal = runner.next_goal(None, here)
    assert (goal.where, goal.ends_at) == ("Sailing Route 4", "Qashqai Village")

    goal = runner.next_goal(ActivityResult(BLOCKED, {"where": goal.where, "ends_at": "Ohlone"}), here)
    assert isinstance(goal, PlanRoute) and goal.origin == "Hangzhou"
    assert planner.bot_routes() == ["Sailing Route 3"]             # and so it is never deleted either
    assert list(planner.kept_routes().values()) == ["Sailing Route 3"]
