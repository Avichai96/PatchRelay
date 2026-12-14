PAIRS = (
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
)


def to_roman(number: int) -> str:
    if not 1 <= number <= 3999:
        raise ValueError("number must be from 1 to 3999")
    out = ""
    for value, symbol in PAIRS:
        while number >= value:
            out += symbol
            number -= value
    return out
