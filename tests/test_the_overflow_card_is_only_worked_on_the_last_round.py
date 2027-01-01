"""While a round remains, the overflow card has nothing worth taking — so do not work it.

Materials are protected until the last round and the output is never a dump candidate, which
leaves surplus supply: a few units the fleet needs at sea, against an overflow they cannot
cover. The probe that finds them costs a tap and a cancel per cargo tile.

Live 2026-09-10 at San Village, five overflows in a row. Each one probed six tiles — Pig,
Raisin, the Bambara Groundnut output, Water, Food — twelve taps and about seventy seconds, to
plan `[('Water', 3), ('Food', 3)]` against 47 pending: six units recoverable at best, bought
with supply. Pig was tapped five times and correctly never dumped, which is the whole point:
the answer was knowable before the first tap.

User, 2026-09-10: *"if it is not the last round, just receive. Just lose the 47 that
overflowed. Only do probe at the last round if there are surplus. And dump all the materials
that are left."*

The last-round test therefore had to move off the probe. It used to sum the materials named
by the probe — deriving the answer from the very thing the answer decides whether to do — and
it now comes from the barter panel, which the village reads on the tick that commits, before
the card covers it.
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

from actions.overflow_dialog import clear_overflow
from brain.activities.village import Barter, VillageActivity, _MAX_DAILY_ROUNDS


def _el(label, x=600, y=580):
    return types.SimpleNamespace(content=label, element_type="button",
                                 x1=x, y1=y, x2=x + 60, y2=y + 40, cx=x + 30, cy=y + 20)


class _Card:
    """An overflow card with 47 pending and a hold of materials, output and supplies."""

    def __init__(self):
        self.receive = _el("Receive", 1200, 930)
        self.pending = 47
        self.tiles = [types.SimpleNamespace(qty=q, element=_el(str(q), x))
                      for q, x in ((195, 620), (195, 750), (883, 878),
                                   (762, 1007), (2917, 1136))]
        self.cargo_used, self.cargo_capacity = 4952, 4952
        self.free_space = 0


def _run(last_round, *, taps, probed):
    card = _Card()
    with mock.patch("actions.overflow_dialog.read_overflow", return_value=card), \
         mock.patch("actions.overflow_dialog.probe_tiles",
                    side_effect=lambda *a, **k: probed.append(1) or []):
        return clear_overflow(
            output_good="Bambara Groundnut",
            needs_per_round={"Pig": 218, "Raisin": 188},
            reserves={"water": 192, "food": 192},
            last_round=last_round,
            capture_fn=lambda: object(), tap_fn=lambda *a: None,
            omni_fn=lambda _f: [],
            ui_mod=types.SimpleNamespace(
                tap_element=lambda el, **k: taps.append(getattr(el, "content", None))),
            type_qty_fn=lambda *a, **k: True)


class ARoundRemainsSoTheCardIsNotWorked(unittest.TestCase):

    def test_NOTHING_IS_TAPPED_BUT_RECEIVE(self):
        taps, probed = [], []
        res = _run(False, taps=taps, probed=probed)
        self.assertEqual(probed, [], "the probe ran with nothing to find")
        self.assertEqual(taps, ["Receive"])

    def test_the_overflow_is_reported_as_given_up(self):
        """Receiving what fits LOSES the rest, and that must be said, not hidden in an ok."""
        res = _run(False, taps=[], probed=[])
        self.assertEqual(res["sacrificed"], 47)
        self.assertEqual(res["discarded"], [])
        self.assertIn("not the last round", res["reason"])

    def test_the_last_round_still_probes(self):
        taps, probed = [], []
        _run(True, taps=taps, probed=probed)
        self.assertEqual(probed, [1], "the last round is where the probe earns its taps")


class ACardThatComesLateIsLookedForAgain(unittest.TestCase):
    """Svear, 2026-12-30: Butter's card opened after the bot had given up and tapped Flour."""

    def test_the_second_look_finds_it(self):
        from actions.overflow_dialog import _opened
        card, looks = object(), []
        with mock.patch("actions.overflow_dialog.read_discard", side_effect=[None, card]):
            self.assertIs(_opened(lambda f: f, lambda: looks.append(1)), card)
        self.assertEqual(len(looks), 2, "each look is a fresh picture")


