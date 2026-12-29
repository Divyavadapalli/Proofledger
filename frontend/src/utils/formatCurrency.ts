/**
 * Decimal-safe Indian & international financial number formatting utilities.
 *
 * Strictly operates on string representations to avoid IEEE-754 rounding drift.
 * Examples:
 * - formatCurrency("150000.0", "INR")  -> "₹1,50,000"
 * - formatCurrency("60000.0", "INR")   -> "₹60,000"
 * - formatCurrency("12000.0", "INR")   -> "₹12,000"
 * - formatCurrency("1250.50", "INR")   -> "₹1,250.50"
 * - formatCurrency("1250.755", "INR")  -> "₹1,250.755" (never silently rounds)
 */

function groupIndianInteger(digits: string): string {
  const cleaned = digits.replace(/^0+(?=\d)/, "");
  if (cleaned.length <= 3) return cleaned;
  const lastThree = cleaned.slice(-3);
  const rest = cleaned.slice(0, -3);
  const groupedRest = rest.replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${groupedRest},${lastThree}`;
}

function groupWesternInteger(digits: string): string {
  const cleaned = digits.replace(/^0+(?=\d)/, "");
  return cleaned.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/**
 * Strip only insignificant trailing fractional zeros while keeping meaningful
 * decimals untouched. Never rounds any digit.
 * - "0" -> ""
 * - "00" -> ""
 * - "50" -> "50"
 * - "5" -> "5"
 * - "755" -> "755"
 */
function normalizeFractionPart(fraction: string | undefined): string {
  if (!fraction) return "";
  if (/^0+$/.test(fraction)) return "";
  return fraction;
}

const DECIMAL_PATTERN = /^([+-]?)(\d+)(?:\.(\d+))?$/;

export function formatIndianNumber(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined) return "—";
  const text = String(raw).trim().replace(/,/g, "");
  if (!text) return "—";

  const match = DECIMAL_PATTERN.exec(text);
  if (!match) return String(raw);

  const [, sign = "", intPart = "0", fracRaw] = match;
  const grouped = groupIndianInteger(intPart);
  const frac = normalizeFractionPart(fracRaw);
  const isZero = /^0+$/.test(intPart) && !frac;
  const normalizedSign = sign === "-" && !isZero ? "-" : "";
  return `${normalizedSign}${grouped}${frac ? `.${frac}` : ""}`;
}

export function formatCurrency(
  amount: string | number | null | undefined,
  currency: string | null | undefined,
): string {
  if (amount === null || amount === undefined) return "—";
  const text = String(amount).trim().replace(/,/g, "");
  if (!text) return "—";

  const match = DECIMAL_PATTERN.exec(text);
  if (!match) {
    return currency ? `${currency} ${amount}` : String(amount);
  }

  const [, sign = "", intPart = "0", fracRaw] = match;
  const frac = normalizeFractionPart(fracRaw);
  const isZero = /^0+$/.test(intPart) && !frac;
  const normalizedSign = sign === "-" && !isZero ? "-" : "";
  const iso = (currency ?? "").trim().toUpperCase();

  if (iso === "INR" || currency === "₹") {
    const grouped = groupIndianInteger(intPart);
    return `${normalizedSign}₹${grouped}${frac ? `.${frac}` : ""}`;
  }

  if (iso === "USD") {
    const grouped = groupWesternInteger(intPart);
    return `${normalizedSign}USD ${grouped}${frac ? `.${frac}` : ""}`;
  }

  if (iso === "EUR") {
    const grouped = groupWesternInteger(intPart);
    return `${normalizedSign}€${grouped}${frac ? `.${frac}` : ""}`;
  }

  if (iso === "GBP") {
    const grouped = groupWesternInteger(intPart);
    return `${normalizedSign}£${grouped}${frac ? `.${frac}` : ""}`;
  }

  // Preserve ambiguous or unspecified currencies without guessing symbols.
  const grouped = groupWesternInteger(intPart);
  const numberText = `${normalizedSign}${grouped}${frac ? `.${frac}` : ""}`;
  return currency && currency.trim() ? `${currency.trim()} ${numberText}` : numberText;
}
