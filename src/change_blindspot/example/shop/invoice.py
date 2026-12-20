from shop.prices import final_price


def invoice_line(name: str, price: float) -> str:
    return f"{name}: {final_price(price)}"
