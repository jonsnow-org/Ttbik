import test from "node:test";
import assert from "node:assert/strict";
import { calculateDiscountedPrice, calculatePercentageChange } from "../../src/lib/percentageChange.ts";

test("calculates increases and decreases against the absolute starting value", () => {
  assert.equal(calculatePercentageChange(100, 130), 30);
  assert.equal(calculatePercentageChange(100, 70), -30);
  assert.equal(calculatePercentageChange(-100, -130), -30);
});

test("returns no percentage when the starting value is zero or an input is invalid", () => {
  assert.equal(calculatePercentageChange(0, 10), null);
  assert.equal(calculatePercentageChange(10, Number.NaN), null);
  assert.equal(calculatePercentageChange(Number.POSITIVE_INFINITY, 10), null);
});


test("calculates valid discounts and exact savings at 0%, 20% and 100%", () => {
  assert.deepEqual(calculateDiscountedPrice(250, 20), { finalPrice: 200, savings: 50 });
  assert.deepEqual(calculateDiscountedPrice(250, 0), { finalPrice: 250, savings: 0 });
  assert.deepEqual(calculateDiscountedPrice(250, 100), { finalPrice: 0, savings: 250 });
});

test("rejects negative prices and discounts outside 0–100%", () => {
  assert.equal(calculateDiscountedPrice(-1, 20), null);
  assert.equal(calculateDiscountedPrice(250, -1), null);
  assert.equal(calculateDiscountedPrice(250, 101), null);
  assert.equal(calculateDiscountedPrice(Number.NaN, 20), null);
  assert.equal(calculateDiscountedPrice(250, Number.POSITIVE_INFINITY), null);
});
