"""Resuming at the village must not sail anywhere.

Live 2026-08-23, run 31. The phase model routed correctly:

    [barter_command] already bartering for Melanesian Village (4501s ago) — skipping the
                     check and the plan, arriving and bartering with what is aboard

and then the resume path called the sail step anyway, from inside the village:

    [sail_to] tick=1  phase=INIT  state='village'  port=None
    [sail_to] Inside village (state.port=None) — pressing Back to exit to sea
    [sail_to] tick=2  state='sea'
    [open_world_map] world map opened

A village's name cannot be read from its interior, so SailToGoal's INIT sees "a village,
identity unknown", assumes it is in the wrong place, and leaves. Its ARRIVAL check knows
better — "sailed-to a village destination -> treating as arrival" — but INIT never consults
it. The fleet was taken out of the village it was standing in, to go looking for that village.

Being in a village while the mission is BARTERING is the evidence that settles it: that phase
is only reached by sailing here.
"""

from __future__ import annotations

import types
import unittest
from unittest.mock import patch

from PIL import Image

_FRAME = Image.new("RGB", (2400, 1080))

from brain import barter_command


def _cmd():
    return barter_command.BarterCommand(good="Box of Nutmeg", village="Melanesian Village")


VILLAGE_MENU = ["Explore", "Gifting", "Loot", "Recruit Crew", "Barter"]
PORT_MENU = ["Purchase", "Sell"]


def _resume(state, menu=None, *, sub_menu=None, scene_type=None):
    """Run _resume_at_village from `state`; return executors called.

    THE SEAM MOVED. `_at_a_village` stopped capturing a screen and running OmniParser over the
    left menu to decide where it was. It reads the position the dispatcher established, and
    the evidence stays plural — `sub_menu` and `scene_type` are two INDEPENDENT reads carried
    on the same observation, which is what the left menu was there to provide.

    `menu` is kept as an argument only so the callers below read the same; VILLAGE_MENU now
    means "the screen reads as a village by some means other than its state", which is
    exactly what a village left menu was evidence of.
    """
    import types
    called = []

    def _ex(name):
        def run(task):
            called.append(name)
            return {"ok": True, "reason": name}
        return run

    labels = list(menu if menu is not None else VILLAGE_MENU)
    # A village menu is the screen SAYING it is a village by a route other than its state.
    # That is `scene_type` now — an independent read on the same observation.
    if scene_type is None and set(labels) & {"Barter", "Gifting"}:
        scene_type = "village"
    executors = {"sail_to_village": _ex("sail_to_village"), "barter": _ex("barter")}
    with patch("brain.barter_mission_live.make_live_executors", return_value=executors), \
         patch("brain.activities.bootstrap.establish_position",
               return_value={"ok": True, "state": state, "port": None,
                             "sub_menu": sub_menu, "scene_type": scene_type}), \
         patch("brain.mission_progress.finish"):
        barter_command._resume_at_village(_cmd(), {"rounds": 1})
    return called


class ResumeAtTheVillage(unittest.TestCase):

    def test_it_does_not_sail_when_already_at_a_village(self):
        self.assertEqual(_resume("village"), ["barter"])

    def test_it_sails_when_at_sea(self):
        """At sea there is no left menu at all."""
        self.assertEqual(_resume("sea", menu=[]), ["sail_to_village", "barter"])

    def test_it_sails_from_a_port(self):
        self.assertEqual(_resume("port_overworld", menu=[]), ["sail_to_village", "barter"])

    def test_a_village_SUB_SCREEN_is_still_the_village(self):
        """The Barter sub-menu classifies as 'building', but the left menu is a village's.

        Live 2026-08-23: a run began with the Barter panel still open, the narrow
        state=='village' test failed, and the fleet sailed away from the village it was in.
        """
        self.assertEqual(_resume("sub_menu:barter", menu=VILLAGE_MENU), ["barter"])
        # and by the scene alone, when the state is not one the village serves
        self.assertEqual(_resume("building", menu=VILLAGE_MENU), ["barter"])

    def test_a_port_building_is_NOT_a_village(self):
        """A market's menu must not be mistaken for a village's."""
        self.assertEqual(_resume("building", menu=PORT_MENU),
                         ["sail_to_village", "barter"])

    def test_an_unreadable_menu_at_a_port_still_sails(self):
        self.assertEqual(_resume("port_overworld", menu=[]), ["sail_to_village", "barter"])

    def test_an_unreadable_state_still_sails(self):
        """Unknown is not 'already there' — sailing is the safe default when blind."""
        called = []
        executors = {"sail_to_village": lambda t: called.append("sail") or {"ok": True},
                     "barter": lambda t: called.append("barter") or {"ok": True}}
        with patch("actions.sail_actions.where_am_i", side_effect=RuntimeError("no frame")), \
             patch("capture.adb_capture.capture_screen", return_value=_FRAME), \
             patch("brain.barter_mission_live.make_live_executors", return_value=executors), \
             patch("brain.mission_progress.finish"):
            barter_command._resume_at_village(_cmd(), {"rounds": 1})
        self.assertEqual(called, ["sail", "barter"])


if __name__ == "__main__":
    unittest.main()


