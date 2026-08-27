import { describe, expect, it } from "vitest";

import { formatPaise, formatTemperature, formatTemperatureDelta, kToC } from "./format";

describe("temperature formatting", () => {
  it("keeps simulation values in Kelvin until presentation", () => {
    expect(kToC(310.15)).toBeCloseTo(37);
    expect(formatTemperature(310.15)).toBe("37.0°");
    expect(formatTemperatureDelta(-1.25)).toBe("-1.3°");
  });
});

describe("cost formatting", () => {
  it("converts integer paise to rupees", () => {
    expect(formatPaise(40_000_000)).toMatch(/₹4(?:L| lakh)/i);
  });
});
