from shop.checkout import Checkout
from shop.orders import Line, Order


def make_order():
    return Order("o1", [Line("a", 2, 50.0)])


def test_total(repository):
    assert Checkout(repository).run(make_order()) == 120


class TestStatus:
    def test_paid(self, repository):
        order = make_order()
        Checkout(repository).run(order)
        assert order.status == "paid"
