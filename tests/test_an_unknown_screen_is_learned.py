"""A screen nobody taught the bot is asked about once, acted on, and kept only if that worked.

Live 2026-12-15: an investment run ended on a store offer. The dispatcher had the popup in its
hands, no rule covered it, and "a confirmation dialog nobody will answer" was the end of the run.
"""
import json
import types

import pytest
from PIL import Image

from brain import unknown_screens as u
from brain.dispatcher import ActivityResult, Dispatcher, WORKING
from vision.omniparser import DetectedElement

OFFER = [("Sweet Shipbuilding Pack", 1200, 215),
         ("This item may be shown again in the same", 1498, 445),
         ("Even if not purchased, it may be displayed", 1498, 500),
         ("Time left", 903, 760), ("23.59.58", 1000, 760), ("Purchase", 1200, 873)]
PORT = [("Edinburgh", 2000, 60), ("Market", 2100, 500), ("Harbor", 2100, 580)]


def _el(label, cx, cy, kind="icon", w=80, h=80):
    return DetectedElement(x1=cx - w // 2, y1=cy - h // 2, x2=cx + w // 2, y2=cy + h // 2,
                           label=label, confidence=0.9, element_type=kind)


CONTROLS = [_el("Purchase", 1200, 873, "button", 300), _el("icon", 1763, 215)]


def _answer(**kw):
    return {"name": "Limited Pack Offer", "what_it_is": "a store offer", "belongs_to_work": False,
            "signature": ["L1", "L2", "L3"], "action": "tap_control", "control_id": "C1",
            "control": "the close X", "why": "it spends nothing", **kw}


class _World:
    """The phone, as lines of text. `up` is whether the popup is showing."""

    def __init__(self, *answers, closes=True):
        self.lines, self.asked, self.taps = list(OFFER), [], []
        self._answers, self._closes = list(answers), closes
        self.handler = u.UnknownScreens(ask_fn=self._ask, read_lines=lambda _f: self.lines,
                                        read_controls=lambda _f: CONTROLS)

    def _ask(self, _frame, prompt):
        self.asked.append(prompt)
        return self._answers.pop(0) if self._answers else None

    def tap(self, x, y, *_a, **_k):
        self.taps.append((x, y))
        if self._closes:
            self.lines = list(PORT)

    def state(self, name="unknown"):
        return types.SimpleNamespace(frame=Image.new("RGB", (2400, 1080)), state=name)


@pytest.fixture
def world(monkeypatch):
    def make(*answers, **kw):
        w = _World(*answers, **kw)
        monkeypatch.setattr("actions.adb_actions.tap", w.tap)
        monkeypatch.setattr("actions.ui.settle", lambda *a, **k: None)
        return w
    return make


def _lessons():
    return sorted(p.name for p in u.LESSONS_DIR.glob("*.json"))


def test_it_is_asked_once_and_known_the_next_time(world):
    w = world(_answer())
    assert w.handler.ask(w.state(), "the leg to Edinburgh", "no rule covers it")
    assert w.taps == [(1763, 215)]
    assert "the leg to Edinburgh" in w.asked[0], "Claude is told what the bot was doing"
    assert _lessons() == [], "nothing is kept until the next look says it worked"
    assert w.handler.known(w.state("port_overworld"), "") is None
    assert _lessons() == ["limited_pack_offer.json"]

    again = world()                                     # another run, another offer, no Claude
    again.lines = [("Winter Sailor Pack", 1200, 215)] + OFFER[1:]
    assert again.handler.known(again.state(), "")
    assert again.taps == [(1763, 215)] and again.asked == []


def test_a_screen_that_is_gone_into_nowhere_teaches_nothing(world):
    """The launcher after a crash does not show the popup either."""
    w = world(_answer())
    w.handler.ask(w.state(), "", "")
    w.handler.known(w.state("unknown"), "")
    assert _lessons() == []


