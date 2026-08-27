import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { parseKernels, parseToolField, parseVent } from "./bundle";

function binary(name: string): ArrayBuffer {
  const data = readFileSync(resolve(process.cwd(), "public/blocks/synthetic-40", name));
  return data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer;
}

describe("binary bundle parsers", () => {
  it("parses the indexed anisotropic kernels", () => {
    const kernels = parseKernels(binary("kernels.bin"));
    expect(kernels.width).toBe(40);
    expect(kernels.height).toBe(40);
    expect(kernels.index).toHaveLength(1600);
    expect(kernels.lookup[0]).toBe(0);
  });

  it("parses source, exposure, and ventilation fields", () => {
    const source = parseToolField(binary("source.bin"), "HRXS");
    const exposure = parseToolField(binary("exposure.bin"), "HRXE");
    const vent = parseVent(binary("vent.bin"));
    expect(source.tools).toEqual(["tree", "water", "roof", "pavement", "green"]);
    expect(source.data).toHaveLength(8000);
    expect(exposure.data).toHaveLength(8000);
    expect(vent).toHaveLength(1600);
  });
});