class TheLastRoundComesFromThePanelNotTheCard(unittest.TestCase):
    """The village answers it, because the card covers the panel that knows."""

    def _village(self, *, committed, funded):
        act = VillageActivity()
        act._committed = committed
        act._funded_rounds = funded
        return act

    def test_a_panel_funding_more_rounds_is_not_the_last(self):
        self.assertIs(self._village(committed=3, funded=5)._is_last_round(), False)

    def test_the_round_the_panel_funded_ITSELF_is_the_last(self):
        """`_funded_rounds` was read BEFORE the commit, so 1 meant 'this one, then none'."""
        self.assertIs(self._village(committed=3, funded=1)._is_last_round(), True)

    def test_the_days_allowance_ends_it_whatever_the_materials_say(self):
        act = self._village(committed=_MAX_DAILY_ROUNDS, funded=99)
        self.assertIs(act._is_last_round(), True)

    def test_THE_ROUND_IN_FLIGHT_IS_NOT_YET_COUNTED(self):
        """The card is raised BY an exchange, and `_committed` only rises once the panel
        confirms it — so at the card the round in question is `_committed + 1`.

        Live 2026-09-11 at Berber: 6 committed against an allowance of 7, `6 >= 7` said "not
        the last round", 233 Argan Oil were let go, and 44 seconds later the village said its
        barters for today were used up. It HAD been the last round."""
        act = self._village(committed=_MAX_DAILY_ROUNDS - 1, funded=99)
        self.assertIs(act._is_last_round(), True)

    def test_and_the_round_before_that_is_not(self):
        """The +1 must not make every round look like the last."""
        act = self._village(committed=_MAX_DAILY_ROUNDS - 2, funded=99)
        self.assertIs(act._is_last_round(), False)

    def test_UNKNOWN_STAYS_UNKNOWN(self):
        """No reading is not a licence to guess — None lets the card decide as it used to."""
        self.assertIsNone(self._village(committed=3, funded=None)._is_last_round())


def _svear(open_slots, have=(1020, 808, 404, 558), grade="Friendly"):
    """Svear's panel on 2026-12-14, before round four of six unless `have` says otherwise."""
    from actions.barter_reader import BarterMaterial, BarterPanelReading
    act = VillageActivity(open_rounds_fn=lambda _f: open_slots)
    act._tick_frame = object()
    act._tick_reading = BarterPanelReading(
        amity_grade=grade, selected_good="Holiday Cookie", output_quantity=654,
        materials=[BarterMaterial(c, h, n) for c, h, n in
                   zip(("Food", "Seasoning", "Seasoning", "Spices"), have, (191, 128, 64, 74))])
    act._rounds_after = act._rounds_after_this()
    act._spare = act._spare_after_this()
    act._funded_rounds = 3
    return act


class TheDaysLastSlotIsTheLastRound(unittest.TestCase):
    """Svear, 2026-12-14, round six of six: materials for three rounds and no round to use them.
    It was called "not the last", and 197 Holiday Cookie were given up."""

    def test_one_slot_open_at_friendly_is_the_last_round(self):
        self.assertIs(_svear(1)._is_last_round(197), True)

    def test_two_are_not(self):
        self.assertIs(_svear(2)._is_last_round(197), False)

    def test_the_eighth_round_of_a_season_pass_is_still_to_come(self):
        act = _svear(2)
        act._committed = 6
        self.assertIs(act._is_last_round(197), False)

    def test_below_friendly_the_round_itself_may_open_another(self):
        self.assertIs(_svear(1, grade="Trusting")._is_last_round(197), False)

    def test_an_unread_strip_leaves_it_to_the_materials(self):
        self.assertIs(_svear(None)._is_last_round(197), False)
        self.assertIs(_svear(0)._is_last_round(197), False)

    def test_a_round_reads_the_strip_before_it_commits(self):
        act = VillageActivity(open_rounds_fn=lambda _f: 1, commit_fn=lambda **_k: {"ok": False},
                              read_panel_fn=lambda *a, **k: None)
        act._tick_frame = object()
        act._tick_reading = types.SimpleNamespace(amity_grade="Friendly", materials=[])
        with mock.patch.object(act, "_panel", return_value=types.SimpleNamespace(
                rounds_remaining=3, materials={})):
            act._on_ready(Barter(good="Holiday Cookie", village="Svear Village"))
        self.assertIs(act._is_last_round(197), True)


