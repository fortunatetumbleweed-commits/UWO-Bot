"""Gifts raise a village's amity to what a good takes, and are paid for with Friendship Tokens or with
blue gems up to a limit. Never with anything else."""
from types import SimpleNamespace as NS

import pytest

from brain import work_dialogs as wd
from brain.activities.gifting import AmityAtLeast, GiftingActivity
from brain.activities.village import Barter, VillageActivity
from brain.barter_at_a_grade import BarterAtAGrade
from brain.barter_command import parse_barter_command
from brain.barter_quantity import rounds_today
from brain.dispatcher import (BLOCKED, FINISHED, UNREAD, UNRECOGNISED, WORKING, ActivityResult)
from brain.village_context import (BARTER_PANEL_BLOCKED, BARTER_PANEL_NO_GOOD, BARTER_PANEL_READY,
                                   VILLAGE_TOP_MENU)
from vision.region_detectors.gifting import BLUE_GEM, RED_GEM, TOKEN, UNKNOWN, Gift, GiftingPage

STATE = NS(state="village", port=None, frame=object())


# ── one gift ─────────────────────────────────────────────────────────────────

class Page:
    """The Gifting page, and a question over it whenever a gift was chosen."""

    def __init__(self, monkeypatch, *gifts, grade="Neutral", points=60_000, gems=5_000):
        self.gifts = [Gift(f"button {n}", paid, price) for n, (paid, price) in enumerate(gifts)]
        self.grade, self.points, self.gems = grade, points, gems
        self.asked, self.tapped = False, []
        self.activity = GiftingActivity()
        monkeypatch.setattr(self.activity, "_page", lambda frame: (self.page(), []))
        monkeypatch.setattr("actions.ui.tap_element", self.tap)

    def page(self):
        return None if self.asked else GiftingPage(self.grade, self.points, tuple(self.gifts), self.gems)

    def tap(self, el, **_):
        self.tapped.append(el)
        self.asked = True

    def yes(self, to=100_000, grade="Friendly", paid=0):
        self.asked, self.points, self.grade, self.gems = False, to, grade, self.gems - paid

    def step(self, goal):
        return self.activity.work(goal, STATE)


def test_a_token_first_and_done_when_the_grade_is_read(monkeypatch):
    p, goal = Page(monkeypatch, (BLUE_GEM, 50), (TOKEN, 1)), AmityAtLeast("Friendly", "Dene Village", 100)
    assert p.step(goal).status == WORKING and p.tapped == ["button 1"]
    work = p.activity.work_in_hand
    assert work.paid_in == TOKEN and "No gems of any colour" in work.may_spend
    assert p.step(goal).status == UNRECOGNISED                  # the question is `work_dialogs`' to answer
    p.yes()
    res = p.step(goal)
    assert (res.status, res.observed["blue_gems_spent"]) == (FINISHED, 0) and work.done
    assert p.step(goal).status == FINISHED and len(p.tapped) == 1


@pytest.mark.parametrize("gifts, limit, says", [
    ([(BLUE_GEM, 50)], 0, "allows none"),
    ([(BLUE_GEM, 101)], 100, "101 blue gems"),
    ([(RED_GEM, 5)], 10_000, "RED GEM, which the bot does not pay"),
    ([(UNKNOWN, 5)], 10_000, "does not pay"),
    ([("ticket or ducats", 5)], 10_000, "does not pay"),
    ([(f"{TOKEN} and {BLUE_GEM}", 5)], 10_000, "does not pay"),
    ([], 10_000, "no gift can be given")])
def test_what_may_not_be_paid_is_refused(monkeypatch, gifts, limit, says):
    p = Page(monkeypatch, *gifts)
    res = p.step(AmityAtLeast("Friendly", "", limit))
    assert res.status == BLOCKED and says in res.detail and not p.tapped


def test_a_price_not_read_is_looked_at_again(monkeypatch):
    p = Page(monkeypatch, (BLUE_GEM, None))
    assert p.step(AmityAtLeast("Friendly", "", 100)).status == UNREAD and not p.tapped


def test_blue_gems_are_counted_over_several_gifts(monkeypatch):
    p, goal = Page(monkeypatch, (BLUE_GEM, 20), (BLUE_GEM, 40)), AmityAtLeast("Friendly", "", 50)
    res = p.step(goal)
    assert p.tapped == ["button 1"] and res.observed["blue_gems_spent"] == 40    # before it is confirmed
    p.yes(80_000, "Trusting", paid=40)
    p.gifts = [Gift("last", BLUE_GEM, 40)]
    res = p.step(goal)
    assert res.status == BLOCKED and "10 may still be spent" in res.detail
    assert res.observed["blue_gems_spent"] == 40


