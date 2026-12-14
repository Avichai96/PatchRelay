import unittest

from invoice import invoice_total


class InvoiceTest(unittest.TestCase):
    def test_simple(self) -> None:
        self.assertEqual(invoice_total([1.5, 2.25]), 3.75)