class WhatTheRemainingRoundsCannotUse(unittest.TestCase):
    """*"It should calculate for the remaining barters, how much is needed, so it can dump
    before reaching the last step"* (user, 2026-12-14)."""

    def test_two_rounds_left_keep_two_rounds_of_each(self):
        self.assertEqual(_svear(3)._spare,
                         [(829, 447), (680, 424), (340, 212), (484, 336)])

    def test_a_round_amity_may_open_is_kept_for(self):
        self.assertEqual(_svear(3, grade="Trusting")._spare[0], (829, 829 - 3 * 191))

    def test_the_scarcest_material_decides_what_the_others_are_for(self):
        """Honey for one and a half rounds more: the others are kept for that, not for two."""
        self.assertEqual(_svear(3, have=(1020, 128 + 192, 404, 558))._spare,
                         [(829, 829 - 287), (192, 0), (340, 340 - 96), (484, 484 - 111)])

    def test_exactly_enough_has_no_spare(self):
        act = _svear(3, have=(573, 384, 192, 222))
        self.assertEqual([n for _left, n in act._spare], [0, 0, 0, 0])

    def test_an_unread_strip_says_nothing_is_spare(self):
        self.assertEqual(_svear(None)._spare, [])


class SpareIsDumpedWhileRoundsRemain(unittest.TestCase):

    RECIPE = {"Flour": 191, "Honey": 128, "Butter": 64, "Ginger": 74}
    SPARE = [(829, 447), (680, 424), (340, 212), (484, 336)]
    ROW = [("Water", 275), ("Food", 274), ("Flour", 829), ("Honey", 680), ("Butter", 340),
           ("Ginger", 484), ("Holiday Cookie", 2491)]
    OUTPUT = "Holiday Cookie"
    # The supply sits at its reserve, so these cases are about the materials alone.
    RESERVE = 300

    def _run(self, pending=125, spare=None, row=None, recipe=None, amount_taken=True, ignored=0):
        from actions.overflow_dialog import CargoTile, OverflowState
        row = row or self.ROW
        tiles = [CargoTile(qty=q, element=_el(str(q), x=500 + 120 * i))
                 for i, (_n, q) in enumerate(row)]
        name_at = {id(t): n for t, (n, _q) in zip(tiles, row)}
        card = OverflowState(pending=pending, cargo_used=5373, cargo_capacity=5373,
                             tiles=tiles, receive=_el("Receive"))
        probed, typed, open_tile = [], [], {}
        self.taps = []

        def type_qty(n, **_k):
            if self.taps.count("open the keypad") <= ignored:
                return False
            typed.append(n)
            if amount_taken:
                open_tile["n"] = n
            return True

        def probe(_c, _t, state, **_k):
            probed.extend(name_at[id(t)] for t in state.tiles)
            return [{"name": name_at[id(t)], "qty": t.qty, "tile": t} for t in state.tiles]

        def tap(el, why="", **_k):
            self.taps.append(why)
            for t in tiles:
                if t.element is el:
                    open_tile.update(t=t, n=t.qty)
            return True

        def discard(_els):
            t = open_tile.get("t")
            return t and types.SimpleNamespace(name=name_at[id(t)], held=t.qty,
                                               selected=open_tile["n"], qty_field=_el("q"),
                                               ok=_el("Ok"), cancel=_el("Cancel"))

        def freed(_els):
            if not typed:
                return card
            return OverflowState(pending=None, cargo_used=5373 - 1, cargo_capacity=5373,
                                 tiles=tiles, receive=card.receive)

        with mock.patch("actions.overflow_dialog.read_overflow", side_effect=freed), \
             mock.patch("actions.overflow_dialog.probe_tiles", side_effect=probe), \
             mock.patch("actions.overflow_dialog.read_discard", side_effect=discard), \
             mock.patch("actions.overflow_dialog.is_discard_dialog", return_value=False):
            res = clear_overflow(
                output_good=self.OUTPUT,
                reserves={"water": self.RESERVE, "food": self.RESERVE},
                needs_per_round=self.RECIPE if recipe is None else recipe, last_round=False,
                spare=self.SPARE if spare is None else spare,
                capture_fn=lambda: None, tap_fn=lambda *a: None, omni_fn=lambda _i: [],
                ui_mod=types.SimpleNamespace(tap_element=tap),
                type_qty_fn=type_qty)
        return res, probed, typed

    def test_a_card_that_shows_another_amount_is_cancelled(self):
        """Hutu, 2026-12-31: Enter was ignored, the card stayed at 757/757, and all the Pig went."""
        res, _probed, typed = self._run(amount_taken=False)
        self.assertEqual((len(typed), res["discarded"]), (1, []))
        self.assertEqual(self.taps[-2:], ["not the amount we meant", "receive pending goods"])

    def test_an_ignored_tap_on_the_amount_is_made_again(self):
        """Dene, 2026-12-31: no keypad came, and 139 Pipe were let go beside 2,242 Water."""
        res, _probed, typed = self._run(ignored=2)
        self.assertEqual((len(typed), res["sacrificed"]), (1, 0))

    def test_round_four_dumps_the_spare_flour_and_keeps_two_rounds(self):
        res, probed, typed = self._run()
        self.assertEqual(probed, ["Flour"], "only the tile it means to dump is opened")
        self.assertEqual(typed, [125])
        self.assertEqual(res["discarded"], [("Flour", 125)])
        self.assertEqual(res["sacrificed"], 0)

    # 47 pending, as at San: below what makes supply worth a probe, so only material spare
    # could open a tile (`ALargeOverflowTakesSupplyAboveTheReserve` is the other side).
    def test_no_spare_is_received_without_a_probe(self):
        res, probed, _typed = self._run(pending=47, spare=[(829, 0), (680, 0)])
        self.assertEqual((probed, res["discarded"], res["sacrificed"]), ([], [], 47))

    def test_a_handful_is_not_worth_the_probe(self):
        self.assertEqual(self._run(pending=47, spare=[(829, 6)])[1], [])

    def test_water_with_the_same_quantity_is_not_dumped(self):
        row = [("Water", 829), ("Food", 829)] + self.ROW[3:]
        res, probed, _typed = self._run(row=row)
        self.assertEqual(probed, ["Water", "Food"])
        self.assertEqual(res["discarded"], [("Water", 529)], "as supply, never as Flour")

    def test_an_unknown_recipe_dumps_nothing(self):
        self.assertEqual(self._run(recipe={})[1], [])


