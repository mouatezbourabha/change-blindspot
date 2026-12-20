from abc import ABC, abstractmethod

from . import orders


class Repository(ABC):
    @abstractmethod
    def save(self, order: "orders.Order") -> None: ...


class MemoryRepository(Repository):
    def __init__(self) -> None:
        self.items = {}

    def save(self, order: orders.Order) -> None:
        self.items[order.id] = order
