import unittest

from stats import median


class Acceptance(unittest.TestCase):
    def test_even(self) -> None:
        self.assertEqual(median([1, 2, 3, 4]), 2.5)

    def test_even_unsorted(self) -> None:
        self.assertEqual(median([10, 2, 4, 8]), 6)

    def test_odd(self) -> None:
        self.assertEqual(median([3, 1, 2]), 2)

    def test_single(self) -> None:
        self.assertEqual(median([7]), 7)