class BlockedPerceptionIsNotAnAnswer(unittest.TestCase):
    """A blocked screen says nothing about where the fleet is.

    Live 2026-08-23, run 36: the game dropped to its standby lock while idle.

        [barter_command] perceived before deciding: at_village=False
            (state is 'learned_on_standby_at_sea_slide_up_to_unlock', menu=unreadable)

    The fleet was at the village, behind the lock. Deciding on that reading would have sailed
    it away again. Same rule as brain/goals/sail_to._handle_unknown: clear what is in the way,
    THEN decide.
    """

    def test_the_decision_is_made_on_an_ESTABLISHED_position(self):
        """The guarantee moved; it did not go away.

        `_at_a_village` used to sweep for blockers itself and then look. It no longer looks at
        all — it reads the position `establish_position()` returns, and that runs the
        dispatcher loop, whose `unblock` clears an obstruction and re-perceives before any
        activity reports. So the reading it decides on is a cleared one BY CONSTRUCTION,
        rather than by a sweep this function remembers to perform.

        What is asserted here is that it consults the bootstrap at all — that it does not
        decide from a screen of its own. The clearing itself is
        `tests/test_the_dispatcher_clears_obstructions.py`.
        """
        with patch("brain.activities.bootstrap.establish_position",
                   return_value={"ok": True, "state": "village", "port": None,
                                 "sub_menu": None, "scene_type": "village"}) as est:
            ok, why = barter_command._at_a_village()
        self.assertTrue(ok)
        self.assertTrue(est.called, "it decided without establishing a position")

    def test_a_position_that_could_not_be_established_is_not_a_village(self):
        """Unknown is not "already there" — the safe default when blind is to sail."""
        with patch("brain.activities.bootstrap.establish_position",
                   return_value={"ok": False, "state": None, "port": None,
                                 "reason": "position could not be established"}):
            ok, why = barter_command._at_a_village()
        self.assertFalse(ok)
        self.assertIn("could not be established", why)


class TheTailIsPartOfTheTask(unittest.TestCase):
    """`barter X at V, then take the route R` is ONE job.

    Live 2026-08-23: the resume path bartered, called mission_progress.finish(), and dropped
    the route and the sale — even though the barter node had just advanced the phase to
    `sailing_route` and `_resume_tail` existed for exactly that.
    """

    def _run(self, tail_kind, tail_value=None):
        import types
        called = []
        cmd = barter_command.BarterCommand(good="Box of Nutmeg",
                                           village="Melanesian Village",
                                           tail_kind=tail_kind, tail_value=tail_value)
        region = types.SimpleNamespace(labels=lambda: VILLAGE_MENU, items=[],
                                       find=lambda l: None)

        def _ex(name):
            return lambda task: called.append(name) or {"ok": True, "reason": name}

        executors = {k: _ex(k) for k in ("sail_to_village", "barter", "sail_route",
                                         "sail_to_sell", "sell")}
        # The DEPARTURE is a separate concern (tests/test_depart_village_for_the_tail.py).
        # Stubbed here so these tests measure only the chaining — and so they do not spend
        # eight seconds pressing Back at a scripted village that never yields.
        with patch("brain.barter_mission_live.make_live_executors", return_value=executors), \
             patch("brain.activities.bootstrap.establish_position",
                   return_value={"ok": True, "state": "village", "port": None,
                                 "sub_menu": None, "scene_type": "village"}), \
             patch.object(barter_command, "_depart_village_to_sea", return_value=True), \
             patch.object(barter_command, "_resume_tail_as_a_mission", side_effect=lambda *_a: (
                 called.append("the sale as a mission") or {"ok": True})), \
             patch("brain.mission_progress.finish"):
            barter_command._resume_at_village(cmd, {"rounds": 1})
        return called

    def test_a_route_tail_runs_after_the_barter(self):
        self.assertEqual(self._run("route", "jakarta to london"),
                         ["barter", "sail_route", "sell"])

    def test_a_sail_tail_runs_after_the_barter(self):
        self.assertEqual(self._run("sail", "London"), ["barter", "the sale as a mission"])

    def test_no_tail_ends_after_the_barter(self):
        self.assertEqual(self._run("none"), ["barter"])

    def test_a_sail_only_tail_sails_and_does_NOT_sell(self):
        """`barter Caydanlik at Turk Village, and sail to Port Said but do not sell it`.

        Live 2026-10-11 the resume path dropped this tail exactly as 2026-08-23 dropped the
        route: the gate above read `tail_kind in ("route", "sail")` and `sail_only` — added
        later, for "do not sell it" — was not in it. The barter finished at Turk Village with
        ~3,700 Caydanlik aboard, the mission reported OK, and the fleet never left for Port
        Said. Same trap, same function, one enumeration that was not re-read when the datum
        grew a third value.

        The sale is the half that must NOT happen: selling here would do the one thing the
        command ruled out, and the loaded hold is the deliverable."""
        self.assertEqual(self._run("sail_only", "Port Said"), ["barter", "sail_to_sell"])

    def test_every_tail_kind_the_parser_can_produce_is_handled(self):
        """The gate is an ENUMERATION over a field documented as
        `'route' | 'sail' | 'sail_only' | 'none'`. Every one of them must at least reach the
        barter — a kind that falls through the gate silently does nothing, which is how
        `sail_only` came to be dropped."""
        for kind, value in (("route", "jakarta to london"), ("sail", "London"),
                            ("sail_only", "Port Said"), ("none", None)):
            with self.subTest(kind=kind):
                self.assertIn("barter", self._run(kind, value))
