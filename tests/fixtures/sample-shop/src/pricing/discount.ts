import type { Customer } from "../domain/customer";

export enum DiscountKind {
  None,
  Vip,
}

export const discountFor = (customer: Customer): DiscountKind =>
  customer.vip ? DiscountKind.Vip : DiscountKind.None;

export function applyDiscount(amount: number, kind: DiscountKind): number;
export function applyDiscount(amount: number, kind: DiscountKind, cap?: number): number;
export function applyDiscount(amount: number, kind: DiscountKind, cap = 50): number {
  const clamp = (value: number) => Math.min(value, cap);
  return kind === DiscountKind.Vip ? amount - clamp(amount * 0.1) : amount;
}
