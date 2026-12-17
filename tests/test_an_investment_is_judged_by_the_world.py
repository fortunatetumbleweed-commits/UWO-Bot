"""An investment run is judged by what the screen showed before and after — not replayed.

The rule (user, 2026-12-10; goal revised 2026-12-12): this port must hold >= 2,000 of our
investment points and fall by no more than 5% a week; deeds
first, as long as there are deeds, at any ducat balance; ducats only for what the deeds cannot
cover, and never below 10 billion. The recorded sessions show HOW to invest; these pin how the
bot tells whether it WORKED, and whether the money was spent the way the rule says.
"""
import unittest
from dataclasses import dataclass, field
from typing import Dict, Optional

from brain.invest_leg import COMMIT, LANDED, OPEN_DIALOG, Seen, Step, next_step, verify
from brain import investment
from brain.investment import (DEFAULT_TARGET, DUCAT_RESERVE, NOTHING_SPENT, RULE_BROKEN,
                              SHORT, SPENT_NOT_GAINED, STOPPED, SUCCESS, UNREADABLE,
                              plan_payment)

RICH = 200_997_099_816            # the balance in the 2026-12-09 recording
POOR = 9_000_000_000              # under the floor

# The payment and verdict cases below were written at a 1,000 target with the drop not yet part
# of the goal, so both are pinned: what they check is how the money is judged.
T = 1_000


def Reading(points, ducats, deeds=None, drop=5):
    return investment.Reading(points, ducats, deeds, drop)


def judge(before, after):
    return investment.judge(before, after, target=T)


class TheRuleItself(unittest.TestCase):

    def test_the_users_numbers(self):
        self.assertEqual(DEFAULT_TARGET, 2_000)
        self.assertEqual(investment.MAX_WEEKLY_DROP, 5)
        self.assertEqual(DUCAT_RESERVE, 10_000_000_000)

    def test_deeds_are_spent_below_the_ducat_floor(self):
        """As long as there are deeds, invest with deeds — the floor binds ducats only."""
        p = plan_payment(0, {"silver": 3}, ducats=POOR, target=T)
        self.assertEqual(p.certificates, {"silver": 1})
        self.assertTrue(p.reaches_target)

    def test_ducats_stop_at_the_floor(self):
        p = plan_payment(0, {}, ducats=DUCAT_RESERVE + 20_000_000,     # 400 points above it
                         target=T)
        self.assertEqual(p.points, 400)
        self.assertEqual(p.shortfall, 600)


class TheLegKeepsInvestingWithDeeds(unittest.TestCase):

    def test_an_unseen_inventory_is_looked_at_not_refused(self):
        """Below the floor the panel alone says 'nothing can pay' — but deeds are only shown
        in the dialog, so the answer is to open it and look."""
        p = plan_payment(200, {}, ducats=POOR)
        self.assertEqual(next_step(held=200, payment=p, deeds_known=False).action, OPEN_DIALOG)
        self.assertEqual(next_step(held=200, payment=p).action, "blocked")

    def test_the_deeds_that_exist_are_committed_even_short_of_target(self):
        """Three bronze and a purse at the floor: 60 points is all the rules allow. Commit it."""
        p = plan_payment(200, {"bronze": 3}, ducats=POOR)
        self.assertEqual((p.certificates, p.ducats), ({"bronze": 3}, 0))
        dialog = _dialog(bronze=(3, 3), total_after=261)
        s = next_step(held=None, payment=p, dialog=dialog)
        self.assertEqual((s.action, s.expect), (COMMIT, 261))

    def test_a_short_commit_lands_on_what_it_promised(self):
        v, _ = verify(Step(COMMIT, expect=261), Seen(modal=False, held=261))
        self.assertEqual(v, LANDED)

    def test_a_silver_top_up_from_999_is_not_an_overshoot(self):
        """Deeds first means a silver clears a port at 999 to 2,999 — within the bound."""
        p = plan_payment(999, {"silver": 1}, ducats=RICH, target=T)
        s = next_step(held=None, payment=p, target=T,
                      dialog=_dialog(silver=(1, 1), total_after=3_000))
        self.assertEqual(s.action, COMMIT)


