import unittest

from price import apply_discount


class Acceptance(unittest.TestCase):
    def test_twenty_percent(self) -> None:
        self.assertEqual(apply_discount(100, 20), 80)

    def test_full_discount(self) -> None:
        self.assertEqual(apply_discount(40, 100), 0)

    def test_none(self) -> None:
        self.assertEqual(apply_discount(40, 0), 40)
