import unittest

from paging import paginate


class Acceptance(unittest.TestCase):
    def test_first_page(self) -> None:
        self.assertEqual(
            paginate([1, 2, 3, 4, 5], 1, 2),
            {"items": [1, 2], "page": 1, "pages": 3, "total": 5},
        )

    def test_last_partial_page(self) -> None:
        self.assertEqual(paginate([1, 2, 3, 4, 5], 3, 2)["items"], [5])

    def test_after_the_last_page(self) -> None:
        result = paginate([1, 2, 3], 9, 2)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["pages"], 2)

    def test_empty_list(self) -> None:
        self.assertEqual(
            paginate([], 1, 10), {"items": [], "page": 1, "pages": 0, "total": 0}
        )

    def test_invalid_arguments(self) -> None:
        with self.assertRaises(ValueError):
            paginate([1], 0, 2)
        with self.assertRaises(ValueError):
            paginate([1], 1, 0)