class TheRunIsJudged(unittest.TestCase):

    def test_the_recorded_deed_only_run_succeeded(self):
        """2026-12-09: TaylorFP 1,000 -> 3,000, one silver (10 -> 9), ducats untouched."""
        j = judge(Reading(1_000, RICH, {"silver": 10}), Reading(3_000, RICH))
        self.assertEqual(j.verdict, SUCCESS, j.why)

    def test_a_port_already_at_target_is_success_with_nothing_spent(self):
        j = judge(Reading(1_200, RICH), Reading(1_200, RICH))
        self.assertEqual(j.verdict, SUCCESS)
        self.assertIn("already", j.why)

    def test_ducats_instead_of_held_deeds_breaks_the_rule(self):
        """The goal is met, and it is still not a success: the silver should have paid."""
        j = judge(Reading(0, RICH, {"silver": 2}), Reading(1_000, RICH - 1_000 * 50_000))
        self.assertEqual(j.verdict, RULE_BROKEN)
        self.assertIn("deeds", j.why)

    def test_the_pre_filled_50000_beside_a_covering_deed_is_allowed(self):
        """The dialog opens with it, and it is left there (user, 2026-12-17)."""
        j = judge(Reading(0, RICH, {"silver": 2}), Reading(2_001, RICH - 50_000))
        self.assertEqual(j.verdict, SUCCESS, j.why)

    def test_it_is_allowed_below_the_floor_beside_a_deed_and_not_alone(self):
        j = judge(Reading(0, POOR, {"silver": 2}), Reading(2_001, POOR - 50_000))
        self.assertEqual(j.verdict, SUCCESS, j.why)
        j = judge(Reading(999, POOR, {}), Reading(1_000, POOR - 50_000))
        self.assertEqual(j.verdict, RULE_BROKEN)
        self.assertIn("floor", j.why)

    def test_more_than_that_beside_a_covering_deed_breaks_the_rule(self):
        j = judge(Reading(0, RICH, {"silver": 2}), Reading(2_002, RICH - 100_000))
        self.assertEqual(j.verdict, RULE_BROKEN)
        self.assertIn("100,000", j.why)

    def test_ducats_spent_through_the_floor_breaks_the_rule(self):
        before = DUCAT_RESERVE + 10_000_000
        j = judge(Reading(0, before, {}), Reading(1_000, before - 50_000_000))
        self.assertEqual(j.verdict, RULE_BROKEN)
        self.assertIn("floor", j.why)

    def test_deeds_then_ducats_for_the_rest_is_success(self):
        j = judge(Reading(0, RICH, {"bronze": 3}), Reading(1_000, RICH - 940 * 50_000))
        self.assertEqual(j.verdict, SUCCESS, j.why)

    def test_no_deeds_and_a_purse_at_the_floor_is_a_stop_not_a_failure(self):
        j = judge(Reading(200, POOR, {}), Reading(200, POOR))
        self.assertEqual(j.verdict, STOPPED)

    def test_deeds_used_up_below_the_floor_is_a_stop(self):
        j = judge(Reading(200, POOR, {"bronze": 3}), Reading(260, POOR))
        self.assertEqual(j.verdict, STOPPED)

    def test_nothing_spent_with_means_to_pay_is_not_a_stop(self):
        j = judge(Reading(200, RICH, {"silver": 1}), Reading(200, RICH))
        self.assertEqual(j.verdict, NOTHING_SPENT)

    def test_partial_progress_with_means_left_is_short(self):
        j = judge(Reading(0, RICH, {"bronze": 3}), Reading(60, RICH))
        self.assertEqual(j.verdict, SHORT)

    def test_ducats_gone_without_the_points_is_spent_not_gained(self):
        j = judge(Reading(0, RICH, {}), Reading(10, RICH - 1_000 * 50_000))
        self.assertEqual(j.verdict, SPENT_NOT_GAINED)

    def test_a_missing_reading_is_no_verdict(self):
        self.assertEqual(judge(Reading(None, RICH), Reading(1_000, RICH)).verdict, UNREADABLE)

    def test_unread_deeds_leave_the_deeds_rule_unchecked_not_passed(self):
        j = judge(Reading(0, RICH), Reading(1_000, RICH - 1_000 * 50_000))
        self.assertEqual(j.verdict, SUCCESS)
        self.assertTrue(j.unchecked)


@dataclass
class _Row:
    entered: Optional[int]
    available: Optional[int]


@dataclass
class _Dialog:
    total_after: Optional[int] = None
    rows: Dict[str, _Row] = field(default_factory=dict)

    def row(self, name):
        for k, v in self.rows.items():
            if k.lower().startswith(name.strip().lower()):
                return v
        return None


