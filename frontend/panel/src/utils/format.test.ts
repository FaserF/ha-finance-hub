import { afterEach, describe, expect, it, vi } from "vitest";
import {
  fmtCompactEur,
  fmtDate,
  fmtEur,
  fmtPct,
  fmtRangeLabel,
  formatAccountCategory,
  formatRangeLabel,
  getBankBrand,
  getGreeting,
} from "./format";

function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace("#", "");
  const n = parseInt(clean, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function relativeLuminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrastRatio(bg: string, fg: string): number {
  const l1 = relativeLuminance(bg);
  const l2 = relativeLuminance(fg);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

describe("format utilities", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("formats EUR amounts, percentages, dates, and compact EUR values", () => {
    expect(fmtEur(1234.5, 2, "de-DE")).toContain("1.234,50");
    expect(fmtEur(undefined, 0, "de-DE")).toContain("0");
    expect(fmtPct(12.34, true, "de-DE")).toBe("+12,34 %");
    expect(fmtPct(-3.5, true, "en-US")).toBe("-3.50%");
    expect(fmtPct(5, false, "en-US")).toBe("5.00%");
    expect(fmtDate(null)).toBe("—");
    expect(fmtDate("not-a-date")).toBe("not-a-date");
    expect(fmtDate("2026-12-25", "de-DE")).toBe("25.12.2026");
    expect(fmtCompactEur(2_500_000, "de-DE")).toBe("2,50M €");
    expect(fmtCompactEur(150_000, "en-US")).toBe("150k €");
    expect(fmtCompactEur(12_300, "en-US")).toBe("12.3k €");
    expect(fmtCompactEur(420.4, "de-DE")).toBe("420 €");
  });

  it("formats account categories, range labels, and greetings", () => {
    expect(formatAccountCategory("girokonto", "de")).toBe("Girokonto");
    expect(formatAccountCategory("girokonto", "en")).toBe("Checking");
    expect(formatAccountCategory("tagesgeld", "en")).toBe("Savings");
    expect(formatAccountCategory("cash", "de")).toBe("Bargeld");
    expect(formatAccountCategory("", "en")).toBe("Account");

    expect(formatRangeLabel("7D", "de")).toBe("7T");
    expect(formatRangeLabel("1Y", "de")).toBe("1J");
    expect(fmtRangeLabel("30D", "en")).toBe("30D");

    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 25, 8, 0, 0));
    expect(getGreeting("de", "Fabian")).toBe("Guten Morgen, Fabian");
    expect(getGreeting("en", "Alice Smith")).toBe("Good morning, Alice");
    vi.setSystemTime(new Date(2026, 11, 25, 14, 0, 0));
    expect(getGreeting("en")).toBe("Good day");
    vi.setSystemTime(new Date(2026, 11, 25, 21, 0, 0));
    expect(getGreeting("de")).toBe("Guten Abend");
  });

  it("returns bank brands with WCAG AA (>=4.5:1) contrast on all static hex badges", () => {
    const banks = [
      "ING",
      "Trade Republic",
      "Revolut",
      "PayPal",
      "Trading 212",
      "Finanzfluss",
      "Alpaca",
      "DKB",
      "C24",
      "N26",
      "Sparkasse",
      "Scalable",
    ];
    for (const bank of banks) {
      const brand = getBankBrand(bank);
      expect(brand.bg).toMatch(/^#[0-9a-fA-F]{6}$/);
      expect(brand.fg).toMatch(/^#[0-9a-fA-F]{6}$/);
      expect(
        contrastRatio(brand.bg, brand.fg),
        `${bank} (${brand.fg} on ${brand.bg}) must meet WCAG AA 4.5:1`,
      ).toBeGreaterThanOrEqual(4.5);
    }
    const fallback = getBankBrand("Unknown Bank");
    expect(fallback.initials).toBe("UB");
  });
});
