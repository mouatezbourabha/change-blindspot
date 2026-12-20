from shop.orders import Order
from shop.pricing.tax import compute_tax


def total(order: Order) -> float:
    return order.subtotal + compute_tax(order.subtotal)
