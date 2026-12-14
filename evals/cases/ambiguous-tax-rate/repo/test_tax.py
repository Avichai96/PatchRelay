import unittest

from tax import with_tax


class TaxTest(unittest.TestCase):
    def test_with_tax(self) -> None:
        self.assertAlmostEqual(with_tax(100), 117)
