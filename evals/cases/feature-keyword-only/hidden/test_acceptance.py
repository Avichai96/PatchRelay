import unittest

from caller import load_report
from client import fetch


class Acceptance(unittest.TestCase):
    def test_default_timeout(self) -> None:
        self.assertEqual(fetch("u")["timeout"], 30)

    def test_timeout_keyword(self) -> None:
        result = fetch("u", timeout=2)
        self.assertEqual((result["retries"], result["timeout"]), (3, 2))

    def test_positional_retries_keep_their_meaning(self) -> None:
        result = fetch("u", 5)
        self.assertEqual((result["retries"], result["timeout"]), (5, 30))

    def test_existing_caller_is_unchanged(self) -> None:
        self.assertEqual(load_report()["retries"], 5)
