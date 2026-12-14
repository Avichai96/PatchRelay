import unittest

from roman import to_roman


class Acceptance(unittest.TestCase):
    def test_examples(self) -> None:
        for number, expected in (
            (1, "I"),
            (4, "IV"),
            (9, "IX"),
            (58, "LVIII"),
            (1994, "MCMXCIV"),
            (3999, "MMMCMXCIX"),
        ):
            self.assertEqual(to_roman(number), expected)

    def test_out_of_range(self) -> None:
        for number in (0, -1, 4000):
            with self.assertRaises(ValueError):
                to_roman(number)
