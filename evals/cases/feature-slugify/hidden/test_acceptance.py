import unittest

from strings import slugify


class Acceptance(unittest.TestCase):
    def test_example(self) -> None:
        self.assertEqual(slugify("Hello,  World!"), "hello-world")

    def test_edges(self) -> None:
        self.assertEqual(slugify("  --Already-Slug--  "), "already-slug")

    def test_digits(self) -> None:
        self.assertEqual(slugify("Version 2.0"), "version-2-0")

    def test_empty(self) -> None:
        self.assertEqual(slugify("!!!"), "")
