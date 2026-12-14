import unittest

from ranges import last_n


class LastNTest(unittest.TestCase):
    def test_two(self) -> None:
        self.assertEqual(last_n([1, 2, 3], 2), [2, 3])
