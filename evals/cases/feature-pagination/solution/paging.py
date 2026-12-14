def paginate(items: list, page: int, page_size: int) -> dict:
    if page < 1 or page_size < 1:
        raise ValueError("page and page_size must be at least 1")
    start = (page - 1) * page_size
    return {
        "items": items[start : start + page_size],
        "page": page,
        "pages": -(-len(items) // page_size),
        "total": len(items),
    }
