import unittest

from price import apply_discount


class DiscountTest(unittest.TestCase):
    def test_half_off(self) -> None:
        self.assertEqual(apply_discount(100, 50), 50)
