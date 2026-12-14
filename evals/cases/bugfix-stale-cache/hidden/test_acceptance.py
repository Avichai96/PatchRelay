import unittest

from shipping import shipping_cost


class Acceptance(unittest.TestCase):
    def test_weight_changes_the_price(self) -> None:
        self.assertEqual(shipping_cost("IL", 1), 2.0)
        self.assertEqual(shipping_cost("IL", 10), 20.0)

    def test_country_changes_the_price(self) -> None:
        self.assertEqual(shipping_cost("US", 2), 10.0)

    def test_repeat_is_stable(self) -> None:
        self.assertEqual(shipping_cost("US", 3), shipping_cost("US", 3))