def _dialog(bronze=(0, 0), silver=(0, 0), total_after=None, regular=0):
    return _Dialog(total_after=total_after,
                   rows={"Regular Investment": _Row(regular, 9_308_000_000),
                         "Bronze Share Certificate": _Row(*bronze),
                         "Silver Share Certificate": _Row(*silver),
                         "Gold Share Certificate": _Row(0, 0)})


if __name__ == "__main__":
    unittest.main()


class TheDeedsAreReadWhateverTheDialogCallsThem(unittest.TestCase):
    """2026-12-09's dialog named its rows `... Exploration Sponsorship Letter`; the reader
    knew only `... Share Certificate` and saw no deeds at all — so neither the plan nor the
    deeds-first check could see them. Parse taken from that recording's frame_0007."""

    def test_sponsorship_letters_are_deeds(self):
        from types import SimpleNamespace as E
        from vision.region_detectors.invest_dialog import read_invest_dialog
        els = [E(label="Regular Investment", x1=787, y1=301, x2=1089, y2=343),
               E(label="50,000/9,308,000,000", x1=1081, y1=345, x2=1451, y2=410),
               E(label="Silver Exploration Sponsorship Letter", x1=787, y1=614, x2=1353, y2=657),
               E(label="1/10", x1=1078, y1=675, x2=1447, y2=737),
               E(label="Gold Exploration Sponsorship Letter", x1=788, y1=777, x2=1336, y2=827)]
        d = read_invest_dialog(els)
        silver = d.row("Silver")
        self.assertIsNotNone(silver)
        self.assertEqual((silver.entered, silver.available), (1, 10))
        self.assertEqual(d.row("Regular").available, 9_308_000_000)

    def _season(self, bronze, silver, gold, worth=("1,000,000", "100,000,000", "1,000,000,000")):
        """Syracuse on 2026-12-16, with these names printed on the three deed rows."""
        from types import SimpleNamespace as E
        from vision.region_detectors.invest_dialog import read_invest_dialog
        els = [E(label="Regular Investment", x1=787, y1=301, x2=1089, y2=343),
               E(label="0/100,000,000,000", x1=1081, y1=345, x2=1451, y2=410)]
        for i, (name, value, has) in enumerate(zip((bronze, silver, gold), worth,
                                                   ("0/4,474", "1/309", "0/2"))):
            y = 168 * i
            els += [E(label=f"{value} will be", x1=1420, y1=434 + y, x2=1660, y2=468 + y),
                    E(label=name, x1=787, y1=447 + y, x2=1372, y2=489 + y),
                    E(label="invested per page:", x1=1400, y1=476 + y, x2=1610, y2=510 + y),
                    E(label=has, x1=1078, y1=510 + y, x2=1447, y2=572 + y)]
        return read_invest_dialog([e for e in els if e.label and not e.label.startswith(" ")])

    def test_next_seasons_names_do_not_matter_the_value_does(self):
        for names in (("Bronze Shipbuilding Bond", "Silver Shipbuilding Bond", "Gold Bond"),
                      ("Small Royal Grant", "Royal Grant", "Great Royal Grant"),
                      ("Gold Letter", "Bronze Letter", "Silver Letter"), ("", "", "")):
            d = self._season(*names)
            self.assertEqual({k: (r.entered, r.available) for k, r in d.rows.items()},
                             {"Regular Investment": (0, 100_000_000_000), "Bronze": (0, 4_474),
                              "Silver": (1, 309), "Gold": (0, 2)}, names)

    def test_a_deed_worth_something_new_is_nobodys_bronze(self):
        d = self._season("Bronze Letter", "Silver Letter", "Gold Letter",
                         worth=("5,000,000", "100,000,000", "1,000,000,000"))
        self.assertIsNone(d.row("Bronze"))
        self.assertEqual(d.row("Deed of 5,000,000").available, 4_474)

    def test_a_value_not_read_leaves_it_to_the_name(self):
        d = self._season("Bronze Letter", "Silver Letter", "Gold Letter", worth=("", "1,00", ""))
        self.assertEqual((d.row("Bronze").available, d.row("Silver").available), (4_474, 309))

    def test_the_values_are_the_ones_the_plan_is_made_from(self):
        from brain.investment import CERTIFICATES, DUCATS_PER_POINT
        from vision.region_detectors.invest_dialog import _DEED_OF
        self.assertEqual({v.lower(): k // DUCATS_PER_POINT for k, v in _DEED_OF.items()},
                         dict(CERTIFICATES))

    def test_a_price_line_is_not_a_deed_row(self):
        from vision.region_detectors.invest_dialog import _row_name
        self.assertIsNone(_row_name("Bronze 1,000,000 will be"))
        self.assertIsNotNone(_row_name("Bronze Exploration Sponsorship Letter"))
        self.assertIsNotNone(_row_name("Gold Share Certificate"))


class TheCropsAreReadInRGB(unittest.TestCase):
    """The screencap is RGBA; parsed as RGBA the bar's `3,000 (+2,000)` came back `30,001`
    (live 2026-12-11), so every crop the dialog reader re-reads is handed over as RGB."""

    def test_both_crop_reads_hand_the_parser_rgb(self):
        from types import SimpleNamespace as E
        from unittest import mock
        from PIL import Image
        from vision.region_detectors import invest_dialog as idg
        seen = []

        def parse(img):
            seen.append(img.mode)
            return []
        frame = Image.new("RGBA", (2400, 1080))
        items = [(863, 654, "Investment Point", (654, 864, 902, 896)),
                 (863, 1207, "Total Investment", (1207, 863, 1470, 899))]
        with mock.patch("vision.omniparser.parse_fast_cached", parse):
            idg._total_from_crop(frame, items)
            idg._field_from_crop(frame, (1078, 508, 1448, 572))
        self.assertEqual(set(seen), {"RGB"})
        self.assertGreaterEqual(len(seen), 2)


class AMalformedTotalIsNotRead(unittest.TestCase):
    """`3,000 (+2,000)` came back `3,0001+2,000` — the badge edge read as a 1 — i.e. 30,001.
    A four-digit group is not a number the game prints, so it is not taken."""

    def test_a_four_digit_group_is_left_to_the_crop(self):
        from types import SimpleNamespace as E
        from vision.region_detectors.invest_dialog import read_invest_dialog
        els = [E(label="Investment Point", x1=654, y1=864, x2=902, y2=896),
               E(label="3,0001+2,000", x1=1016, y1=866, x2=1194, y2=898),
               E(label="Total Investment", x1=1207, y1=865, x2=1471, y2=901)]
        self.assertIsNone(read_invest_dialog(els).total_after)

    def test_a_well_formed_total_is_read(self):
        from types import SimpleNamespace as E
        from vision.region_detectors.invest_dialog import read_invest_dialog
        els = [E(label="Investment Point", x1=654, y1=864, x2=902, y2=896),
               E(label="3,000/+2,000", x1=1016, y1=866, x2=1194, y2=898),
               E(label="Total Investment", x1=1207, y1=865, x2=1471, y2=901)]
        d = read_invest_dialog(els)
        self.assertEqual((d.total_after, d.gain), (3_000, 2_000))


class AHalfReadFigureIsReadAgainAtAnotherSize(unittest.TestCase):
    """Live 2026-12-12 at Jolo: the 3x crop of `2,000 +1,000` parsed as `2,000` `+1,` on four
    looks running, read as a gain of 1, and stopped a correct payment."""

    def _read(self, by_look):
        from types import SimpleNamespace as E
        from unittest import mock
        from PIL import Image
        from vision.region_detectors import invest_dialog as idg
        looks = iter(by_look)

        def parse(_img):
            return [E(label=t, x1=i * 100) for i, t in enumerate(next(looks))]
        items = [(863, 653, "Investment Point", (653, 863, 903, 899)),
                 (863, 1207, "Total Investment", (1207, 863, 1470, 899))]
        with mock.patch("vision.omniparser.parse_fast_cached", parse):
            return idg._total_from_crop(Image.new("RGB", (2400, 1080)), items)

    def test_a_dropped_last_group(self):
        self.assertEqual(self._read([["2,000", "+1,"], ["P2,000/+1,000|"]]), (2_000, 1_000))

    def test_the_badge_edge_inside_the_figure(self):
        self.assertEqual(self._read([["29,003", "+20,(", "001"]]), (29_003, 20_001))

    def test_never_well_formed_is_not_read(self):
        self.assertEqual(self._read([["2,000", "+1,"]] * 3), (None, None))
