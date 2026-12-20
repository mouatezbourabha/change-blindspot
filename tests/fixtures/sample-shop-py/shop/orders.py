from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Line:
    sku: str
    quantity: int
    unit_price: float


@dataclass
class Order:
    id: str
    lines: list[Line] = field(default_factory=list)
    status: str = "draft"

    @property
    def subtotal(self) -> float:
        return sum(line.quantity * line.unit_price for line in self.lines)

    def mark_paid(self) -> None:
        self.status = "paid"

    @classmethod
    def empty(cls) -> Order:
        return cls("empty")
