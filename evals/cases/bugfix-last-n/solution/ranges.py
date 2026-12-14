def last_n(items: list[int], n: int) -> list[int]:
    return items[len(items) - n :] if n > 0 else []
