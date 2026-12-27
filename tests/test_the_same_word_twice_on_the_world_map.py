"""The world map's overlay-mode cluster, where `Invest` means two different things.

With the flyout open the word is on screen twice and the two do OPPOSITE things: the flyout
option SELECTS the mode, the white selector below merely OPENS the flyout. Tapping by label
is a coin flip between them, and the map draws investment pills only in one of the outcomes.

Colour separates them with nothing in between. Measured on a live frame:

    selected flyout option      68.7% gold,    0% white
    the five other options       0.0% gold,    0% white
    the selector and fixtures    0.0% gold, 72.8-75.8% white

The layout those numbers came from, in full-frame coordinates:

              col1 (352-547)      col2 (544-733)       col3 (726-921)
    y797-854  Limited Area        Monopolizing Guild   Invest    <- GOLD
    y861-917  Enemy Company LV    Company LV           Seaworthiness
    y911-968  None                Momentum             Ice Breaking
    y974-1043 Invest  <- WHITE, the selector     (My Location at x154, same row)
"""
from __future__ import annotations

import types
import unittest

import numpy as np
from PIL import Image

from vision.region_detectors.map_mode import read_map_mode

# THE FILL, NOT THE MEAN. A box's mean colour is dragged down by the dark TEXT in it — the
# selector means rgb(210,212,211) while its actual fill is rgb(240,244,248) — so a fixture
# painted with the mean fails a test written against the fill, and the first version of this
# file did exactly that. These are the fills, measured over the qualifying pixels only.
GOLD = (243, 213, 67)       # the selected option
WHITE = (240, 244, 248)     # the selector, My Location, Trade Event Schedule
GREY = (167, 159, 150)      # the five unselected options — neither gold nor white
MAP = (120, 130, 100)       # map background

# The live cluster, measured 2026-10-06.
SELECTOR = (352, 974, 546, 1043)
MY_LOCATION = (154, 977, 348, 1042)
SCHEDULE = (154, 899, 348, 968)
OPTIONS = {
    "Invest":             (726, 796, 921, 854),     # the gold one
    "Limited Area":       (354, 797, 547, 853),
    "Monopolizing Guild": (546, 807, 727, 843),
    "Enemy Company LV":   (352, 862, 545, 916),
    "Company LV":         (544, 863, 731, 917),
    "Seaworthiness":      (727, 861, 921, 917),
    "None":               (352, 911, 547, 968),
    "Momentum":           (542, 912, 733, 967),
    "Ice Breaking":       (728, 913, 920, 968),
}


def _el(label, box):
    x1, y1, x2, y2 = box
    return types.SimpleNamespace(label=label, x1=x1, y1=y1, x2=x2, y2=y2)


def _frame(painted):
    """A 2400x1080 map with `painted` = [(box, colour)] filled in."""
    arr = np.zeros((1080, 2400, 3), dtype=np.uint8)
    arr[:, :] = MAP
    for (x1, y1, x2, y2), colour in painted:
        arr[y1:y2, x1:x2] = colour
    return Image.fromarray(arr)


def _open_flyout(selector_label="Invest", selected="Invest"):
    painted = [(SELECTOR, WHITE), (MY_LOCATION, WHITE), (SCHEDULE, WHITE)]
    els = [_el(selector_label, SELECTOR), _el("My Location", MY_LOCATION),
           _el("Trade Event Schedule", SCHEDULE)]
    for name, box in OPTIONS.items():
        painted.append((box, GOLD if name == selected else GREY))
        els.append(_el(name, box))
    return _frame(painted), els


