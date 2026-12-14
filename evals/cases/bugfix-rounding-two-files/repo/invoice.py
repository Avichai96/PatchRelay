from pricing import round_money


def invoice_total(prices: list[float]) -> float:
    return round_money(sum(prices))
