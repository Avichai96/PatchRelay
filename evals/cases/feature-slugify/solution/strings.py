import re


def shout(text: str) -> str:
    return text.upper()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
