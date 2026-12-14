import unittest

from text import word_count


class Acceptance(unittest.TestCase):
    def test_repeated_spaces(self) -> None:
        self.assertEqual(word_count("a  b"), 2)

    def test_empty(self) -> None:
        self.assertEqual(word_count(""), 0)

    def test_tabs_and_newlines(self) -> None:
        self.assertEqual(word_count("a\tb\nc"), 3)
