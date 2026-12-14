def join_row(fields: list[str]) -> str:
    return ",".join(fields)


def parse_row(line: str) -> list[str]:
    return [field.strip() for field in line.split(",")] if line else []