class ALargeOverflowTakesSupplyAboveTheReserve(SpareIsDumpedWhileRoundsRemain):
    """Mura, 2026-12-20, round four of seven: 426 Maya Blue pending, Water 1,850 against
    319 Food, and the materials exactly what three more rounds need. The card was received
    and the 426 let go — three rounds running — while the last round dumped Water fine."""

    RECIPE = {"Corn": 126, "Indigo": 126, "Rum": 63}
    SPARE = [(378, 0), (189, 0), (378, 0)]
    ROW = [("Water", 1850), ("Food", 319), ("Corn", 378), ("Rum", 189), ("Indigo", 378),
           ("Maya Blue", 2259)]
    OUTPUT = "Maya Blue"
    RESERVE = 192


    def _run(self, pending=426, spare=None, row=None, recipe=None, **kw):
        return super()._run(pending=pending, spare=spare, row=row, recipe=recipe, **kw)

    def test_round_four_dumps_water_and_keeps_the_maya_blue(self):
        res, probed, typed = self._run()
        self.assertEqual(probed, ["Water", "Food"])
        self.assertEqual(typed, [1658], "down to the reserve at once, and the next rounds have room too")
        self.assertEqual(res["discarded"], [("Water", 1658)])
        self.assertEqual(res["sacrificed"], 0)

    def test_a_little_material_spare_does_not_hide_the_supply(self):
        """Svear, 2026-12-30: 148 cookies went while spare supply lay aboard."""
        res, _probed, _typed = self._run(spare=[(378, 81), (189, 0), (378, 0)])
        self.assertEqual((res["discarded"], res["sacrificed"]), ([("Water", 1658)], 0))

    def test_one_of_the_two_is_enough_when_it_makes_the_room(self):
        """Each discard takes over half a minute, so the second is opened only for room it must give."""
        res, _probed, _typed = self._run(row=[("Water", 1000), ("Food", 1000)] + self.ROW[2:])
        self.assertEqual((res["discarded"], res["sacrificed"]), ([("Water", 808)], 0))

    def test_useless_water_goes_before_spare_material(self):
        """Dene, 2026-12-31: 149 muntjac went beside 2,242 Water and 718 Food."""
        res, probed, _typed = self._run(pending=149, spare=[(378, 378), (189, 189), (378, 378)],
                                        row=[("Water", 2242), ("Food", 718)] + self.ROW[2:])
        self.assertEqual((probed, res["discarded"]), (["Water", "Food"], [("Water", 2050)]))

    def test_a_misread_tile_is_not_acted_on(self):
        """718 Food read as 18 would leave water for half a day."""
        from actions.overflow_dialog import CargoTile, OverflowState, _supply_first
        water, food = CargoTile(qty=2242, element=_el("w")), CargoTile(qty=18, element=_el("f"))
        card = OverflowState(pending=149, cargo_used=1, cargo_capacity=1, tiles=[water, food],
                             receive=None)
        found = [{"name": "Water", "qty": 2242, "tile": water}, {"name": "Food", "qty": 718, "tile": food}]
        self.assertIsNone(_supply_first(card, 149, 0, {}, lambda _tiles: found))

    def test_an_ignored_ok_is_pressed_again(self):
        """Dene, 2026-12-31: the card stood after OK, and the bot tapped Receive behind it."""
        self._run()
        self.assertEqual(self.taps.count("discard 1658 Water"), 2)      # this card never closes

    def test_a_little_supply_does_not_hide_the_spare_materials(self):
        """Turk Village, 2026-12-31: 24 Water and 17 Food went, and 292 Mastic, beside 265 spare."""
        import actions.overflow_dialog as od
        from actions.overflow_dialog import CargoTile, OverflowState
        row = [("Water", 248), ("Food", 241), ("Silverware", 1192), ("Wine", 600), ("Coffee", 380),
               ("Mastic", 4089)]
        tiles = [CargoTile(qty=q, element=_el(n)) for n, q in row]
        name_at = {id(t): n for t, (n, _q) in zip(tiles, row)}
        card = OverflowState(pending=333, cargo_used=5401, cargo_capacity=5401, tiles=tiles,
                             receive=_el("Receive"))
        amount, open_card = [], []

        def tap(el, why="", **_k):
            if why.startswith("discard ") and why.split()[1].isalpha():
                open_card[:] = [next(t for t in tiles if t.element is el)]
                amount[:] = [open_card[0].qty]
            return True

        def opened(*_a):
            t = open_card[0]
            return types.SimpleNamespace(name=name_at[id(t)], held=t.qty, selected=amount[0],
                                         qty_field=_el("q"), ok=_el("Ok"), cancel=None)
        with mock.patch.object(od, "read_overflow", return_value=card), \
                mock.patch.object(od, "_opened", opened), \
                mock.patch.object(od, "read_discard", opened), \
                mock.patch.object(od, "is_discard_dialog", return_value=False), \
                mock.patch.object(od, "nothing_waits", return_value=False), \
                mock.patch.object(od, "probe_tiles", lambda _c, _t, st, **_k: [
                    {"name": name_at[id(t)], "qty": t.qty, "tile": t} for t in st.tiles
                    if name_at[id(t)] != "Mastic"]):
            res = clear_overflow(output_good="Mastic", reserves={"water": 224, "food": 224},
                                 needs_per_round={"Silverware": 186, "Wine": 78, "Coffee": 52},
                                 last_round=False, spare=[(1192, 0), (600, 170), (380, 95)],
                                 capture_fn=lambda: None, tap_fn=lambda *a: None,
                                 omni_fn=lambda _i: [], type_qty_fn=lambda n, **_k: amount.append(amount.pop() and n) or True,
                                 ui_mod=types.SimpleNamespace(tap_element=tap))
        self.assertEqual(dict(res["discarded"]), {"Wine": 170, "Coffee": 95, "Water": 24, "Food": 17})

    def test_supply_at_the_reserve_gives_nothing(self):
        row = [("Water", 150), ("Food", 150)] + self.ROW[2:]
        res, _probed, _typed = self._run(row=row)
        self.assertEqual((res["discarded"], res["sacrificed"]), ([], 426))

    def test_a_small_overflow_is_still_just_received(self):
        res, probed, _typed = self._run(pending=47)
        self.assertEqual((probed, res["sacrificed"]), ([], 47))

    def test_what_no_barter_here_uses_goes_before_the_materials(self):
        """Dene, 2026-12-31: Chicken and Goose of the last village lay aboard."""
        from actions.overflow_dialog import CargoTile, OverflowState, _left_over_tiles
        qtys = (224, 224, 10, 22, 22, 229, 540, 1030, 548)
        tiles = [CargoTile(qty=q, element=_el(str(q))) for q in qtys]
        card = OverflowState(pending=149, cargo_used=1, cargo_capacity=1, tiles=tiles, receive=None)
        self.assertEqual(_left_over_tiles(card, [(229, 0), (548, 384), (540, 376)]), [tiles[3], tiles[4]])
        row = [("Water", 192), ("Food", 192), ("Chicken", 60), ("Goose", 50)] + self.ROW[2:]
        res, probed, _typed = self._run(pending=149, row=row, spare=[(378, 200), (189, 0), (378, 200)])
        self.assertEqual(probed[:2], ["Chicken", "Goose"])
        self.assertEqual(res["sacrificed"], 0)

    def test_room_is_made_once_for_the_rounds_to_come(self):
        """Dene again, with three rounds of 265 after this one: down to the leg, and never under it."""
        from actions.overflow_dialog import CargoTile, OverflowState, _supply_first
        for water, food, to_come, left in ((2242, 718, 795, 718), (1000, 718, 600, 718),
                                           (1000, 718, 5000, 224)):
            tiles = [CargoTile(qty=water, element=_el("w")), CargoTile(qty=food, element=_el("f"))]
            card = OverflowState(pending=149, cargo_used=1, cargo_capacity=1, tiles=tiles, receive=None)
            plan, _found = _supply_first(card, 149, to_come, {"water": 224, "food": 224}, lambda ts: [
                {"name": n, "qty": t.qty, "tile": t} for n, t in zip(("Water", "Food"), ts)])
            held = {"Water": water, "Food": food}
            for d in plan:
                held[d.name] -= d.qty
            self.assertEqual(held, {"Water": 224, "Food": left})

    # The parent's own cases are about material spare; they are not repeated here.
    test_round_four_dumps_the_spare_flour_and_keeps_two_rounds = None
    test_no_spare_is_received_without_a_probe = None
    test_a_handful_is_not_worth_the_probe = None
    test_water_with_the_same_quantity_is_not_dumped = None
    test_an_unknown_recipe_dumps_nothing = None


