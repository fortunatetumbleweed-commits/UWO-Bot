"""Investing is a goal, so nothing that gets in the way can change it or stop it.

User, 2026-12-12: "Investment is the same, it is a goal, so if something interrupts it, that is
fine, the goal does not change, and the bot knows it needs to be done in the Bureau ... even a
wrong tap that got it into a wrong building should still not prevent it going back to the goal.
A subloop can get stuck, but the dispatcher will not."

`_Port` is a pretend port. Everything that DECIDES is real — the dispatcher, the routing, the
Bureau activity, the leg's rules, the judge — and only the pixels are pretended: each reader
answers from the world as it was when the frame was taken.
"""
from __future__ import annotations

import contextlib
import copy
import types
import unittest
from unittest.mock import patch

import run_invest
from brain.activities import bureau
from brain.activities.bureau import BureauActivity, Invest
from brain.dispatcher import BLOCKED, FINISHED, UNREAD, ActivityResult
from brain.intents import to_intent
from brain.investment import DUCAT_RESERVE, SUCCESS
from brain.run_goal import default_activities, run_goal
from vision.region_detectors.invest_dialog import InvestDialog, InvestRow

RICH = 202_802_287_544
BRONZE = "Bronze Exploration Sponsorship Letter"
REGULAR = "Regular Investment"


def _at(where):
    return types.SimpleNamespace(state=where, port="Jolo", frame=None)


class _Port:
    """Jolo on 2026-12-12: 1,000 points falling 7%, 768 bronze aboard, the purse below 10B
    only never — so 50 bronze is the whole payment, beside the 50,000 ducats (one point) the
    dialog opens with."""

    def __init__(self, where="port_overworld", points=1_000, drop=7, interrupt=None,
                 ducats=RICH):
        self.where, self.points, self.drop = where, points, drop
        self.bronze, self.rows, self.keypad = 768, None, None
        self.ducats = ducats
        self.paid = 0
        self.width, self.height, self.size = 2400, 1080, (2400, 1080)
        self.sent, self.acts = [], 0
        self.interrupt = interrupt or (lambda _n, _w: False)

    # ── what the bot does to it ──────────────────────────────────────────────
    def act(self, what, effect=lambda: None):
        """One touch. `interrupt(n, port)` may swallow it or drag the world elsewhere."""
        self.acts += 1
        self.sent.append(what)
        if not self.interrupt(self.acts, self):
            effect()
        return True

    def tap(self, el, **_):
        label = el.label
        effects = {
            "Invest (menu)": lambda: self.go("sub_menu:invest"),
            "Industry Invest": lambda: setattr(self, "rows", {"b": 0, "r": 50_000}),
            "Invest (commit)": self.pay,
            "close X": lambda: setattr(self, "rows", None),
        }
        if label in effects:
            return self.act(label, effects[label])
        if label.endswith("(min)"):
            return self.act(label, lambda: self.rows.update(r=0))
        return self.act(f"field {label}", lambda: setattr(self, "keypad", label))

    def type_amount(self, n):
        if self.keypad is None or self.rows is None:
            return False
        self.rows["b" if self.keypad.startswith("Bronze") else "r"] = n
        self.keypad = None
        return True

    def pay(self):
        gain = self.rows["b"] * 20 + self.rows["r"] // 50_000
        self.ducats -= self.rows["r"]
        self.paid += 1
        self.points, self.drop = self.points + gain, 5
        self.bronze -= self.rows["b"]
        self.rows = {"b": 0, "r": 50_000}

    def go(self, where):
        self.where, self.rows, self.keypad = where, None, None

    def dispatch(self, intent):
        to = {"EXIT_BUILDING": "port_overworld", "ENTER_BUILDING": "building:bureau"}
        return {"tapped": self.act(intent.name, lambda: self.go(to[intent.name]))}

    # ── what the bot reads off a frame of it ─────────────────────────────────
    def dialog(self):
        if self.rows is None:
            return InvestDialog()
        rows = {BRONZE: InvestRow(BRONZE, entered=self.rows["b"], available=self.bronze,
                                  field_box=(1, 1, 9, 9)),
                REGULAR: InvestRow(REGULAR, entered=self.rows["r"], available=10 ** 9,
                                   field_box=(1, 20, 9, 29))}
        gain = self.rows["b"] * 20 + self.rows["r"] // 50_000
        return InvestDialog(rows=rows, total_after=self.points + gain, gain=gain)


