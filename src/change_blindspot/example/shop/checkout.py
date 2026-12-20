from shop.cart import cart_total


def checkout(prices: list[float]) -> str:
    return f"To pay: {cart_total(prices)}"
