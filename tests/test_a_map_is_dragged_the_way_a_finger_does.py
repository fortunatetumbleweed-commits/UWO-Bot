"""The world map is dragged along a bent line, not a straight one (user, 2026-12-17)."""
import math
import unittest

from actions.adb_actions import _finger_path


class AFingerDoesNotDrawAStraightLine(unittest.TestCase):
    def test_it_bends_and_still_ends_where_it_was_sent(self):
        for to in ((1400, 540), (1000, 310), (1000, 770), (595, 425)):
            for _ in range(50):
                path = _finger_path(1000, 540, *to)
                self.assertEqual((path[0], path[-1]), ((1000, 540), to))
                dx, dy = to[0] - 1000, to[1] - 540
                length = math.hypot(dx, dy)
                off = max(abs((x - 1000) * dy - (y - 540) * dx) / length for x, y in path)
                self.assertTrue(0.025 * length < off < 0.13 * length, (off, length))

    def test_no_two_are_the_same(self):
        self.assertEqual(len({tuple(_finger_path(1000, 540, 1400, 540)) for _ in range(50)}), 50)

    def test_it_is_slow_at_both_ends(self):
        path = _finger_path(1000, 540, 1400, 540)
        steps = [b[0] - a[0] for a, b in zip(path, path[1:])]
        self.assertGreater(max(steps), 3 * max(steps[0], steps[-1]))


if __name__ == "__main__":
    unittest.main()