@contextlib.contextmanager
def _in(port):
    """The bot standing in `port`, with a fresh frame per look."""
    def perceive():
        frame = copy.copy(port)
        # A full-screen notice hides the dialog under it: the real one, frame_0017 of
        # trace_invest_2026-12-12T18-27-36, reads `transient` with no dialog detected.
        frame.rows = dict(port.rows) if port.rows and port.where != "transient" else None
        return types.SimpleNamespace(state=port.where, port="Jolo", frame=frame)

    def on_page(f):
        return f.where == "sub_menu:invest"

    overlay = lambda f, _e: types.SimpleNamespace(
        kind="modal" if f.rows else "none", bbox=(637, 83, 1763, 1001) if f.rows else None)
    def transient(self, _goal, _state):
        port.act("tapped the notice away", lambda: setattr(port, "where", port.behind))
        return ActivityResult(FINISHED, {"gesture": "tap"})

    fakes = [
        patch.object(bureau, "parse_fast_cached", side_effect=lambda f: [f]),
        patch.object(bureau, "detect_overlay", side_effect=overlay),
        patch.object(bureau, "_front_card", return_value=None),
        patch("actions.market_actions.detect_keypad_grid",
                  side_effect=lambda f, _e: {"enter": (1, 1)} if f.keypad else {}),
        patch("actions.market_actions.type_quantity_on_keypad",
                  side_effect=port.type_amount),
        patch.object(bureau, "read_point_goal", side_effect=lambda e: (
                (e[0].points, 500) if on_page(e[0]) and not e[0].rows else (None, None))),
        patch.object(bureau, "read_weekly_drop", side_effect=lambda e, _h: e[0].drop),
        patch.object(bureau, "read_invest_dialog",
                     side_effect=lambda e, frame: frame.dialog()),
        patch.object(bureau, "_ducats_seen", side_effect=lambda _e, f: f.ducats),
        patch.object(bureau, "_invest_menu_item", side_effect=lambda f, _e: (
                types.SimpleNamespace(label="Invest (menu)")
                if f.where == "building:bureau" else None)),
        patch.object(bureau, "_category_button", side_effect=lambda f, _e, n: (
                None, types.SimpleNamespace(label=f"{n} Invest"))),
        patch.object(bureau, "_min_button",
                     return_value=types.SimpleNamespace(label="(min)")),
        patch.object(bureau, "_gold_bands", return_value=[(1061, 933, 1339, 992)]),
        patch.object(bureau, "_close_dialog", side_effect=lambda *_a: port.tap(
                types.SimpleNamespace(label="close X"))),
        patch.object(bureau, "the_game_is_in_front", return_value=True),
        patch.object(bureau.ui, "tap_element", side_effect=port.tap),
        patch("brain.activities.transient.TransientActivity.work", transient),
        patch("brain.dispatcher.Dispatcher._dialog_on",
                  lambda _s, st: types.SimpleNamespace(kind=lambda: "system", actions=[],
                                                   body_text=(), title_bar=None)
                  if st.frame.rows else None),
        patch("brain.dispatcher.Dispatcher._port_has_finished_drawing",
                  return_value=True),
        patch("brain.dispatcher.Dispatcher._screen_signature",
                  staticmethod(lambda st: (st.frame.where,))),
        patch("brain.dispatcher._INTENT_SETTLE_S", {}),
        patch("brain.unexpected_dialog.clear_blockers", return_value={}),
        patch("brain.run_goal.dispatch", side_effect=port.dispatch),
        patch("brain.run_goal._refined_state", side_effect=perceive)]
    with contextlib.ExitStack() as stack:
        for fake in fakes:
            stack.enter_context(fake)
        yield


def _invest(port, goal=Invest(2_000)):
    with _in(port):
        activities = default_activities()
        act = next(a for a in activities["sub_menu:invest"] if isinstance(a, BureauActivity))
        return run_goal(goal, activities=activities), act


