import unittest

from rows import parse_row


class Acceptance(unittest.TestCase):
    def test_spaces(self) -> None:
        self.assertEqual(parse_row("a, b ,c"), ["a", "b", "c"])

    def test_empty_line(self) -> None:
        self.assertEqual(parse_row(""), [])

    def test_empty_field(self) -> None:
        self.assertEqual(parse_row("a,,b"), ["a", "", "b"])
