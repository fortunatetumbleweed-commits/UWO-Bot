"""Three shelves bought are not the same step three times. The stuck check compares what each step
reports, so a step that leaves out how far the work has got looks like the one before it.

Live 2026-12-18 and 19 Claude was asked about purchases, sales, trims and a barter that were all
going well. Once its answer was "Load All" on the Sell page, which puts the kept goods up too, and it
was saved as a lesson."""
import types
from unittest import mock

from PIL import Image

from brain import run_goal, stuck
from brain.activities.market import MarketActivity
from brain.dispatcher import WORKING, ActivityResult
from brain.market_ledger import MarketLedger
from brain.market_state import MarketState
from brain.unknown_screens import UnknownScreens, _may_tap

FRAME = Image.new("RGB", (2400, 1080))


def _asked_about(observed: list) -> int:
    """How often Claude is asked, over steps that report these."""
    asked = []
    watch = stuck.StuckWatch(ask_fn=lambda *a: asked.append(a), hands=UnknownScreens(
        read_lines=lambda _f: [], read_controls=lambda _f: []))
    with mock.patch("brain.perceive._the_game_has_gone_and_was_relaunched", return_value=False):
        for seen in observed:
            result = ActivityResult(WORKING, seen)
            d = types.SimpleNamespace(acted_on=(None, "market", FRAME), goal="g", last=result,
                                      forget_what_is_in_flight=lambda: None)
            record = {"state": "market", "goal": "g", "intent": None, "result": result}
            watch.note(record, run_goal._what_this_step_amounted_to(record, d, "under-way"), d)
    return len(asked)


def _answer_a_dialog(state) -> dict:
    act = MarketActivity(context_fn=lambda _f: "other", capture_fn=lambda: FRAME,
                         tap_fn=lambda *a: None, omni_fn=lambda _f: [])
    act._state, act._goal_orders = state, {"Diamond": 408}
    with mock.patch("brain.commit_actions.tap_one_positive", return_value=True):
        return act._on_our_dialog(types.SimpleNamespace(), "Cape Town").observed


def test_each_shelf_bought_is_a_new_step():
    state, steps = MarketState(ledger=MarketLedger()), []
    for _ in range(3):
        steps.append(_answer_a_dialog(state))
        state.ledger.pending["diamond"] = state.ledger.pending.get("diamond", 0) + 151
        state.ledger.session["diamond"] = state.ledger.pending["diamond"]
    assert _asked_about(steps) == 0


def test_the_result_card_of_each_purchase_is_a_new_step():
    """Live 2026-12-29, Soda Island: 119, 119 and 74 Diamond, and Claude was asked what was wrong."""
    act = MarketActivity(context_fn=lambda _f: "other", capture_fn=lambda: FRAME,
                         tap_fn=lambda *a: None, omni_fn=lambda _f: [])
    act._state, act._goal_orders = MarketState(ledger=MarketLedger()), {"Diamond": 312}
    act._read_result_goods = lambda: []
    steps = []
    with mock.patch("brain.commit_actions.tap_one_positive", return_value=True):
        for units in (119, 119, 74):
            act._state.purchase_in_flight = ("Diamond", units)
            steps.append(act._on_result(types.SimpleNamespace(), "Soda Island").observed)
    assert [s["bought_total"] for s in steps] == [119, 238, 312]
    assert _asked_about(steps) == 0


def test_a_card_that_will_not_go_away_is_still_asked_about():
    state = MarketState(ledger=MarketLedger())
    assert _asked_about([_answer_a_dialog(state) for _ in range(3)]) == 1


def test_each_good_put_up_for_sale_is_a_new_step():
    state, steps = MarketState(), []
    for good in ("Copper Plate", "Diamond", "Sugar"):
        state.sold_pending.append(good)
        steps.append(_answer_a_dialog(state))
    assert _asked_about(steps) == 0


def test_the_trim_names_what_it_loaded():
    from brain.activities import market_trim
    said = []
    for good, spare in (("Copper Plate", 18), ("Diamond", 87), ("Sugar", 163)):
        state = MarketState()
        state.trim_good, state.trim_excess = good, spare
        with mock.patch("actions.sail_actions._find_button", return_value=(1, 1)):
            out = market_trim.on_keypad(state, None, frame=FRAME, capture_fn=lambda: FRAME,
                                        tap_fn=lambda *a: None, omni_fn=lambda _f: [],
                                        type_qty_fn=lambda *a, **k: True)
        said.append({"did": out["why"]})
    assert said[1]["did"] == "loaded 87 Diamond into the basket"
    assert _asked_about(said) == 0


def test_rounds_that_overflow_the_hold_use_up_the_day():
    """Tucano: three rounds filled the hold, so none was counted, and each had one fewer left."""
    step = {"rounds_committed": 3, "did": "committed, awaiting the panel"}
    assert _asked_about([{**step, "rounds_left": n} for n in (2, 1, 0)]) == 0
    assert _asked_about([{**step, "rounds_left": 2}] * 3) == 1


def test_load_all_is_never_tapped_on_claudes_word():
    button = types.SimpleNamespace(label="Load All", x1=1600, y1=980, x2=1760, y2=1040,
                                   cx=1680, cy=1010)
    with mock.patch("brain.commit_actions.has_positive_background", return_value=False):
        assert not _may_tap(button, FRAME)
