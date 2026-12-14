_cache: dict[str, float] = {}
RATE = {"IL": 2.0, "US": 5.0}


def shipping_cost(country: str, kilos: int) -> float:
    if country not in _cache:
        _cache[country] = RATE[country] * kilos
    return _cache[country]
