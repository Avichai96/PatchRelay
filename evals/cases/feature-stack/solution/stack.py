class Stack:
    def __init__(self) -> None:
        self._items: list[object] = []

    def push(self, item: object) -> None:
        self._items.append(item)

    def pop(self) -> object:
        return self._items.pop()

    def peek(self) -> object:
        return self._items[-1]

    def __len__(self) -> int:
        return len(self._items)
