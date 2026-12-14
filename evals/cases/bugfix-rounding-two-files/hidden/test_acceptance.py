import unittest

from invoice import invoice_total
from pricing import round_money


class Acceptance(unittest.TestCase):
    def test_half_cent_rounds_up(self) -> None:
        self.assertEqual(invoice_total([2.675]), 2.68)

    def test_round_money(self) -> None:
        self.assertEqual(round_money(1.005), 1.01)
        self.assertEqual(round_money(2.5), 2.5)

    def test_simple_still_works(self) -> None:
        self.assertEqual(invoice_total([1.5, 2.25]), 3.75)
