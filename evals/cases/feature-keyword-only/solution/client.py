def fetch(url: str, retries: int = 3, *, timeout: int = 30) -> dict[str, object]:
    return {"url": url, "retries": retries, "timeout": timeout}
