RATE = 0.2


def compute_tax(amount: float, rate: float = RATE) -> float:
    """Tax on an amount."""

    def cents(value: float) -> float:
        return round(value, 2)

    return cents(amount * rate)
