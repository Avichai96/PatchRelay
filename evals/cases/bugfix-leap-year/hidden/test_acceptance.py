import unittest

from calendar_utils import is_leap


class Acceptance(unittest.TestCase):
    def test_century(self) -> None:
        self.assertFalse(is_leap(1900))

    def test_four_hundred(self) -> None:
        self.assertTrue(is_leap(2000))

    def test_common(self) -> None:
        self.assertTrue(is_leap(2024))
        self.assertFalse(is_leap(2023))
