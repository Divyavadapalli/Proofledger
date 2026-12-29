import { describe, expect, it } from "vitest";

import { formatCurrency, formatIndianNumber } from "./formatCurrency";

describe("formatCurrency", () => {
  it("formats INR values using Indian lakh/crore grouping and strips insignificant .0", () => {
    expect(formatCurrency("150000.0", "INR")).toBe("₹1,50,000");
    expect(formatCurrency("60000.0", "INR")).toBe("₹60,000");
    expect(formatCurrency("12000.0", "INR")).toBe("₹12,000");
    expect(formatCurrency("12345678", "INR")).toBe("₹1,23,45,678");
    expect(formatCurrency("999999999999.99", "INR")).toBe("₹9,99,99,99,99,999.99");
    expect(formatCurrency("500.00", "₹")).toBe("₹500");
  });

  it("normalises negative zero variants to zero without affecting real negatives", () => {
    expect(formatCurrency("-0", "INR")).toBe("₹0");
    expect(formatCurrency("-0.0", "INR")).toBe("₹0");
    expect(formatCurrency("-0.00", "INR")).toBe("₹0");
    expect(formatCurrency("-0.00", "USD")).toBe("USD 0");
    expect(formatCurrency("-0.00", null)).toBe("0");
    expect(formatCurrency("-0.01", "INR")).toBe("-₹0.01");
    expect(formatCurrency("-15000", "INR")).toBe("-₹15,000");
  });

  it("preserves meaningful decimals without silent rounding", () => {
    expect(formatCurrency("1250.50", "INR")).toBe("₹1,250.50");
    expect(formatCurrency("1250.755", "INR")).toBe("₹1,250.755");
    expect(formatCurrency("99999.01", "INR")).toBe("₹99,999.01");
  });

  it("handles null, undefined, and empty inputs cleanly", () => {
    expect(formatCurrency(null, "INR")).toBe("—");
    expect(formatCurrency(undefined, "INR")).toBe("—");
    expect(formatCurrency("", "INR")).toBe("—");
  });

  it("does not guess missing or ambiguous currency symbols", () => {
    expect(formatCurrency("1000.0", "Rs.")).toBe("Rs. 1,000");
    expect(formatCurrency("1000.0", "$")).toBe("$ 1,000");
    expect(formatCurrency("1000.0", null)).toBe("1,000");
    expect(formatCurrency("1000.0", undefined)).toBe("1,000");
    expect(formatCurrency("1000.25", "USD")).toBe("USD 1,000.25");
  });
});

describe("formatIndianNumber", () => {
  it("formats quantities cleanly without currency symbols or lost decimals", () => {
    expect(formatIndianNumber("2000.0")).toBe("2,000");
    expect(formatIndianNumber("1850")).toBe("1,850");
    expect(formatIndianNumber("1200")).toBe("1,200");
    expect(formatIndianNumber("800")).toBe("800");
    expect(formatIndianNumber("125000.5")).toBe("1,25,000.5");
    expect(formatIndianNumber("-0.00")).toBe("0");
    expect(formatIndianNumber("-150")).toBe("-150");
    expect(formatIndianNumber(null)).toBe("—");
    expect(formatIndianNumber(undefined)).toBe("—");
  });
});
