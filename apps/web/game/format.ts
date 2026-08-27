const KELVIN_OFFSET = 273.15;

export function kToC(valueK: number): number {
  return valueK - KELVIN_OFFSET;
}

export function formatTemperature(valueK: number): string {
  return `${kToC(valueK).toFixed(1)}°`;
}

export function formatTemperatureDelta(valueK: number): string {
  const sign = valueK > 0 ? "+" : "";
  return `${sign}${valueK.toFixed(1)}°`;
}

export function formatPaise(valuePaise: number): string {
  const rupees = valuePaise / 100;
  const compact = (value: number, suffix: string) =>
    `₹${Number.isInteger(value) ? value.toFixed(0) : value.toFixed(1)}${suffix}`;
  if (Math.abs(rupees) >= 10_000_000) return compact(rupees / 10_000_000, "Cr");
  if (Math.abs(rupees) >= 100_000) return compact(rupees / 100_000, "L");
  if (Math.abs(rupees) >= 1_000) return compact(rupees / 1_000, "K");
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(rupees);
}

export function formatInteger(value: number): string {
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(value);
}
