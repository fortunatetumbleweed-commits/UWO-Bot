"""Three goes at the same thing, then ask Claude — and keep the answer only if the goal is reached.

Live 2026-12-16: the bare map was read as an open port list, closing the "list" closed the map, and
an investment run opened it and closed it again until it ended. The loop here is that one, driven
through the real `run_task` and dispatcher.
"""
import types
from dataclasses import dataclass

import pytest
from PIL import Image

from brain import run_goal, stuck
from brain.dispatcher import ActivityResult, FINISHED, UNREAD, UNRECOGNISED, WORKING
from brain.unknown_screens import UnknownScreens
from vision.omniparser import DetectedElement

FRAME = Image.new("RGB", (64, 32))
LINES = [("World Map", 330, 50), ("My Location", 250, 1010), ("Invest", 450, 1010)]
CONTROLS = [DetectedElement(x1=140, y1=10, x2=200, y2=80, label="icon", confidence=0.9,
                            element_type="icon")]


@dataclass(frozen=True)
class _Goal:
    what: str = "find a low port"
    reached_by = "tapping a low number"

    def __str__(self):
        return self.what


class _Map:
    """Takes the bare map for a list for as long as nobody puts it right."""
    name, SERVES, GOALS = "world_map", ("world_map",), (_Goal,)
    READINGS = {"list": "a list is open", "map": "the bare map", "panel": "a panel is open"}

    def __init__(self, world):
        self.world, self.reading, self.read_as, self.did = world, None, {}, []

    def work(self, goal, state):
        self.reading = "list"
        seen = self.read_as.get(self.reading, self.reading)
        self.did.append(seen)
        if seen == "map" or self.world.fixed:
            return ActivityResult(FINISHED, {"port": "Tripoli"})
        self.world.on = "port_overworld"
        return ActivityResult(WORKING, {"did": "closed the list over the map"})


class _World:
    def __init__(self):
        self.on, self.fixed, self.looks = "port_overworld", False, 0

    def perceive(self):
        self.looks += 1
        return types.SimpleNamespace(state=self.on, frame=FRAME, port="Benghazi", location=None)

    def dispatch(self, intent):
        self.on = "world_map"
        return {}


class _Runner:
    status = "under-way"

    def __init__(self):
        self.result = None

    def next_goal(self, result, _state):
        if getattr(result, "status", None) == FINISHED:
            self.result = result
            return None
        return _Goal()


def _answer(**kw):
    return {"name": "Map read as a list", "what_it_is": "the map has no list on it", "picture": 1,
            "action": "read_as", "reading": "map", "control_id": "", "control": "",
            "signature": ["L0", "L1"], "why": "no search box", **kw}


@pytest.fixture
def go(monkeypatch):
    def run(*answers, activity=_Map):
        world, asked, answers = _World(), [], list(answers)

        def ask(frames, prompt):
            asked.append(prompt)
            return answers.pop(0) if answers else None

        hands = UnknownScreens(read_lines=lambda _f: LINES, read_controls=lambda _f: CONTROLS)
        monkeypatch.setattr(stuck, "StuckWatch", _with(stuck.StuckWatch, ask, hands))
        monkeypatch.setattr(run_goal, "dispatch", world.dispatch)
        monkeypatch.setattr(run_goal, "to_intent", lambda _g, s: None if s.state == "world_map"
                            else types.SimpleNamespace(name="OPEN_WORLD_MAP"))
        monkeypatch.setattr("brain.dispatcher.Dispatcher._afforded_here", lambda _s, i, *_a: i)
        monkeypatch.setattr("brain.dispatcher.Dispatcher._dialog_on", lambda *_a: None)
        monkeypatch.setattr("brain.dispatcher.Dispatcher._port_has_finished_drawing",
                            lambda _s: True)
        monkeypatch.setattr("brain.unexpected_dialog.clear_blockers", lambda _f: {})
        monkeypatch.setattr("brain.perceive._the_game_has_gone_and_was_relaunched", lambda: False)
        monkeypatch.setattr("actions.adb_actions.tap", lambda *a, **k: world.__setattr__(
            "fixed", True))
        runner, activity = _Runner(), activity(world)
        run_goal.run_task(runner, perceive=world.perceive, activities={"world_map": activity},
                          max_ticks=80)
        return types.SimpleNamespace(runner=runner, asked=asked, world=world, map=activity)
    real = stuck.StuckWatch

    def _with(_cls, ask, hands):
        return lambda: real(ask_fn=ask, hands=hands)
    return run


