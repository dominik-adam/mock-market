import { describe, expect, it } from "vitest";
import {
  direction,
  money,
  parseAmount,
  pct,
  price,
  qty,
  setDisplayCurrency,
  toDecimal,
  toUsd,
} from "./format";

describe("format", () => {
  it("formats prices with sensible precision", () => {
    expect(price("64123.456")).toBe("$64,123.46");
    expect(price("187.4")).toBe("$187.40");
    expect(price("1.23456")).toBe("$1.2346");
    expect(price("0.5041")).toBe("$0.5041");
    expect(price("0.00001234")).toBe("$0.00001234");
    expect(price(null)).toBe("—");
  });

  it("formats money, percentages and quantities", () => {
    expect(money("100000")).toBe("$100,000.00");
    expect(pct(2.345)).toBe("+2.35%");
    expect(pct(-1)).toBe("−1.00%");
    expect(pct(null)).toBe("—");
    expect(qty("1.50000000")).toBe("1.5");
    expect(qty("0.01997982")).toBe("0.01997982");
    expect(direction(-0.1)).toBe("down");
    expect(direction(0)).toBe("flat");
  });

  it("parses typed amounts", () => {
    expect(parseAmount("1,000.50")).toBe(1000.5);
    expect(parseAmount("1000,5")).toBe(1000.5);
    expect(parseAmount(" 250 ")).toBe(250);
    expect(parseAmount(".5")).toBe(0.5);
    expect(parseAmount("0")).toBeNull();
    expect(parseAmount("-5")).toBeNull();
    expect(parseAmount("abc")).toBeNull();
    expect(parseAmount("1e5")).toBeNull();
  });

  it("serialises decimals without exponents", () => {
    expect(toDecimal(0.00001234)).toBe("0.00001234");
    expect(toDecimal(1000)).toBe("1000");
    expect(toDecimal(0.1 + 0.2)).toBe("0.3");
  });

  it("converts to the display currency and back", () => {
    setDisplayCurrency("EUR", 0.9);
    expect(money("100")).toBe("€90.00");
    expect(price("0.1")).toBe("€0.0900");
    expect(toUsd(90)).toBeCloseTo(100);
    setDisplayCurrency("CZK", 22.5);
    expect(money("1000")).toMatch(/^CZK\s22,500\.00$/);
    setDisplayCurrency("USD", 1);
    expect(money("100")).toBe("$100.00");
  });
});
