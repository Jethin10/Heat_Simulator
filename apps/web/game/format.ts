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
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 1,
    notation: "compact",
  }).format(valuePaise / 100);
}

export function formatInteger(value: number): string {
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(value);
}