def _lessons():
    return sorted(p.name for p in stuck.LESSONS_DIR.glob("*.json"))


def test_it_is_asked_after_three_goes_put_right_and_learned(go):
    w = go(_answer())
    assert len(w.asked) == 1
    assert w.runner.result.observed["port"] == "Tripoli", "the run went on to reach its goal"
    assert w.map.read_as == {}, "a corrected reading is for this goal only"
    assert _lessons() == ["map_read_as_a_list.json"]

    again = go()                                       # another run: nobody is asked
    assert again.asked == []
    assert again.runner.result is not None
    assert again.world.looks < w.world.looks, "and it is used on the first repeat"
    assert stuck.load_lessons()[0]["worked"] == 2


class _NeedsTheSellTab(_Map):
    """Says what it needs first, as the market does when the Sell tab will not open."""

    def work(self, goal, state):
        result = super().work(goal, state)
        if result.status != WORKING:
            return result
        return ActivityResult(WORKING, {**result.observed, "needs": "to see the cargo: tap Sell"})


def test_claude_is_told_what_the_screen_needs_first(go):
    """Live 2026-12-18, Las Palmas: told only "buy Sugar", Claude called the Sell tab a means to
    skip. The step the activity needs, and that it is no means to skip, go into the question."""
    prompt = go(_answer(), activity=_NeedsTheSellTab).asked[0]
    assert "WHAT IT NEEDS FIRST" in prompt and "to see the cargo: tap Sell" in prompt


def test_claude_sees_every_screen_of_the_circle_and_what_was_done_there(go):
    """Shown the port alone, it blamed a harmless card on the port, three times over."""
    prompt = go(_answer()).asked[0]
    assert "PICTURE 1" in prompt and "PICTURE 2" in prompt
    assert "read it as 'list'" in prompt and "closed the list over the map" in prompt
    assert "map: the bare map" in prompt


def test_a_control_can_be_tapped_instead(go):
    w = go(_answer(action="tap_control", reading="", control_id="C0", control="the X"))
    assert w.runner.result is not None and w.world.fixed
    assert _lessons() == ["map_read_as_a_list.json"]


def test_an_answer_that_does_not_help_is_not_kept_and_it_ends(go):
    w = go(_answer(reading="panel"), _answer(reading="panel"), _answer(reading="panel"))
    assert w.runner.result is None
    assert len(w.asked) == 3, "three answers, then the run stops"
    assert "did NOT help: read list as panel" in w.asked[1]
    assert _lessons() == []


@pytest.mark.parametrize("answer", [None, _answer(action="leave_alone"), _answer(reading="list"),
                                    _answer(reading="nonsense"), _answer(picture=9)])
def test_an_answer_that_cannot_be_used_leaves_it_as_it_was(go, answer):
    w = go(answer)
    assert w.runner.result is None and w.map.read_as == {} and _lessons() == []


def test_claude_is_told_of_the_popups_closed_in_between():
    """Calvi, 2026-12-16: told only that it opened the dialog three times, Claude blamed the button.
    The bot was closing that dialog itself, as a popup it had learned."""
    asked = []
    watch = stuck.StuckWatch(ask_fn=lambda _f, prompt: asked.append(prompt), hands=UnknownScreens(
        read_lines=lambda _f: [], read_controls=lambda _f: []))
    d = types.SimpleNamespace(acted_on=(None, "sub_menu", FRAME), goal=None, last=None,
                              forget_what_is_in_flight=lambda: None)
    for _ in range(3):
        _note(watch, d, ActivityResult(WORKING, {"did": "opened the dialog"}), state="sub_menu")
        watch.note({"state": "unknown screen", "goal": "g", "did": "closed the investment popup"},
                   ("unknown screen", "g", None, "under-way", None, ()), d)
    assert len(asked) == 1 and asked[0].count("closed the investment popup") == 2


def _note(watch, d, result, state="port_overworld", goal="g"):
    d.goal, d.last = goal, result
    record = {"state": state, "goal": goal, "intent": None, "result": result}
    return watch.note(record, run_goal._what_this_step_amounted_to(record, d, "under-way"), d)


