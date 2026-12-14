import unittest

from shipping import shipping_cost


class ShippingTest(unittest.TestCase):
    def test_one_kilo(self) -> None:
        self.assertEqual(shipping_cost("US", 1), 5.0)
