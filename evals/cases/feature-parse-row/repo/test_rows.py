import unittest

from rows import join_row


class JoinTest(unittest.TestCase):
    def test_join(self) -> None:
        self.assertEqual(join_row(["a", "b"]), "a,b")
