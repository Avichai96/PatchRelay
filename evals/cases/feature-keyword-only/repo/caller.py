from client import fetch


def load_report() -> dict[str, object]:
    return fetch("https://example.invalid/report", 5)
