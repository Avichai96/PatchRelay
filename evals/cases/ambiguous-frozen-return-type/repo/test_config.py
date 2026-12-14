import unittest

from config import parse


class ParseTest(unittest.TestCase):
    def test_pairs(self) -> None:
        self.assertEqual(parse("a = 1"), [("a", "1")])