class LeftoversThatStillMakeARoundAreKept(unittest.TestCase):
    """Svear, 2026-12-13, round five: the panel funds one full round and leaves 140 Honey of
    the 148 another would need, with one more slot open. 330 were pending. The bot dumped the
    Flour and Ginger, and a sixth round of about 770 went with them."""

    def _after_round_five(self, *, open_rounds, honey=288):
        from actions.barter_reader import BarterMaterial, BarterPanelReading
        from brain.barter_quantity import panel_barter_state
        reading = BarterPanelReading(
            amity_grade="Friendly", selected_good="Holiday Cookie", output_quantity=817,
            materials=[BarterMaterial("Food", 774, 191), BarterMaterial("Seasoning", honey, 148),
                       BarterMaterial("Seasoning", 300, 74), BarterMaterial("Spices", 300, 74)])
        panel = panel_barter_state(reading.materials)
        act = VillageActivity(open_rounds_fn=lambda _f: open_rounds)
        act._tick_frame, act._tick_reading = object(), reading
        act._funded_rounds = panel.rounds_remaining
        act._rounds_after = act._rounds_after_this()
        act._next_round_makes = act._reduced_round_after_this(panel)
        return act

    def test_they_are_kept_for_a_round_worth_more_than_what_waits(self):
        act = self._after_round_five(open_rounds=2)
        self.assertEqual(act._next_round_makes, 772)
        self.assertIs(act._is_last_round(330), False)

    def test_no_slot_left_means_they_are_leftovers(self):
        self.assertIs(self._after_round_five(open_rounds=1)._is_last_round(330), True)

    def test_an_UNREAD_strip_is_not_a_round(self):
        self.assertIs(self._after_round_five(open_rounds=None)._is_last_round(330), True)

    def test_a_round_smaller_than_what_waits_is_not_worth_the_cookies(self):
        """20 Honey left is about 110 units, against 330 in hand."""
        act = self._after_round_five(open_rounds=2, honey=168)
        self.assertIs(act._is_last_round(330), True)


