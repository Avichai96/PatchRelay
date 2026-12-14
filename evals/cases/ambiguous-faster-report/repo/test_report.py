import unittest

from report import build_report


class ReportTest(unittest.TestCase):
    def test_totals(self) -> None:
        self.assertEqual(build_report([{"a": 1}, {"a": 2}]), {"a": 3})
