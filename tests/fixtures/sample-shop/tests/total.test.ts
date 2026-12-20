import { expect, it } from "vitest";
import { Customer, Order, total } from "../src";

function makeOrder(vip: boolean): Order {
  const customer = new Customer("c1", "Ada", vip);
  return new Order("o1", customer, [{ sku: "a", quantity: 2, unitPrice: 50 }]);
}

it("adds tax", () => {
  expect(total(makeOrder(false))).toBe(120);
});

it("applies the VIP discount before tax", () => {
  expect(total(makeOrder(true))).toBe(108);
});
