import unittest

from mathx import clamp


class Acceptance(unittest.TestCase):
    def test_inside(self) -> None:
        self.assertEqual(clamp(5, 0, 10), 5)

    def test_below_and_above(self) -> None:
        self.assertEqual(clamp(-1, 0, 10), 0)
        self.assertEqual(clamp(11, 0, 10), 10)

    def test_bounds_are_inclusive(self) -> None:
        self.assertEqual(clamp(0, 0, 10), 0)
        self.assertEqual(clamp(10, 0, 10), 10)

    def test_inverted_bounds(self) -> None:
        with self.assertRaises(ValueError):
            clamp(1, 10, 0)