def test_work_that_is_moving_is_never_asked_about():
    asked = []
    watch = stuck.StuckWatch(ask_fn=lambda *a: asked.append(a), hands=UnknownScreens(
        read_lines=lambda _f: [], read_controls=lambda _f: []))
    d = types.SimpleNamespace(acted_on=(None, "sea", FRAME), goal=None, last=None,
                              forget_what_is_in_flight=lambda: None)
    for n in range(12):
        _note(watch, d, ActivityResult(WORKING, {"did": "committed a round", "rounds": n}))
        _note(watch, d, ActivityResult(UNRECOGNISED, {"gesture": "tap"}))   # a notice, each time
    for port in "abcdef":
        _note(watch, d, ActivityResult(WORKING, {"did": "centred the map"}), goal=port)
    assert asked == []


def test_looking_again_at_the_same_screen_counts_as_the_same_step():
    """Málaga, 2026-12-16: 'look again 1/4, 2/4, 3/4' were three different steps, so nobody asked."""
    asked = []
    watch = stuck.StuckWatch(ask_fn=lambda _f, prompt: asked.append(prompt), hands=UnknownScreens(
        read_lines=lambda _f: [], read_controls=lambda _f: []))
    d = types.SimpleNamespace(acted_on=(None, "world_map", FRAME), goal=None, last=None,
                              forget_what_is_in_flight=lambda: None)
    for look in (1, 2, 3):
        _note(watch, d, ActivityResult(UNREAD, {"tab": "port", "unread_looks": look}),
              state="world_map")
    assert len(asked) == 1


# ── the goal is what is asked about, and what decides (user, 2026-12-16) ────────────────────

class _Insists:
    """Will not work without its tab, though the goal does not need it."""
    name, SERVES, GOALS, go_on = "world_map", ("world_map",), (_Goal,), False

    def __init__(self, world):
        self.world = world

    def work(self, goal, state):
        if self.go_on:
            return ActivityResult(FINISHED, {"port": "Casablanca"})
        self.world.on = "port_overworld"
        return ActivityResult(WORKING, {"did": "could not select the tab"})


def test_claude_is_asked_about_the_goal_and_can_say_go_on(go):
    w = go(_answer(action="go_on", reading=""), activity=_Insists)
    assert "ITS GOAL, which decides everything: find a low port" in w.asked[0]
    assert "It is reached by tapping a low number." in w.asked[0]
    assert "GO_ON may be answered" in w.asked[0]
    assert w.runner.result.observed["port"] == "Casablanca"
    assert w.map.go_on is False, "only for this goal"
    assert go(activity=_Insists).asked == [], "and it is learned"


class _Covered(_Insists):
    """What it is after is behind something until the map is moved."""
    MOVES, moved = {"nudge": "drag the map a little"}, False

    def move(self, name, frame):
        self.moved = self.go_on = name == "nudge"


def test_the_map_itself_can_be_moved(go):
    w = go(_answer(action="nudge", reading=""), activity=_Covered)
    assert "nudge: drag the map a little" in w.asked[0]
    assert w.map.moved and w.runner.result.observed["port"] == "Casablanca"
    assert go(_answer(action="zoom_in", reading=""), activity=_Covered).asked == [], "learned"


def test_a_move_the_screen_does_not_offer_is_refused(go):
    assert go(_answer(action="zoom_in", reading=""), activity=_Covered).runner.result is None


def test_go_on_is_refused_where_nothing_listens_to_it(go):
    w = go(_answer(action="go_on", reading=""))
    assert w.runner.result is None and not hasattr(w.map, "go_on")


def test_every_errand_on_the_world_map_says_what_reaches_it():
    from brain.activities import world_map as wm
    from brain.activities.route_planner import PlanRoute
    for goal in (wm.ChooseDestination("San Village", "village"), wm.ChooseDestination("Faro"),
                 wm.ChooseDestination("Sans to London", "route"), wm.RemoteCheck("San Village"),
                 wm.ReadEventSchedule(), wm.CheckForBoom(), wm.ReadBoomOffer("Valhomas"), wm.ReadCargoPrices("Korf"),
                 wm.MoveViaLocationInfo("Bremen"), wm.FindLowPort(),
                 PlanRoute("Nagasaki")):
        assert goal.reached_by, goal
    assert {type(g) for g in (wm.ChooseDestination(""), wm.RemoteCheck(""), wm.ReadEventSchedule(),
                              wm.CheckForBoom(), wm.ReadBoomOffer(""), wm.ReadCargoPrices(""),
                              wm.MoveViaLocationInfo(""), wm.FindLowPort(),
                              PlanRoute(""))} \
        == set(wm.WorldMapActivity.GOALS)
