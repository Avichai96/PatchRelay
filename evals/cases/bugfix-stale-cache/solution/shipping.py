_cache: dict[tuple[str, int], float] = {}
RATE = {"IL": 2.0, "US": 5.0}


def shipping_cost(country: str, kilos: int) -> float:
    key = (country, kilos)
    if key not in _cache:
        _cache[key] = RATE[country] * kilos
    return _cache[key]
