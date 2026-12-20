from shop.prices import final_price


def cart_total(prices: list[float]) -> float:
    return sum(final_price(price) for price in prices)