def test_a_gift_that_was_not_given_costs_nothing_and_is_tried_twice(monkeypatch):
    p, goal = Page(monkeypatch, (BLUE_GEM, 40)), AmityAtLeast("Friendly", "", 50)
    for _ in range(2):
        p.step(goal)
        p.asked = False
        assert p.step(goal).status == UNREAD                    # it may only not be drawn yet
    res = p.step(goal)
    assert res.status == BLOCKED and "change nothing" in res.detail
    assert len(p.tapped) == 2 and res.observed["blue_gems_spent"] == 0


def test_the_menu_is_opened_when_the_page_is_not_up(monkeypatch):
    a, tapped = GiftingActivity(), []
    items = {"Gifting": {"label": "Gifting", "is_locked": False, "is_selected": False}}
    monkeypatch.setattr(a, "_page", lambda frame: (None, ["parsed"]))
    monkeypatch.setattr("vision.region_detectors.left_menu.detect_left_menu", lambda *_, **__: items_menu)
    monkeypatch.setattr("actions.ui.tap_element", lambda el, **_: tapped.append(el["label"]))
    items_menu = NS(find=items.get)
    state = NS(state="village", frame=NS(width=2400, height=1080))
    assert a.work(AmityAtLeast("Friendly"), state).status == WORKING and tapped == ["Gifting"]
    items["Gifting"]["is_selected"] = True
    assert a.work(AmityAtLeast("Friendly"), state).status == UNREAD and tapped == ["Gifting"]


@pytest.mark.parametrize("label, kind, ok", [
    ("Yes", UNKNOWN, True), ("Yes", "ticket or ducats", True), ("Yes", RED_GEM, False),
    ("50", BLUE_GEM, True), ("50", UNKNOWN, False), ("50", RED_GEM, False)])
def test_the_question_may_not_change_the_currency(monkeypatch, label, kind, ok):
    monkeypatch.setattr("vision.region_detectors.gifting.currency_in", lambda f, box: kind)
    el = NS(label=label, x1=0, y1=0, x2=9, y2=9, element_type="button")
    pays = wd.WorkInHand("gift", "", "", paid_in=BLUE_GEM)
    assert wd.WorkDialogs._payable(pays, el, None) is ok
    assert wd.WorkDialogs._payable(wd.WorkInHand("talk", "", ""), el, None)      # other work is as before


# ── the barter hands back below the grade ────────────────────────────────────

def village(context, grade="Trusting", have=500, **kw):
    reading = NS(amity_grade=grade, amity_points=(80_000, 100_000), selected_good="Pipe", good="Pipe",
                 output_quantity=339, total_amity_change=9_999, rounds_remaining=3,
                 materials=[NS(label="Ebony", have=have, need=52)])
    played = []
    a = VillageActivity(context_fn=lambda s: context, read_panel_fn=lambda: reading, saw_fn=dict,
                        commit_fn=lambda: played.append(1) or {"ok": True}, open_rounds_fn=lambda: 3,
                        exchange_live_fn=lambda: False, recipe_fn=lambda g: {}, **kw)
    a._panel = lambda: NS(materials={}, rounds_remaining=3)
    return a, played


PIPE = Barter("Pipe", "Dene Village", needs_grade="Friendly")
AT = NS(state="village", port=None, frame=None)


@pytest.mark.parametrize("context", [BARTER_PANEL_READY, BARTER_PANEL_BLOCKED, BARTER_PANEL_NO_GOOD])
def test_below_the_grade_no_round_is_played(context):
    a, played = village(context)
    res = a.work(PIPE, AT)
    assert (res.status, res.observed["grade_lost"], played) == (FINISHED, "Trusting", [])


def test_at_the_grade_plain_rounds_only(monkeypatch):
    a, played = village(BARTER_PANEL_READY, grade="Friendly")
    monkeypatch.setattr(a, "_bulk_button", lambda: pytest.fail("a negotiation can cost the grade"))
    assert a.work(PIPE, AT).status == WORKING and played


def test_a_grade_not_read_is_no_reason_for_gifts():
    a, _ = village(BARTER_PANEL_BLOCKED, grade=None)
    assert a.work(PIPE, AT).status == UNREAD
    a, played = village(BARTER_PANEL_READY, grade="Fr1endly")
    assert a.work(PIPE, AT).status == WORKING and played


def test_no_gift_for_a_round_that_will_not_be_played():
    a, _ = village(BARTER_PANEL_BLOCKED, have=0)
    assert "grade_lost" not in a.work(PIPE, AT).observed
    a, _ = village(BARTER_PANEL_READY)
    res = a.work(Barter("Pipe", "Dene Village", needs_grade="Friendly", most_rounds=0), AT)
    assert res.status == FINISHED and "grade_lost" not in res.observed
    a, _ = village(BARTER_PANEL_READY)
    res = a.work(Barter("Pipe", "Dene Village", needs_grade="Friendly", leave_by=1.0), AT)
    assert res.status == FINISHED and "grade_lost" not in res.observed


