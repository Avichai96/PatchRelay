import unittest

from text import word_count


class WordCountTest(unittest.TestCase):
    def test_simple(self) -> None:
        self.assertEqual(word_count("one two three"), 3)