def test_the_control_is_found_from_its_own_lines_wherever_the_card_is(world):
    w = world(_answer())
    w.handler.ask(w.state(), "", "")
    w.handler.known(w.state("port_overworld"), "")
    lesson = u.load_lessons()[0]
    moved = [(t, x + 110, y - 30) for t, x, y in OFFER]
    there = u.find_control(lesson, moved, [_el("Purchase", 1310, 843, "button", 300),
                                           _el("icon", 1873, 185)])
    assert (there.cx, there.cy) == (1873, 185)
    assert u.find_control(lesson, moved, [_el("icon", 1763, 500)]) is None


def test_a_line_hidden_by_a_passer_by_does_not_hide_the_screen(world):
    w = world(_answer())
    w.handler.ask(w.state(), "", "")
    w.handler.known(w.state("port_overworld"), "")
    lesson = u.load_lessons()[0]
    assert u.matches(lesson, [line for line in OFFER if line[0] != "Time left"])
    assert not u.matches(lesson, PORT + [("Time left", 5, 5)])


@pytest.mark.parametrize("label", ["Purchase", "Confirm", "Receive", "Use 50 Blue Gems",
                                   "Exit Game"])
def test_it_never_presses_what_spends_or_commits(world, label):
    w = world(_answer(control_id="C0"))
    w.handler.read_controls = lambda _f: [_el(label, 1200, 873, "button", 300)]
    assert w.handler.ask(w.state(), "", "") is None
    assert w.taps == []


def test_a_gold_button_is_refused_even_when_its_label_was_not_read(world):
    w = world(_answer(control_id="C0"))
    w.handler.read_controls = lambda _f: [_el("icon", 1200, 873, "button", 300)]
    state = w.state()
    state.frame.paste((240, 190, 60), (1000, 800, 1400, 940))
    assert w.handler.ask(state, "", "") is None
    assert w.taps == []


@pytest.mark.parametrize("answer", [
    _answer(belongs_to_work=True), _answer(action="leave_alone"),
    _answer(control_id="C99"), _answer(signature=["L1"]), None])
def test_an_answer_that_cannot_be_used_is_reported_not_acted_on(world, answer):
    w = world(answer)
    assert w.handler.ask(w.state(), "", "") is None
    assert w.taps == []


def test_a_wrong_answer_is_retried_once_then_another_is_asked_for_then_it_stops(world):
    w = world(_answer(), _answer(action="tap_outside", control_id="", control="beside it"),
              _answer(action="wait", control_id="", control="it passes"), closes=False)
    assert w.handler.ask(w.state(), "", "first")
    steps = 0
    while w.handler.known(w.state(), ""):
        steps += 1
        assert steps < 10, "this must end"
    assert len(w.asked) == 3
    assert "did NOT clear" in w.asked[1] and "the close X" in w.asked[1]
    assert _lessons() == []


# ── in the dispatcher ────────────────────────────────────────────────────────

def test_the_run_carries_on_with_the_same_order(world):
    """The popup costs steps, never the order."""
    w = world(_answer())
    worked = []

    class _Port:
        name = "port"

        def work(self, goal, state):
            worked.append(goal)
            return ActivityResult(WORKING, {}, detail="")

    card = types.SimpleNamespace(kind=lambda: "confirmation", safe_exit=lambda: None, buttons=[],
                                 close_button=None, actions={}, title="", body="",
                                 bbox=(800, 200, 1800, 950), elements=[])
    d = Dispatcher(perceive=lambda: w.state("port_overworld"), activities={"port_overworld": _Port()},
                   next_goal=lambda r, s: "arrive at Edinburgh", to_intent=lambda g, s: None,
                   dispatch=lambda i: None, unknown=w.handler,
                   dialog=lambda _f: card if w.lines[0][0] == OFFER[0][0] else None)
    d._offer_dialog = lambda activity, dialog, state: d._at_an_unknown_screen("ask", state, "why")
    first = d.step()
    assert "limited_pack_offer" in first["did"] and worked == []
    d.step()
    assert worked == ["arrive at Edinburgh"]
    assert _lessons() == ["limited_pack_offer.json"]


