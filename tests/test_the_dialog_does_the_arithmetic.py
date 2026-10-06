"""The invest dialog states what it will buy, and that is the gate on committing.

`brain.investment` decides an amount from the certificate denominations. But a plan is
arithmetic and arithmetic can be wrong about the world. The dialog recomputes the result from
what is ACTUALLY entered and prints it:

    Investment Point   1          Total Investment   50,000

so the leg sets the fields, reads this back, and commits only when the GAME agrees. The check
is performed by the authority rather than by us.

It matters because the dialog opens PRE-FILLED with the Regular Investment minimum — 50,000
ducats for 1 point — so its commit button is live the moment it appears. Live 2026-10-06 a
probe pressed it and bought exactly one point. Reading the bar first turns that from a silent
wrong answer into a refusal.

Both frames below are real: `step5` is the dialog after a scroll, `step4` the same dialog
where OmniParser DID NOT EMIT the point value at all.
"""
from __future__ import annotations

import types
import unittest

from vision.region_detectors.invest_dialog import read_invest_dialog


def _el(label, box):
    x1, y1, x2, y2 = box
    return types.SimpleNamespace(label=label, x1=x1, y1=y1, x2=x2, y2=y2)


# Measured on the live dialog, 2026-10-06.
BAR_POINT = ("Investment Point", (709, 861, 959, 897))
BAR_P1 = ("P1", (1148, 864, 1198, 896))             # the trophy glyph OCRs as a letter
BAR_TOTAL = ("Total Investment", (1221, 863, 1484, 899))
BAR_DUCATS = ("50,000", (1593, 863, 1693, 899))

ROWS = [("Bronze Share Certificate", (837, 367, 1205, 403)),
        ("0/1,651", (1079, 426, 1447, 489)),
        ("Silver Share Certificate", (835, 527, 1169, 563)),
        ("0/0", (1240, 614, 1292, 644)),
        ("Gold Share Certificate", (835, 703, 1169, 739)),
        ("0/8", (1081, 762, 1451, 826))]


def _dialog(bar):
    return [_el(l, b) for l, b in ROWS + bar]


class TestTheReadback(unittest.TestCase):

    def test_it_reads_what_the_game_says_it_will_buy(self):
        d = read_invest_dialog(_dialog([BAR_POINT, BAR_P1, BAR_TOTAL, BAR_DUCATS]))
        self.assertEqual(d.points, 1)          # `P1` — digits extracted, not matched
        self.assertEqual(d.ducats, 50_000)

    def test_the_gate_opens_only_on_agreement(self):
        d = read_invest_dialog(_dialog([BAR_POINT, BAR_P1, BAR_TOTAL, BAR_DUCATS]))
        self.assertTrue(d.buys(1))
        self.assertFalse(d.buys(1_914), "a dialog still at its default must not pass the plan")

    def test_an_unread_value_refuses_rather_than_reaching_past_a_label(self):
        """The real failure: OmniParser emitted no `P1`, so scanning rightwards for the first
        element containing digits found `50,000` — Total Investment's value — and reported it
        as the point count. Confidently wrong is the worst kind."""
        d = read_invest_dialog(_dialog([BAR_POINT, BAR_TOTAL, BAR_DUCATS]))
        self.assertIsNone(d.points)
        self.assertNotEqual(d.points, 50_000)
        self.assertEqual(d.ducats, 50_000, "the other value is still readable")
        self.assertFalse(d.buys(50_000))
        self.assertFalse(d.buys(1))

    def test_the_rows_carry_what_is_entered_and_what_is_held(self):
        d = read_invest_dialog(_dialog([BAR_POINT, BAR_P1, BAR_TOTAL, BAR_DUCATS]))
        bronze = d.row("bronze")
        self.assertEqual((bronze.entered, bronze.available), (0, 1_651))
        self.assertEqual(d.row("gold").available, 8)

    def test_a_row_the_player_cannot_use_is_still_read(self):
        """Silver is greyed out at 0/0 — held none. It must read as zero available, not as
        missing, because `0 available` is why the planner reaches for bronze instead."""
        d = read_invest_dialog(_dialog([BAR_POINT, BAR_P1, BAR_TOTAL, BAR_DUCATS]))
        silver = d.row("silver")
        self.assertIsNotNone(silver, "a disabled row is still a row")
        self.assertEqual(silver.available, 0)

    def test_the_field_box_is_where_the_keypad_opens(self):
        """The leg taps the field between - and + to raise the standard amount prompt."""
        d = read_invest_dialog(_dialog([BAR_POINT, BAR_P1, BAR_TOTAL, BAR_DUCATS]))
        self.assertEqual(d.row("bronze").field_box, (1079, 426, 1447, 489))

    def test_nothing_readable_is_not_an_exception(self):
        d = read_invest_dialog([])
        self.assertIsNone(d.points)
        self.assertEqual(d.rows, {})
        self.assertFalse(d.buys(0), "even zero must not pass on an unread dialog")

    def test_an_element_without_coordinates_blinds_nothing(self):
        els = _dialog([BAR_POINT, BAR_P1, BAR_TOTAL, BAR_DUCATS])
        els.insert(0, types.SimpleNamespace(label="junk", x1=None, y1=None, x2=None, y2=None))
        self.assertEqual(read_invest_dialog(els).points, 1)


if __name__ == "__main__":
    unittest.main()