class ThePanelIsCheckedAgainstTheCargo(unittest.TestCase):
    """Live 2026-12-31 at Turk Village: 1,158 Wine read as 158, and 972 Silverware discarded for
    129 pending Mastic with four rounds to go."""

    def _plan(self, *, rounds_after, held=972):
        card, plans = _Card(), []
        found = [{"name": n, "qty": held, "tile": t}
                 for n, t in zip(("Wine", "Coffee", "Silverware"), card.tiles)]
        with mock.patch("actions.overflow_dialog.read_overflow", return_value=card), \
             mock.patch("actions.overflow_dialog.probe_tiles", return_value=found), \
             mock.patch("actions.overflow_dialog.plan_for_overflow",
                        side_effect=lambda *a, **k: plans.append(k["last_round"]) or ([], 0)):
            clear_overflow(output_good="Mastic", reserves={"water": 192, "food": 192},
                           needs_per_round={"Wine": 190, "Coffee": 190, "Silverware": 190},
                           last_round=True, rounds_after=rounds_after,
                           capture_fn=lambda: object(), tap_fn=lambda *a: None,
                           omni_fn=lambda _f: [],
                           ui_mod=types.SimpleNamespace(tap_element=lambda el, **k: None),
                           type_qty_fn=lambda *a, **k: True)
        return plans

    def test_a_full_round_aboard_and_rounds_left_protects_the_materials(self):
        self.assertEqual(self._plan(rounds_after=4), [False])

    def test_the_day_is_spent_so_the_materials_go_however_many(self):
        self.assertEqual(self._plan(rounds_after=0), [True])

    def test_leftovers_too_small_for_a_round_still_go(self):
        self.assertEqual(self._plan(rounds_after=4, held=28), [True])

    def test_the_village_hands_over_the_rounds_left(self):
        from brain.activities import village
        with mock.patch("actions.overflow_dialog.clear_overflow", return_value={"ok": True}) as c:
            village._default_jettison("Mastic", {"Wine": 190}, last_round=True, rounds_after=4)(129)
        self.assertEqual(c.call_args.kwargs["rounds_after"], 4)


if __name__ == "__main__":
    unittest.main()
