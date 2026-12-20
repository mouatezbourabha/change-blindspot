import { Customer } from "./customer";
import { Entity } from "./entity";

export interface OrderLine {
  sku: string;
  quantity: number;
  unitPrice: number;
}

export type OrderStatus = "draft" | "paid";

export class Order extends Entity {
  status: OrderStatus = "draft";

  constructor(id: string, readonly customer: Customer, readonly lines: OrderLine[]) {
    super(id);
  }

  markPaid(): void {
    this.status = "paid";
  }

  describe(): string {
    return `Order ${this.id} for ${this.customer.name}`;
  }

  static empty(customer: Customer): Order {
    return new Order("empty", customer, []);
  }
}
