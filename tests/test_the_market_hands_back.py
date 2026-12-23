"""The market as contexts: classify, do ONE thing, hand back.

The property that matters is not what each handler does — it is that a screen the activity
has no move for reaches the DISPATCHER instead of being acted on. FC-1 and FC-3 are both
"a positive button pressed by code that never knew which card it was on".
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

import brain.market_context as ctx
from brain.activities.market import FreeHold, Hold, MarketActivity, SellHold, TrimHold
from brain.dispatcher import BLOCKED, FINISHED, UNRECOGNISED, WORKING

GOAL = SellHold(exclude=("Water", "Food"))


def _state(where="building:market", port="London"):
    return types.SimpleNamespace(state=where, port=port, frame=object())


def _act(context, *, sell_out=None, taps=None):
    taps = [] if taps is None else taps
    return MarketActivity(context_fn=lambda f: context,
                          capture_fn=lambda: object(),
                          tap_fn=lambda x, y: taps.append((x, y)),
                          omni_fn=lambda f: []), taps


class AnUnrecognisedScreenGoesBackToTheDispatcher(unittest.TestCase):
    """The whole point. Every context without a handler must hand back, not guess."""

    def test_a_MISS_hands_back(self):
        act, _ = _act(ctx.MISS)
        res = act.work(GOAL, _state())
        self.assertEqual(res.status, UNRECOGNISED)

    def test_contexts_this_activity_does_not_drive_hand_back(self):
        """Buying's cards and the barter's overflow are not this goal's business. Answering
        them here would be the activity acting on a screen it cannot reason about."""
        # RESTOCK_PROMPT left this list on 2026-09-07: the ↻ is tapped by the buy tick now, so
        # the Replenish card is OURS to finish. It used to be answered inside `refresh_market`
        # — captured, OCR'd and tapped there — which is why the context sat classified and
        # unhandled while the market looked as though it did not drive it.
        # TRADE_GOODS_INFO LEFT THIS LIST on 2026-10-11, for the same reason RESTOCK_PROMPT
        # did: the selling tick is what OPENS that card, so it is ours to finish. It was
        # listed here as "buying's card", and that was true only of the buy side's copy.
        for where in (ctx.QUANTITY_DIALOG, ctx.OVERFLOW_PROMPT, ctx.DISCARD_NOTICE):
            act, taps = _act(where)
            res = act.work(GOAL, _state())
            self.assertEqual(res.status, UNRECOGNISED, where)
            self.assertEqual(taps, [], f"{where}: handed back, and nothing tapped")


class TheGoodsCardBelongsToWhoeverOpenedIt(unittest.TestCase):
    """A card the selling tick raised is not "buying's card".

    Live 2026-10-11 at Lisboa, ending the Svear run with 2,188 Birch Tree aboard at 14,625
    each. `Put In Bulk` was off, so the tile tap opened the per-item card:

        Trade Goods Info | Birch Tree | 1/2,188 | [Min] [Max] [Cancel] [Load]

        market does not own this confirmation dialog
        no rule and no positive option among ['Cancel'] — leaving it alone
        sail_to_sell: a confirmation dialog nobody will answer

    Which is, word for word, the failure `market_buy.on_goods_info`'s own docstring records
    from Jakarta on 2026-09-08 — fixed there for `Hold` and `FreeHold`, while `SellHold`,
    the goal the mission's own sale runs under, was not added to the isinstance beside them.
    `MarketActivity.GOALS` had listed all four the whole time.

    Note the card needs BOTH taps and not just the positive one: `Load` pressed at `1/2,188`
    sells a single unit. Max first, then Load — which is what the shared handler does."""

    def _goods_card(self, goal):
        taps = []
        act, taps = _act(ctx.TRADE_GOODS_INFO, taps=taps)
        with mock.patch("actions.sail_actions._find_button", return_value=(1700, 790)):
            res = act.work(goal, _state())
        return res, taps

    def test_a_sell_goal_answers_its_own_goods_card(self):
        res, taps = self._goods_card(SellHold(exclude=("Water", "Food")))
        self.assertNotEqual(res.status, UNRECOGNISED,
                            "SellHold opened this card; handing it back strands the sale")
        self.assertTrue(taps, "nothing was tapped — the card stays up and the leg dies")

    def test_a_buy_goal_still_answers_it(self):
        from brain.activities.market import Hold
        res, taps = self._goods_card(Hold(orders={"Iron": 100}))
        self.assertNotEqual(res.status, UNRECOGNISED)
        self.assertTrue(taps)


class TheWrongGridIsSwitched_NotHandedBack(unittest.TestCase):
    """Handing back would be honest and useless — the dispatcher routes here again on the
    same screen. The two grids look alike and mean opposite things, so switching IS the one
    action worth taking."""

    def test_a_sell_goal_on_the_purchase_grid_switches(self):
        act, _ = _act(ctx.PURCHASE_PAGE)
        with mock.patch("actions.buy_materials.ensure_sell_tab", return_value=True) as sw:
            res = act.work(GOAL, _state())
        self.assertEqual(res.status, WORKING)
        self.assertEqual(res.observed["did"], "switched to the sell tab")
        sw.assert_called_once()

    def test_a_buy_goal_on_the_sell_grid_switches(self):
        from brain.activities.market import Hold

        act, _ = _act(ctx.SELL_PAGE)
        shown = []
        act._show_grid = lambda: shown.append(True)
        res = act.work(Hold({"Iron": 100}), _state())
        self.assertEqual(res.observed["did"], "switched to the purchase tab")
        self.assertEqual(len(shown), 1)


class OurOwnCardsAreAnsweredOnceEach(unittest.TestCase):

    def test_a_confirm_is_one_tap_then_hand_back(self):
        act, _ = _act(ctx.CONFIRM_DIALOG)
        with mock.patch("brain.commit_actions.commit_via_positive_taps",
                        return_value=[("ok", 0.5, 0.9)]) as loop:
            res = act.work(GOAL, _state())
        self.assertEqual(res.status, WORKING)
        self.assertEqual(loop.call_args.kwargs.get("max_taps"), 1,
                         "one tap per tick — the looping form is what caused FC-3")


class ANegotiationIsDeclined(unittest.TestCase):
    """THE ONLY MARKET CARD WHOSE POSITIVE BUTTON IS NEVER THE ANSWER (one chance aside, below).

    Every other one is completed by its positive button. This one offers to gamble the
    transaction on a haggle, and the flow being replaced has always skipped it:
    `[buy] negotiation popup — No`. Routing it to the positive handler, as the table did
    until 2026-09-06, would have said YES on every purchase.
    """

    def test_it_taps_No_not_a_positive(self):
        act, taps = _act(ctx.NEGOTIATION)
        with mock.patch("actions.sail_actions._ocr_frame", return_value=[]), \
             mock.patch("actions.route_execution.find_text_button", return_value=(900, 800)), \
             mock.patch("brain.commit_actions.commit_via_positive_taps") as positive:
            res = act.work(GOAL, _state())
        self.assertEqual(taps, [(900, 800)])
        positive.assert_not_called()
        self.assertEqual(res.observed["did"], "declined the negotiation")

    def test_an_unreadable_No_hands_back_rather_than_pressing_something_else(self):
        """A wrong button here ACCEPTS a haggle. The dispatcher looks again."""
        act, taps = _act(ctx.NEGOTIATION)
        with mock.patch("actions.sail_actions._ocr_frame", return_value=[]), \
             mock.patch("actions.route_execution.find_text_button", return_value=None):
            res = act.work(GOAL, _state())
        self.assertEqual(res.status, UNRECOGNISED)
        self.assertEqual(taps, [])


def _card(price, offer="914,326,588"):
    """The Attempt Negotiation card at Kokkola, 2026-12-21, as OCR gives it."""
    return [("Success Rate85.2%", 1, 2244, 120), ("Remaining negotiation attempts", 1, 1199, 300),
            (price, 1, 1088, 400), (offer, 1, 1348, 398), ("(27.7%", 1, 1288, 441),
            ("Negotiation Success Rate", 1, 1202, 540), ("85.2%", 1, 1189, 591),
            ("No", 1, 1801, 636), ("Use 1 chance", 1, 1802, 766),
            ("Use all remaining chances", 1, 1802, 894)]


class AHaggleIsTriedOnlyWithNothingToLose(unittest.TestCase):
    """A failed attempt loses what was won, never the opening price (the user, 2026-12-21)."""
    NO, ONE = (1801, 636), (1802, 766)

    def _answers(self, *prices, confirmed=True, goal=GOAL, split=False):
        on, taps = [ctx.CONFIRM_DIALOG], []
        act = MarketActivity(context_fn=lambda f: on[0], capture_fn=lambda: object(),
                             tap_fn=lambda x, y: taps.append((x, y)), omni_fn=lambda f: [])
        if confirmed:
            with mock.patch("brain.commit_actions.tap_one_positive", return_value=True):
                act.work(GOAL, _state())
        on[0] = ctx.NEGOTIATION
        for price in prices:
            card = _card(*price) if isinstance(price, tuple) else _card(price)
            if split:
                card = card[:-1] + [("Use all", 1, 1614, 894), ("remaining chances", 1, 1871, 894)]
            with mock.patch("actions.sail_actions._ocr_frame", return_value=card):
                act.work(goal, _state())
        return taps

    def test_a_win_is_kept(self):
        self.assertEqual(self._answers("751,028,796", "914,326,588"), [self.ONE, self.NO])

    def test_a_win_shown_only_in_the_offer_is_kept_too(self):
        self.assertEqual(self._answers("751,028,796", ("751,028,796", "1,020,000,000")),
                         [self.ONE, self.NO])

    def test_a_failure_is_tried_once_more_and_no_further(self):
        self.assertEqual(self._answers(*["751,028,796"] * 3), [self.ONE, self.ONE, self.NO])

    def test_buying_and_trimming_use_all_the_chances(self):
        for goal in (Hold({"Goat Cheese": 500}), TrimHold({"Goat Cheese": 500}), FreeHold()):
            with self.subTest(goal=str(goal)):
                self.assertEqual(self._answers("71,340", goal=goal), [(1802, 894)])
                self.assertEqual(self._answers("71,340", goal=goal, split=True), [(1871, 894)])
                self.assertEqual(self._answers("7l,34O", confirmed=False, goal=goal), [(1802, 894)])

    def test_a_card_that_stays_up_is_answered_No_in_the_end(self):
        self.assertEqual(self._answers(*["71,340"] * 3, goal=Hold({"Goat Cheese": 500})),
                         [(1802, 894), (1802, 894), self.NO])

    def _after_a_haggle(self):
        on, buy = [ctx.CONFIRM_DIALOG], Hold({"Sugar": 168})
        act = MarketActivity(context_fn=lambda f: on[0], capture_fn=lambda: object(),
                             tap_fn=lambda x, y: None, omni_fn=lambda f: [])
        with mock.patch("brain.commit_actions.tap_one_positive", return_value=True), \
             mock.patch("brain.market_context.confirm_card_purchase", return_value=("Sugar", 172)):
            act.work(buy, _state())
        on[0] = ctx.NEGOTIATION
        with mock.patch("actions.sail_actions._ocr_frame", return_value=_card("141,556")):
            act.work(buy, _state())
        on[0] = ctx.PURCHASE_PAGE            # the merchant is speaking over the grid
        return act, buy, on

    def test_the_result_card_is_waited_for_and_the_purchase_kept(self):
        """Madeira, 2026-12-22: 172 Sugar bought, never counted, and fetched again."""
        act, buy, on = self._after_a_haggle()
        with mock.patch("actions.buy_materials.ensure_sell_tab") as away:
            res = act.work(buy, _state())
        self.assertEqual(res.observed["did"], "waited for the haggle's answer")
        away.assert_not_called()
        self.assertEqual(act._state.purchase_in_flight, ("Sugar", 172))
        on[0] = ctx.RESULT_DIALOG
        with mock.patch("brain.commit_actions.tap_one_positive", return_value=True), \
             mock.patch("actions.sell_goods._sell_page", return_value=[]):
            act.work(buy, _state())
        self.assertEqual((act._state.haggles, act._state.purchase_in_flight), (0, None))

    def test_the_wait_ends(self):
        act, buy, _ = self._after_a_haggle()
        with mock.patch.dict(MarketActivity._HANDLERS, {
                ctx.PURCHASE_PAGE: lambda self, goal, port: "went on"}):
            got = [act.work(buy, _state()) for _ in range(4)]
        self.assertEqual(got[3], "went on")
        self.assertNotIn("went on", got[:3])

    def test_a_dot_is_a_comma(self):
        self.assertEqual(self._answers("751,028.796", "751.028,796"), [self.ONE, self.ONE])

    def test_a_price_that_cannot_be_read_is_answered_No(self):
        self.assertEqual(self._answers("75l,O28"), [self.NO])

    def test_a_card_this_visit_did_not_raise_is_answered_No(self):
        self.assertEqual(self._answers("751,028,796", confirmed=False), [self.NO])


class AHaggleWhoseTitleTheCardLost(unittest.TestCase):
    """Live 2026-12-22 at Edinburgh: the modelled card's body was the page's 'Sell | Success', with
    a lone 'No'. That read as a confirm card, and a free 28% was declined."""

    def _which(self, *labels):
        dialog = types.SimpleNamespace(
            body_text=("Sell", "1,231/5,373", "Success"), title_bar=None,
            actions=(types.SimpleNamespace(label="No", is_positive=False),))
        elements = [types.SimpleNamespace(label=l, bbox=(0, 0, 10, 10)) for l in labels]
        return ctx._which_card(ctx._card_text(dialog, ""), dialog, elements)

    def test_the_title_anywhere_on_the_frame_names_it(self):
        self.assertEqual(self._which("Attempt Negotiation", "Use 1 chance"), ctx.NEGOTIATION)

    def test_the_page_behind_does_not(self):
        self.assertEqual(self._which("Nego. Chance", "Success Rate"), ctx.CONFIRM_DIALOG)


class OnlyTheResultCardWritesTheLedger(unittest.TestCase):
    """FC-2: a purchase was recorded that never happened — no result card, no goods, an
    entry anyway. Writing only from here makes that unreachable."""

    def test_the_result_records_what_it_names(self):
        act, _ = _act(ctx.RESULT_DIALOG)
        sold = [types.SimpleNamespace(name="Bambara Groundnut")]
        with mock.patch("brain.commit_actions.commit_via_positive_taps",
                        return_value=[("ok", 0.5, 0.9)]), \
             mock.patch("actions.sell_goods._sell_page", return_value=sold):
            res = act.work(GOAL, _state())
        self.assertIn("Bambara Groundnut", res.observed["sold"])

    def test_staging_records_nothing(self):
        """The defect this replaces: `sold` reporting what was STAGED, never revisited."""
        act, taps = _act(ctx.SELL_PAGE)
        good = types.SimpleNamespace(name="Pig", owned_qty=10, profit_per_unit=5,
                                     tap_x=1450, tap_y=314)
        with mock.patch("actions.sell_goods._sell_page", return_value=[good]), \
             mock.patch("actions.sell_goods._find_sell_commit", return_value=None):
            res = act.work(GOAL, _state())
        self.assertEqual(res.observed["sold"], [], "staging is not selling")
        self.assertEqual(res.observed["did"], "staged")


class TheStateBelongsToTheVisit(unittest.TestCase):

    def test_a_new_port_does_not_inherit_the_last_one_s_basket(self):
        act, _ = _act(ctx.SELL_PAGE)
        good = types.SimpleNamespace(name="Pig", owned_qty=10, profit_per_unit=5,
                                     tap_x=1450, tap_y=314)
        with mock.patch("actions.sell_goods._sell_page", return_value=[good]), \
             mock.patch("actions.sell_goods._find_sell_commit", return_value=None):
            act.work(GOAL, _state(port="London"))
            act._state.sold.append("Pig")
            res = act.work(GOAL, _state(port="Lisboa"))
        self.assertEqual(res.observed["sold"], [], "another port's sales are not ours")


class ItStillRefusesToBeSomewhereElse(unittest.TestCase):
    def test_not_in_a_market_hands_back(self):
        act, _ = _act(ctx.SELL_PAGE)
        res = act.work(GOAL, _state(where="sea"))
        self.assertEqual(res.status, UNRECOGNISED)
