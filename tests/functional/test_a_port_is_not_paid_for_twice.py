"""Sofala, live 2026-12-13: one silver deed was staged and would have done the whole job. Its row
turned green, the parse returned the field as a box with no text, and "not read" was taken for
"none left". The plan became 99.8M ducats, and both were paid.

Three things each stop it alone: the field is read, ducats wait for both deed rows, and the
dialog's own total must be the plan's."""
import unittest
from pathlib import Path

from brain.invest_leg import COMMIT, SET_AMOUNT, SET_MIN, UNREADABLE, next_step
from brain.investment import plan_payment

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"
_STAGED = _FRAMES / "invest_silver_staged.png"
_BOTH = _FRAMES / "invest_silver_and_ducats_staged.png"
_NONE_LEFT = _FRAMES / "invest_no_deeds_left.png"
_NONE_WHOLE = _FRAMES / "invest_no_field_read_whole.png"
_ICON_FIELD = _FRAMES / "invest_ducats_field_icon.png"
_ANOTHER_SEASON = _FRAMES / "invest_alliance_credit_april.png"
DUCATS = 202_802_124_339


def _read(path):
    from PIL import Image
    from vision.omniparser import parse_fast_cached
    from vision.region_detectors.invest_dialog import read_invest_dialog
    img = Image.open(path).convert("RGB")
    return read_invest_dialog(list(parse_fast_cached(img)), frame=img)


def _without(dialog, name):
    from dataclasses import replace
    return replace(dialog, rows={k: v for k, v in dialog.rows.items()
                                 if not k.lower().startswith(name)})


def _step(dialog, inventory):
    plan = plan_payment(4, inventory, ducats=DUCATS, target=2_000)
    return next_step(held=None, payment=plan, dialog=dialog, target=2_000, need=1_996,
                     held_before=4)


@unittest.skipUnless(_STAGED.exists() and _BOTH.exists(), "captured frames not present")
class APortIsNotPaidForTwice(unittest.TestCase):
    def test_the_green_row_and_the_grey_one_are_read(self):
        d = _read(_STAGED)
        self.assertEqual((d.row("Silver").entered, d.row("Silver").available), (1, 2))
        self.assertEqual((d.row("Bronze").entered, d.row("Bronze").available), (0, 0))

    def test_so_the_next_step_pays_with_the_silver(self):
        """Beside the 50,000 ducats the dialog opens with, which stay (user, 2026-12-17)."""
        step = _step(_read(_STAGED), {"silver": 2, "bronze": 0})
        self.assertEqual((step.action, step.expect), (COMMIT, 2_005))

    def test_an_unread_deed_row_is_looked_at_again_never_paid_around(self):
        for row in ("silver", "bronze"):
            step = _step(_without(_read(_STAGED), row), {})
            self.assertEqual(step.action, UNREADABLE, row)

    def test_a_total_nobody_planned_is_not_committed(self):
        """Even believing there are no deeds: the dialog says 4,000 and the plan is 2,000."""
        from dataclasses import replace
        d = _read(_BOTH)
        silver = next(k for k in d.rows if k.startswith("Silver"))
        d = replace(d, rows={**d.rows, silver: replace(d.rows[silver], entered=0, available=0)})
        step = _step(d, {})
        self.assertEqual(step.action, UNREADABLE)
        self.assertIn("something else is filled in", step.why)

    def test_both_staged_is_put_right(self):
        step = _step(_read(_BOTH), {"silver": 2, "bronze": 0})
        self.assertIn(step.action, (SET_MIN, SET_AMOUNT))
        self.assertEqual((step.row, step.amount), ("Regular", 0))

    @unittest.skipUnless(_NONE_LEFT.exists(), "captured frame not present")
    def test_with_both_deed_rows_read_empty_the_ducats_are_allowed(self):
        """Quelimane, after its last silver: 0/0 twice is a reading, so ducats may pay."""
        d = _read(_NONE_LEFT)
        self.assertEqual((d.row("Bronze").available, d.row("Silver").available), (0, 0))
        step = _step(d, {"silver": 0, "bronze": 0})
        self.assertEqual((step.action, step.row, step.amount),
                         (SET_AMOUNT, "Regular", 99_800_000))

    @unittest.skipUnless(_NONE_WHOLE.exists(), "captured frame not present")
    def test_a_row_is_found_when_every_field_needed_a_closer_look(self):
        """Sierra Leone: the parse read no field whole and gave silver's no box at all."""
        d = _read(_NONE_WHOLE)
        self.assertEqual([(d.row(r).entered, d.row(r).available)
                          for r in ("Regular", "Bronze", "Silver")],
                         [(99_800_000, 10_840_000_000), (0, 0), (0, 0)])

    @unittest.skipUnless(_ICON_FIELD.exists(), "captured frame not present")
    def test_a_field_one_size_cannot_read_is_read_at_another(self):
        """Willemstad: the ducats field was a box with no text, also in the crop at 3x."""
        d = _read(_ICON_FIELD)
        self.assertEqual((d.row("Regular").entered, d.row("Regular").available),
                         (57_500_000, 100_000_000_000))
        self.assertEqual((d.row("Silver").available, d.total_after), (0, 2_000))

    @unittest.skipUnless(_ANOTHER_SEASON.exists(), "captured frame not present")
    def test_another_seasons_deeds_are_known_by_what_they_are_worth(self):
        """April 2026: `Alliance Bronze Credit`, neither a certificate nor a letter. Read by name
        there were no deeds, and the Bronze field was taken for the ducats'. The Gold field is
        below the edge of the list, so Gold is rightly absent."""
        from dataclasses import replace
        d = _read(_ANOTHER_SEASON)
        self.assertEqual({k: (r.entered, r.available) for k, r in d.rows.items()},
                         {"Regular Investment": (50_000, 100_000_000), "Bronze": (0, 0),
                          "Silver": (0, 0)})
        held = replace(d, rows={**d.rows, "Bronze": replace(d.rows["Bronze"], available=1_500)})
        step = _step(held, {"silver": 0, "bronze": 1_500})
        self.assertEqual((step.action, step.row, step.amount), (SET_AMOUNT, "Bronze", 100))


if __name__ == "__main__":
    unittest.main()
