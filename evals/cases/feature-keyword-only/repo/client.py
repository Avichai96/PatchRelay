def fetch(url: str, retries: int = 3) -> dict[str, object]:
    return {"url": url, "retries": retries}