class TheGoalIsReachedFromAnywhereInPort(unittest.TestCase):
    def test_from_every_kind_of_place(self):
        for where in ("port_overworld", "building:bureau", "sub_menu:invest",
                      "building:market", "sub_menu:sell", "building:tavern", "sub_menu:tax"):
            port = _Port(where)
            r, act = _invest(port)
            self.assertEqual(getattr(r, "status", None), FINISHED, (where, port.sent))
            self.assertEqual((port.points, port.paid, port.bronze), (2_001, 1, 718), where)
            self.assertEqual(act.verdict(), SUCCESS, where)

    def test_the_ducats_the_dialog_opens_with_are_left_there(self):
        port = _Port()
        _, act = _invest(port)
        self.assertNotIn("(min)", port.sent)
        self.assertEqual(port.ducats, RICH - 50_000)
        self.assertEqual(act.verdict(), SUCCESS)

    def test_below_the_floor_they_stay_too_when_deeds_pay(self):
        for ducats in (DUCAT_RESERVE, 3_000_000_000):
            port = _Port(ducats=ducats)
            r, act = _invest(port)
            self.assertEqual((r.status, port.points), (FINISHED, 2_001))
            self.assertEqual(port.ducats, ducats - 50_000)
            self.assertEqual(act.verdict(), SUCCESS)

    def test_below_the_floor_and_without_deeds_nothing_is_paid(self):
        """Also when one point is all that is missing, which the dialog's 50,000 would buy."""
        for points in (1_000, 2_000):
            port = _Port(points=points, ducats=3_000_000_000)
            port.bronze = 0
            r, _ = _invest(port)
            self.assertEqual((r.status, port.paid, port.points), (BLOCKED, 0, points))

    def test_a_balance_missed_at_the_first_look_is_read_before_paying(self):
        """Odesa, live 2026-12-17: 4 -> 2,004, reported as unreadable and counted as a failure."""
        port, looks = _Port("sub_menu:invest"), []

        def ducats(_els, frame):
            looks.append(1)
            return None if len(looks) <= 2 else frame.ducats        # both readers, on that look
        with _in(port), patch.object(bureau, "_ducats_seen", side_effect=ducats):
            activities = default_activities()
            act = next(a for a in activities["sub_menu:invest"] if isinstance(a, BureauActivity))
            self.assertEqual(run_goal(Invest(2_000), activities=activities).status, FINISHED)
        self.assertEqual((act.verdict(), port.points), (SUCCESS, 2_001))

    def test_a_port_already_there_costs_nothing(self):
        port = _Port("sub_menu:invest", points=2_000, drop=5)
        self.assertEqual(_invest(port)[0].status, FINISHED)
        self.assertEqual(port.sent, [])

    def test_a_dry_run_pays_nothing_and_leaves_no_dialog_behind(self):
        port = _Port()
        self.assertEqual(_invest(port, Invest(2_000, dry_run=True))[0].status, FINISHED)
        self.assertEqual((port.paid, port.rows, port.points), (0, None, 1_000))


class WhateverInterruptsIt(unittest.TestCase):
    """The same interruption at EVERY touch of the run in turn — the point is that no step is
    special, so none may be the one that loses the goal, and none may pay twice."""

    def _at_every_step(self, happen, name):
        clean = _Port()
        _invest(clean)
        self.assertGreater(clean.acts, 5)
        for k in range(1, clean.acts + 1):
            port = _Port(interrupt=lambda n, p, k=k: n == k and happen(p))
            r, act = _invest(port)
            with self.subTest(name, step=k, was=clean.sent[k - 1]):
                self.assertEqual(getattr(r, "status", None), FINISHED, port.sent)
                self.assertEqual((port.points, port.paid), (2_001, 1), port.sent)
                self.assertEqual(act.verdict(), SUCCESS)

    def test_a_wrong_tap_into_a_wrong_building(self):
        self._at_every_step(lambda p: p.go("building:market") or True, "market")
        self._at_every_step(lambda p: p.go("building:tavern") or True, "a building with no "
                                                                       "activity of its own")

    def test_back_out_on_the_overworld(self):
        self._at_every_step(lambda p: p.go("port_overworld") or True, "overworld")

    def test_a_level_up_window_over_the_page(self):
        def notice(p):
            p.behind = p.where
            p.where = "transient"
            return True                                   # and it swallowed the tap
        self._at_every_step(notice, "notice")

    def test_a_swallowed_tap(self):
        self._at_every_step(lambda p: True, "swallowed")

    def test_the_payment_lands_and_THEN_it_is_thrown_out(self):
        """The case where starting over could pay twice."""
        def paid_then_out(p):
            if p.rows and p.rows["b"] == 50 and not p.paid:
                p.pay()
                p.go("building:market")
                return True
            return False
        port = _Port(interrupt=lambda _n, p: p.sent[-1] == "Invest (commit)"
                     and paid_then_out(p))
        r, act = _invest(port)
        self.assertEqual((r.status, port.points, port.paid), (FINISHED, 2_001, 1), port.sent)
        self.assertEqual(act.verdict(), SUCCESS)


