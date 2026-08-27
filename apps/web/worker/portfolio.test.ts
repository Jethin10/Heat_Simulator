import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import type { BaselineBundle, BlockManifest } from "@/types/simulation";
import { parseKernels, parseToolField, parseVent } from "./bundle";
import { applyPortfolioResponse, correctionScales, type PortfolioCell } from "./portfolio";

function bytes(name: string): ArrayBuffer {
  const value = readFileSync(resolve(process.cwd(), "public/blocks/synthetic-40", name));
  return value.buffer.slice(value.byteOffset, value.byteOffset + value.byteLength) as ArrayBuffer;
}

describe("portfolio parity gates", () => {
  it("matches Python corrections and preview responses for 200 portfolios", () => {
    const fixture = JSON.parse(
      readFileSync(resolve(process.cwd(), "worker/portfolio.fixture.json"), "utf8"),
    ) as {
      cell_size_m: number;
      probe_cells: number[];
      cases: Array<{ portfolio: PortfolioCell[]; scales: number[]; exposure: number; probes: number[] }>;
    };
    const baseline = JSON.parse(
      readFileSync(resolve(process.cwd(), "public/blocks/synthetic-40/baseline.json"), "utf8"),
    ) as BaselineBundle;
    const manifest = JSON.parse(
      readFileSync(resolve(process.cwd(), "public/blocks/synthetic-40/manifest.json"), "utf8"),
    ) as BlockManifest;
    const kernels = parseKernels(bytes("kernels.bin"));
    const sources = parseToolField(bytes("source.bin"), "HRXS");
    const exposure = parseToolField(bytes("exposure.bin"), "HRXE");
    const vent = parseVent(bytes("vent.bin"));
    const porosity = Object.fromEntries(manifest.tools.map((tool) => [tool.id, tool.porosity_delta]));
    expect(fixture.cases).toHaveLength(200);
    for (const item of fixture.cases) {
      const ordered = [...item.portfolio].sort(
        (a, b) => a.tool.localeCompare(b.tool) || a.cell - b.cell,
      );
      const scales = correctionScales(
        ordered,
        kernels.width,
        kernels.height,
        fixture.cell_size_m,
      );
      expect(scales).toEqual(item.scales.map((value) => expect.closeTo(value, 8)));
      const result = applyPortfolioResponse(
        baseline.fields.surface_k,
        baseline.summary.exposure_person_k_h,
        kernels,
        sources,
        exposure,
        vent,
        porosity,
        item.portfolio,
        fixture.cell_size_m,
      );
      expect(result.exposure).toBeCloseTo(item.exposure, 4);
      fixture.probe_cells.forEach((cell, index) => {
        expect(Math.abs((result.field[cell] ?? 0) - (item.probes[index] ?? 0))).toBeLessThan(1e-4);
      });
    }
  });
});
