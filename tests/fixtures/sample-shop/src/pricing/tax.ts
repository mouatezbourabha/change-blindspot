export const TAX_RATE = 0.2;

export function computeTax(amount: number, rate: number = TAX_RATE): number {
  return round(amount * rate);
}

export function round(value: number) {
  return Math.round(value * 100) / 100;
}