class ItStillStops(unittest.TestCase):
    def test_a_control_that_never_answers_is_reported(self):
        port = _Port("sub_menu:invest",
                     interrupt=lambda _n, p: p.sent[-1] == "Industry Invest")
        r, _ = _invest(port)
        self.assertEqual(r.status, BLOCKED)
        self.assertIn("changed nothing 3 times", r.detail)
        self.assertEqual(port.paid, 0)

    def test_a_village_is_not_walked_out_of_to_find_a_bureau(self):
        port = _Port("village")
        r, _ = _invest(port)
        self.assertNotEqual(getattr(r, "status", None), FINISHED)
        self.assertEqual(port.sent, [])


class TheRouting(unittest.TestCase):
    def test_the_goal_is_served_in_the_bureau(self):
        for where, name in (("port_overworld", "ENTER_BUILDING"),
                            ("building:market", "EXIT_BUILDING"),
                            ("sub_menu:sell", "EXIT_BUILDING"), ("sub_menu:tax", "EXIT_BUILDING"),
                            ("world_map", "CLOSE_WORLD_MAP")):
            self.assertEqual(to_intent(Invest(), _at(where)).name, name, where)
        self.assertEqual(to_intent(Invest(), _at("port_overworld")).extras["name"], "bureau")
        for where in BureauActivity.SERVES:
            self.assertIsNone(to_intent(Invest(), _at(where)))

    def test_a_dialog_that_is_not_the_invest_dialog_is_the_dispatchers(self):
        act, port = BureauActivity(), _Port("sub_menu:invest")
        with _in(port):
            act.on_tick_frame(port)
            self.assertIsNone(act.on_dialog(object(), Invest()))
            port.rows = {"b": 0, "r": 50_000}
            self.assertIsNone(act.on_dialog(object(), "another goal"))
            self.assertIsNotNone(act.on_dialog(object(), Invest()))

    def test_a_page_it_cannot_read_is_handed_back(self):
        act, port = BureauActivity(), _Port("sub_menu:invest")
        with _in(port), patch.object(bureau, "read_point_goal", return_value=(None, None)):
            self.assertEqual(act.work(Invest(), _frame(port)).status, UNREAD)
        self.assertEqual(port.sent, [])


def _frame(port):
    return types.SimpleNamespace(state=port.where, frame=port)


class AWrongBuildingIsStillInPort(unittest.TestCase):
    def test_a_sale_is_not_refused_from_one(self):
        from brain.run_goal import port_is_underfoot
        for where in ("building:tavern", "building:bureau", "sub_menu:invest"):
            self.assertIs(port_is_underfoot(where), True, where)
        for where in ("sea", "village", "sub_menu:barter"):
            self.assertIs(port_is_underfoot(where), False, where)


class TheScriptOnlyStatesTheGoal(unittest.TestCase):
    def test_exit_code_follows_the_world(self):
        with _in(_Port()):
            self.assertEqual(run_invest.invest(Invest(2_000)), 0)
        with _in(_Port("village")):
            self.assertEqual(run_invest.invest(Invest(2_000)), 1)

    def test_it_has_no_loop_and_touches_no_screen(self):
        import inspect
        src = inspect.getsource(run_invest)
        for word in ("for n in", "while ", "screencap", "tap_element", "parse_fast"):
            self.assertNotIn(word, src)


if __name__ == "__main__":
    unittest.main()
