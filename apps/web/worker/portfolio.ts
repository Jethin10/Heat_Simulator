import type { ToolId } from "@/types/simulation";
import type { KernelBundle, ToolField } from "./bundle";

export interface PortfolioCell {
  id?: number;
  tool: ToolId;
  cell: number;
  magnitude?: number;
}

export function correctionScales(
  portfolio: PortfolioCell[],
  width: number,
  height: number,
  cellSizeM: number,
): number[] {
  const count = width * height;
  const humidity = new Float64Array(count);
  for (const item of portfolio) {
    if (item.tool !== "water") continue;
    const cx = item.cell % width;
    const cy = Math.floor(item.cell / width);
    for (let target = 0; target < count; target += 1) {
      const x = target % width;
      const y = Math.floor(target / width);
      const distanceM = Math.hypot(x - cx, y - cy) * cellSizeM;
      humidity[target] =
        (humidity[target] ?? 0) + Math.exp(-distanceM / 25) * (item.magnitude ?? 1);
    }
  }

  const shade = new Float64Array(count);
  const crownSigmaCells = Math.max(0.5, 5 / cellSizeM);
  const crownRadius = Math.max(1, Math.ceil(3 * crownSigmaCells));
  return portfolio.map((item) => {
    let scale = 1;
    if (item.tool === "tree" || item.tool === "green") {
      scale *= Math.max(0.5, 1 - 0.4 * (humidity[item.cell] ?? 0));
    }
    if (item.tool !== "tree") return scale;
    const cx = item.cell % width;
    const cy = Math.floor(item.cell / width);
    let loneTotal = 0;
    let marginalTotal = 0;
    const contributions: Array<[number, number]> = [];
    for (let y = Math.max(0, cy - crownRadius); y <= Math.min(height - 1, cy + crownRadius); y += 1) {
      for (let x = Math.max(0, cx - crownRadius); x <= Math.min(width - 1, cx + crownRadius); x += 1) {
        const target = y * width + x;
        const distanceSq = (x - cx) ** 2 + (y - cy) ** 2;
        const fraction = 0.78 * Math.exp(-0.5 * distanceSq / crownSigmaCells ** 2);
        contributions.push([target, fraction]);
        loneTotal += fraction;
        marginalTotal += (1 - (shade[target] ?? 0)) * fraction;
      }
    }
    scale *= marginalTotal / Math.max(loneTotal, 1e-12);
    for (const [target, fraction] of contributions) {
      shade[target] = 1 - (1 - (shade[target] ?? 0)) * (1 - fraction);
    }
    return scale;
  });
}

export function applyPortfolioResponse(
  baselineField: ArrayLike<number>,
  baselineExposure: number,
  kernels: KernelBundle,
  sources: ToolField,
  exposure: ToolField,
  vent: Float32Array,
  porosityDelta: Readonly<Record<string, number>>,
  portfolio: PortfolioCell[],
  cellSizeM: number,
): { field: Float32Array; exposure: number; scales: number[]; ordered: PortfolioCell[] } {
  const ordered = [...portfolio].sort((a, b) => a.tool.localeCompare(b.tool) || a.cell - b.cell);
  const scales = correctionScales(ordered, kernels.width, kernels.height, cellSizeM);
  const field = Float32Array.from(baselineField);
  let exposureValue = baselineExposure;
  for (const [index, item] of ordered.entries()) {
    const toolIndex = sources.tools.indexOf(item.tool);
    if (toolIndex < 0) throw new Error(`Unknown tool ${item.tool}`);
    const offset = toolIndex * kernels.width * kernels.height + item.cell;
    const strength = sources.data[offset] ?? Number.NaN;
    const direct = exposure.data[offset] ?? Number.NaN;
    if (!Number.isFinite(strength) || !Number.isFinite(direct)) continue;
    const magnitude = (item.magnitude ?? 1) * (scales[index] ?? 1);
    const slot = kernels.lookup[item.cell] ?? -1;
    const patch = slot >= 0 ? kernels.index[slot] : undefined;
    if (patch) {
      const valueStart = patch.dataOffset / 2;
      for (let py = 0; py < patch.h; py += 1) {
        const fieldRow = (patch.y0 + py) * kernels.width + patch.x0;
        const valueRow = valueStart + py * patch.w;
        for (let px = 0; px < patch.w; px += 1) {
          const target = fieldRow + px;
          field[target] =
            (field[target] ?? 0) +
            (kernels.values[valueRow + px] ?? 0) * kernels.scale * strength * magnitude;
        }
      }
    }
    exposureValue +=
      (direct + (vent[item.cell] ?? 0) * (porosityDelta[item.tool] ?? 0)) * magnitude;
  }
  return { field, exposure: exposureValue, scales, ordered };
}