class _Bureau:
    """Opens the dialog and, when the dialog is its own, finishes the work in it."""
    name, SERVES, GOALS = "bureau", ("sub_menu",), (str,)

    def __init__(self, owns=True):
        self.owns, self.answered = owns, 0

    def work(self, _goal, _state):
        return ActivityResult(WORKING, {"did": "opened the dialog"})

    def on_dialog(self, _dialog, _goal):
        if not self.owns:
            return None
        self.answered += 1
        return ActivityResult(WORKING, {"did": "set the amount"})


def _at_the_bureau(w, bureau, goal, screens):
    """The dispatcher over `screens`, with the offer's card up for as long as it is not closed."""
    screens = iter(screens)
    dialog = types.SimpleNamespace(actions=[], close_button=None, kind=lambda: "unknown",
                                   title_bar=None, body_text=[], anchors_fired=("close",))
    d = Dispatcher(perceive=lambda: w.state(next(screens)), next_goal=lambda r, s: goal,
                   to_intent=lambda g, s: None, dispatch=lambda i: None, unknown=w.handler,
                   activities={"sub_menu": bureau})
    d._dialog_on = lambda _s: dialog if w.lines == OFFER else None
    d._screen_signature = lambda _s: "x"
    d._dialog_signature = lambda _d: "offer"
    d.goal = goal
    return d


def _learn_it(world):
    w = world(_answer())
    w.handler.ask(w.state(), "", "")
    w.handler.known(w.state("port_overworld"), "")
    assert _lessons() == ["limited_pack_offer.json"]


@pytest.mark.parametrize("screens", [["sub_menu"] * 9, ["sub_menu"] + ["unknown"] * 8])
def test_a_lesson_never_closes_the_activitys_own_window(world, screens):
    """Calvi, 2026-12-16: an invest dialog left open was learned as a popup to close, and the
    Bureau's own dialog was then closed three times. Named or not, the screen behind is its own."""
    _learn_it(world)
    w, bureau = world(), _Bureau()
    w.lines = list(PORT)
    d = _at_the_bureau(w, bureau, "invest", screens)
    d.step()                                          # the work that opens the dialog
    w.lines = list(OFFER)
    d._fresh = None
    d.step()
    assert bureau.answered == 1 and w.taps == []


def test_a_window_the_activity_refuses_is_still_closed_by_its_lesson(world):
    _learn_it(world)
    w, bureau = world(), _Bureau(owns=False)
    d = _at_the_bureau(w, bureau, "invest", ["sub_menu"] * 9)
    d.step()
    assert w.taps == [(1763, 215)]


def test_a_window_left_open_with_no_order_in_hand_is_closed(world):
    _learn_it(world)
    w = world()
    _at_the_bureau(w, _Bureau(), None, ["sub_menu"] * 9).step()
    assert w.taps == [(1763, 215)]


def test_a_screen_nobody_can_name_is_asked_about_on_the_second_look(world):
    """One unnamed look is usually the game redrawing."""
    w = world(_answer())
    d = Dispatcher(perceive=lambda: w.state(), activities={}, next_goal=lambda r, s: "g",
                   to_intent=lambda g, s: None, dispatch=lambda i: None, unknown=w.handler,
                   dialog=lambda _f: None)
    d.step()
    assert w.asked == []
    d.step()
    assert len(w.asked) == 1 and w.taps == [(1763, 215)]


def test_production_wires_it_in_and_perceive_then_keeps_out():
    from unittest import mock

    from brain import perceive, run_goal
    assert isinstance(run_goal._build_dispatcher(None, None, {}, None)._unknown, u.UnknownScreens)
    seen = []
    with mock.patch.object(perceive, "perceive",
                           side_effect=lambda: seen.append(perceive._THE_CALLER_HANDLES_UNKNOWNS)
                           or (_ for _ in ()).throw(RuntimeError)):
        with pytest.raises(RuntimeError):
            run_goal._refined_state()
    assert seen == [True] and perceive._THE_CALLER_HANDLES_UNKNOWNS is False