@pytest.mark.parametrize("after, lost", [(1, True), (0, False), (None, False)])
def test_the_panel_closed_because_the_grade_fell(monkeypatch, after, lost):
    """The sixth of seven rounds brought it down to a grade with six: a gift opens the seventh."""
    a, _ = village(VILLAGE_TOP_MENU, open_panel_fn=lambda: "unavailable")
    monkeypatch.setattr(a, "_grade_on_the_menu", lambda: "Trusting")
    a.work(PIPE, AT)
    a._rounds_after = after
    assert ("grade_lost" in a.work(PIPE, AT).observed) is lost


def test_an_ordinary_barter_asks_nothing_about_the_grade():
    a, played = village(BARTER_PANEL_READY, grade="Neutral")
    assert a.work(Barter("Pipe", "Dene Village"), AT).status == WORKING and played


# ── the runner round the barter ──────────────────────────────────────────────

class Inner:
    status, reason, goal = "running", "", Barter("Pipe", "Dene Village", needs_grade="Friendly")

    def next_goal(self, result, state):
        if getattr(result, "status", None) == FINISHED:
            self.status = "done"
            return None
        return self.goal


def lost(rounds=0):
    return ActivityResult(FINISHED, {"rounds_committed": rounds, "grade_lost": "Trusting"})


def runner(**kw):
    kept = {}
    return BarterAtAGrade(Inner(), "Pipe", "Dene Village", "Friendly", note=kept.update, **kw), kept


def test_gifts_and_then_the_same_barter_again():
    r, kept = runner(blue_gems=100, spent=30)
    assert r.next_goal(None, AT) is Inner.goal
    assert r.next_goal(lost(2), AT) == AmityAtLeast("Friendly", "Dene Village", 70)
    r.next_goal(ActivityResult(WORKING, {"blue_gems_spent": 40}), AT)
    assert kept == {"made_some": True, "gift_gems": 70}
    assert r.next_goal(ActivityResult(FINISHED, {"blue_gems_spent": 40}), AT) is Inner.goal
    assert r.next_goal(lost(3), AT) == AmityAtLeast("Friendly", "Dene Village", 30)


@pytest.mark.parametrize("last, made, status, says", [
    (True, True, "done", "sailing with what was made"), (True, False, "failed", "still aboard"),
    (False, True, "failed", "still aboard")])
def test_gifts_refused(last, made, status, says):
    r, _ = runner(last=last)
    r.next_goal(None, AT)
    r.next_goal(lost(2 if made else 0), AT)
    assert r.next_goal(ActivityResult(BLOCKED, {}, "the command allows none"), AT) is None
    assert r.status == status and says in r.reason and "the command allows none" in r.reason


def test_a_panel_that_never_shows_the_grade_is_no_endless_gifting():
    r, _ = runner(last=False)
    r.next_goal(None, AT)
    for _ in range(2):
        assert isinstance(r.next_goal(lost(), AT), AmityAtLeast)
        assert r.next_goal(ActivityResult(FINISHED, {}), AT) is Inner.goal
    assert r.next_goal(lost(), AT) is None and r.status == "failed"


# ── the command and the count of rounds ──────────────────────────────────────

def test_the_limit_is_part_of_the_command():
    for text in ("barter Pipe at Dene Village over two days, and sail to Suez and sell at the bazaar, "
                 "carrying 12 days of supply, spending up to 1,500 blue gems on gifts",
                 "barter Pipe at Dene Village, spending up to 1500 blue gems"):
        cmd = parse_barter_command(text)
        assert (cmd.good, cmd.village, cmd.gift_gems) == ("Pipe", "Dene Village", 1500)
        assert parse_barter_command(cmd.describe()) == cmd
    assert parse_barter_command("barter Pipe at Dene Village").gift_gems == 0


def test_the_rounds_of_the_grade_the_gifts_bring():
    assert rounds_today(0, 5, "Neutral", "Friendly") == 7
    assert rounds_today(1, 5, "Neutral", "Trusting") == 5
    assert rounds_today(0, 5, "Neutral") == 7                   # as ever: what the rounds may open


def test_the_blue_sky_behind_the_top_bar_is_not_the_gem():
    """Live 2026-12-31: the 589 at the bar's right end, over blue sky, was read as the blue gems."""
    from PIL import Image, ImageDraw
    from vision.region_detectors.gifting import _blue_gems_held
    frame = Image.new("RGB", (2400, 1080), (40, 90, 200))
    draw = ImageDraw.Draw(frame)
    draw.ellipse((1870, 30, 1915, 70), fill=(200, 30, 40))                     # the red gem
    bar = [("589", 2020), ("1,288", 1921), ("44,665", 1747), ("244,435,097,136", 1431)]
    named = [(t, NS(x1=x, y1=31, x2=x + 90, y2=70, cx=x + 45, cy=50)) for t, x in bar]
    assert _blue_gems_held(frame, named) == 44665
    assert _blue_gems_held(frame, [n for n in named if n[0] != "44,665"]) is None
