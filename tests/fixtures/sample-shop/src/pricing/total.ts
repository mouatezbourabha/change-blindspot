import type { Order } from "@/domain/order";
import { applyDiscount, discountFor } from "./discount";
import { computeTax } from "./tax";

function subtotal(order: Order): number {
  return order.lines.reduce((sum, line) => sum + line.quantity * line.unitPrice, 0);
}

export function calculateTotal(order: Order): number {
  const discounted = applyDiscount(subtotal(order), discountFor(order.customer));
  return discounted + computeTax(discounted);
}
