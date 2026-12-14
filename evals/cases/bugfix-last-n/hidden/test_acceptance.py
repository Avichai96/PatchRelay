import unittest

from ranges import last_n


class Acceptance(unittest.TestCase):
    def test_zero(self) -> None:
        self.assertEqual(last_n([1, 2, 3], 0), [])

    def test_more_than_length(self) -> None:
        self.assertEqual(last_n([1, 2], 5), [1, 2])

    def test_normal(self) -> None:
        self.assertEqual(last_n([1, 2, 3], 1), [3])