class TestTheModeCluster(unittest.TestCase):

    def test_the_gold_one_is_the_option_and_the_white_one_is_the_selector(self):
        """The trap: `Invest` twice. They must not come back as the same control."""
        frame, els = _open_flyout()
        m = read_map_mode(frame, els)
        self.assertEqual(m.selector_box, SELECTOR)
        self.assertEqual(m.option_box("Invest"), OPTIONS["Invest"])
        self.assertNotEqual(m.option_box("Invest"), m.selector_box)

    def test_the_live_layout_reads_nine_modes(self):
        frame, els = _open_flyout()
        m = read_map_mode(frame, els)
        self.assertTrue(m.flyout_open)
        self.assertEqual(set(m.options), set(OPTIONS))
        self.assertEqual(m.current, "Invest")
        self.assertEqual(m.selected_option, "Invest")
        self.assertTrue(m.is_mode("invest"))         # case does not matter

    def test_the_map_behind_the_cluster_is_not_a_mode(self):
        """A lower-left REGION also catches port labels, pills and the Android status bar.

        Anchoring the flyout to the selector is what keeps them out — these all sit outside
        the three-column span, or below the selector entirely.
        """
        frame, els = _open_flyout()
        els += [_el("Quelimane", (970, 980, 1145, 1025)),
                _el("43", (994, 1028, 1060, 1080)),
                _el("Wi-Fi", (138, 1050, 198, 1076)),
                _el("16.38", (40, 1052, 102, 1076))]
        m = read_map_mode(frame, els)
        self.assertEqual(set(m.options), set(OPTIONS))

    def test_a_shut_flyout_still_says_which_mode_is_in_force(self):
        """The selector's label answers in BOTH states — that is why it is the authority."""
        frame = _frame([(SELECTOR, WHITE), (MY_LOCATION, WHITE), (SCHEDULE, WHITE)])
        els = [_el("Invest", SELECTOR), _el("My Location", MY_LOCATION),
               _el("Trade Event Schedule", SCHEDULE)]
        m = read_map_mode(frame, els)
        self.assertFalse(m.flyout_open)
        self.assertEqual(m.options, {})
        self.assertEqual(m.current, "Invest")
        self.assertTrue(m.is_mode("Invest"))

    def test_my_location_is_not_mistaken_for_the_selector(self):
        """Both are white and share the bottom row; the selector is the RIGHT-hand one."""
        frame, els = _open_flyout()
        m = read_map_mode(frame, els)
        self.assertEqual(m.current, "Invest")
        self.assertNotEqual(m.current, "My Location")

    def test_the_selector_label_is_not_assumed_to_be_invest(self):
        """It is whatever mode is in force — the fingerprint data records a `Filter` too."""
        frame, els = _open_flyout(selector_label="Filter", selected="None")
        m = read_map_mode(frame, els)
        self.assertEqual(m.current, "Filter")
        self.assertEqual(m.selected_option, "None")
        self.assertFalse(m.is_mode("Invest"))
        self.assertEqual(m.option_box("Invest"), OPTIONS["Invest"])   # still tappable

    def test_an_empty_frame_reads_as_nothing_rather_than_raising(self):
        m = read_map_mode(_frame([]), [])
        self.assertIsNone(m.current)
        self.assertIsNone(m.selector_box)
        self.assertFalse(m.flyout_open)

    def test_an_element_without_coordinates_blinds_nothing(self):
        """One bad element turned a rail detector into 'no rail' once. Not again."""
        frame, els = _open_flyout()
        els.insert(0, types.SimpleNamespace(label="junk", x1=None, y1=None, x2=None, y2=None))
        m = read_map_mode(frame, els)
        self.assertEqual(m.current, "Invest")
        self.assertEqual(len(m.options), 9)


class ThePlaceBesideMyLocation(unittest.TestCase):
    def _read(self, my_location, *others):
        frame = _frame([(MY_LOCATION, WHITE), (SELECTOR, WHITE)] + [(b, WHITE) for _, b in others])
        return read_map_mode(frame, [_el("My Location", my_location)]
                             + [_el(label, box) for label, box in others])

    def test_boxes_drawn_into_each_other_are_still_two_buttons(self):
        # Suva 2026-12-26, frame 2041: Hobart's icon showed through between the two, and the run
        # ended on "the map's mode selector is not readable".
        mode = self._read((154, 976, 352, 1041), ("Invest", (339, 977, 546, 1040)))
        self.assertTrue(mode.is_mode("Invest"))

    def test_a_ports_white_flag_further_along_is_not_the_selector(self):
        mode = self._read(MY_LOCATION, ("Venezia", (560, 985, 640, 1035)))
        self.assertIsNone(mode.selector_box)


if __name__ == "__main__":
    unittest.main()
