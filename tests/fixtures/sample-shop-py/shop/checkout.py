import importlib

import requests

from shop import Order, price
from shop.storage import Repository


class Checkout:
    def __init__(self, repository: Repository):
        self.repository = repository

    def run(self, order: Order) -> float:
        amount = price(order)
        order.mark_paid()
        self.repository.save(order)
        self._notify(amount)
        return amount

    def _notify(self, amount):
        requests.post("https://example.com", json={"amount": amount})


def plugin(name, target):
    module = importlib.import_module(name)
    target.save(module)
