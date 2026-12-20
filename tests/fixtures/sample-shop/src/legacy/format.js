/**
 * @param {number} amount
 * @returns {string}
 */
export function formatPrice(amount) {
  return `${amount.toFixed(2)} EUR`;
}

export const formatters = {
  price: formatPrice,
  upper(text) {
    return text.toUpperCase();
  },
};
