import unittest

from mathx import double


class DoubleTest(unittest.TestCase):
    def test_double(self) -> None:
        self.assertEqual(double(2), 4)
