import type { Order } from "../domain/order";
import { calculateTotal } from "../pricing/total";
import type { Repository } from "../repositories/repository";
import { formatPrice } from "../legacy/format.js";

export interface Receipt {
  orderId: string;
  label: string;
}

export class CheckoutService {
  constructor(private readonly repository: Repository<Order>) {}

  async checkout(order: Order): Promise<Receipt> {
    const total = calculateTotal(order);
    order.markPaid();
    this.repository.save(order);
    return { orderId: order.id, label: formatPrice(total) };
  }
}

export default CheckoutService;
