import { Entity } from "./entity";
import { Order } from "./order";

export class Customer extends Entity {
  private orders: Order[] = [];

  constructor(id: string, public name: string, public vip = false) {
    super(id);
  }

  placeOrder(order: Order): void {
    this.orders.push(order);
  }

  get orderCount() {
    return this.orders.length;
  }

  describe(): string {
    return `${this.name} (${this.orderCount})`;
  }
}
