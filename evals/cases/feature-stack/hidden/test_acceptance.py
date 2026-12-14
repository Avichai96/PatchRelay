import unittest

from stack import Stack


class Acceptance(unittest.TestCase):
    def test_push_pop_peek(self) -> None:
        stack = Stack()
        stack.push(1)
        stack.push(2)
        self.assertEqual(stack.peek(), 2)
        self.assertEqual(len(stack), 2)
        self.assertEqual(stack.pop(), 2)
        self.assertEqual(len(stack), 1)

    def test_empty(self) -> None:
        stack = Stack()
        with self.assertRaises(IndexError):
            stack.pop()
        with self.assertRaises(IndexError):
            stack.peek()
