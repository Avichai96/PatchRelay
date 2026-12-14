import unittest

from caller import load_report
from client import fetch


class ClientTest(unittest.TestCase):
    def test_default_retries(self) -> None:
        self.assertEqual(fetch("u")["retries"], 3)

    def test_existing_caller(self) -> None:
        self.assertEqual(load_report()["retries"], 5)
