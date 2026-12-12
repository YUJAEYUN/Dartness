/** Exact decimal comparisons for saved amounts. Display amounts are in hundreds of millions of KRW. */
export type CashAmount = { whole: bigint; fraction: string };

function decimalParts(value: unknown) {
  const parts = typeof value === "string" && /^(\d+)(?:\.(\d+))?(?:e([+-]?\d{1,3}))?$/i.exec(value);
  if (!parts || value.length > 48 || Math.abs(Number(parts[3] ?? 0)) > 24) throw Error("현금 금액 기록이 올바르지 않습니다.");
  const digits = parts[1] + (parts[2] ?? "");
  const exponent = Number(parts[3] ?? 0) - (parts[2] ?? "").length;
  return { digits, exponent };
}

export function parseMoney(value: unknown, scale = 0): CashAmount {
  const { digits, exponent } = decimalParts(value);
  const point = digits.length + exponent + scale - 8;
  const whole = point > 0 ? digits.padEnd(point, "0").slice(0, point) : "0";
  const fraction = ("0".repeat(Math.max(-point, 0)) + digits.slice(Math.max(point, 0))).replace(/0+$/, "");
  return { whole: BigInt(whole), fraction };
}

export function formatMoney({ whole, fraction }: CashAmount): string {
  return whole.toLocaleString("ko-KR") + (fraction ? `.${fraction}` : "");
}

export function sameAmount(left: CashAmount, right: CashAmount): boolean {
  return left.whole === right.whole && left.fraction === right.fraction;
}

export function belowMinimum(amount: CashAmount, minimum: CashAmount): boolean {
  // Fractions are normalized without trailing zeroes, so digit order is value order.
  return amount.whole < minimum.whole || (amount.whole === minimum.whole && amount.fraction < minimum.fraction);
}

export function matchesYenConversion(yen: string, closingRate: string, display: CashAmount): boolean {
  if (display.fraction.length > 8) return false;
  const publishedWon = display.whole * 100_000_000n + BigInt(display.fraction.padEnd(8, "0"));
  const wholeYen = BigInt(yen.replaceAll(",", "").split(".")[0]);
  const { digits, exponent } = decimalParts(closingRate);
  const significant = digits.replace(/^0+/, "");
  // The issuer reference contract allows up to 24 digits and adjusted exponents from -12 to 12.
  if (!significant || significant.length > 24 || Math.abs(significant.length + exponent - 1) > 12) return false;
  const scale = 10n ** BigInt(Math.max(-exponent, 0));
  const scaledRate = BigInt(significant) * 10n ** BigInt(Math.max(exponent, 0));
  // Compare the exact difference with half a won before any rounding.
  const difference = wholeYen * scaledRate - publishedWon * scale;
  return -scale < 2n * difference && 2n * difference < scale;
}
