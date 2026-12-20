import { expect, it } from "vitest";
import { Customer, Order } from "../src";
import { MemoryRepository } from "../src/repositories/memory";
import CheckoutService from "../src/services/checkout";

it("marks the order as paid", async () => {
  const repository = new MemoryRepository<Order>();
  const order = new Order("o1", new Customer("c1", "Ada"), []);
  await new CheckoutService(repository).checkout(order);
  expect(repository.find("o1")?.status).toBe("paid");
});
