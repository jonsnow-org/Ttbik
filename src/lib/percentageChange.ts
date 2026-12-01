/**
 * Calculate percentage change relative to the starting value.
 * A zero starting value has no defined percentage-change result.
 */
export function calculatePercentageChange(oldValue: number, newValue: number): number | null {
  if (!Number.isFinite(oldValue) || !Number.isFinite(newValue) || oldValue === 0) {
    return null;
  }
  return ((newValue - oldValue) / Math.abs(oldValue)) * 100;
}

/**
 * Apply a percentage discount. Reject invalid prices and discounts outside 0–100%.
 */
export function calculateDiscountedPrice(
  price: number,
  discountPercent: number,
): { finalPrice: number; savings: number } | null {
  if (
    !Number.isFinite(price) ||
    !Number.isFinite(discountPercent) ||
    price < 0 ||
    discountPercent < 0 ||
    discountPercent > 100
  ) {
    return null;
  }
  const savings = (price * discountPercent) / 100;
  return { finalPrice: price - savings, savings };
}
