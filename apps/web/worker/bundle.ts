import type { ToolId } from "@/types/simulation";

const decoder = new TextDecoder();

function magic(view: DataView): string {
  return decoder.decode(new Uint8Array(view.buffer, view.byteOffset, 4));
}

function assertHeader(view: DataView, expected: string): void {
  const actual = magic(view);
  if (actual !== expected) throw new Error(`Expected ${expected}, received ${actual}`);
  if (view.getUint32(4, true) !== 1) throw new Error(`Unsupported ${expected} version`);
}

export interface KernelIndex {
  cell: number;
  x0: number;
  y0: number;
  w: number;
  h: number;
  dataOffset: number;
}

export interface KernelBundle {
  width: number;
  height: number;
  scale: number;
  lookup: Int32Array;
  index: KernelIndex[];
  values: Int16Array;
}

export interface ToolField {
  width: number;
  height: number;
  tools: ToolId[];
  data: Float32Array;
}

export function parseKernels(buffer: ArrayBuffer): KernelBundle {
  const view = new DataView(buffer);
  assertHeader(view, "HRXK");
  const width = view.getUint32(8, true);
  const height = view.getUint32(12, true);
  const patchCount = view.getUint32(16, true);
  const scale = view.getFloat32(20, true);
  const cellCount = width * height;
  const lookupOffset = 64;
  const indexOffset = lookupOffset + cellCount * 4;
  const blobOffset = indexOffset + patchCount * 16;
  const lookup = new Int32Array(buffer, lookupOffset, cellCount);
  const index = new Array<KernelIndex>(patchCount);
  for (let slot = 0; slot < patchCount; slot += 1) {
    const offset = indexOffset + slot * 16;
    index[slot] = {
      cell: view.getUint32(offset, true),
      x0: view.getInt16(offset + 4, true),
      y0: view.getInt16(offset + 6, true),
      w: view.getUint16(offset + 8, true),
      h: view.getUint16(offset + 10, true),
      dataOffset: view.getUint32(offset + 12, true),
    };
  }
  return { width, height, scale, lookup, index, values: new Int16Array(buffer, blobOffset) };
}

export function parseToolField(buffer: ArrayBuffer, expectedMagic: "HRXS" | "HRXE"): ToolField {
  const view = new DataView(buffer);
  assertHeader(view, expectedMagic);
  const width = view.getUint32(8, true);
  const height = view.getUint32(12, true);
  const toolCount = view.getUint32(16, true);
  const tools: ToolId[] = [];
  for (let index = 0; index < toolCount; index += 1) {
    const offset = 32 + index * 16;
    const value = decoder.decode(new Uint8Array(buffer, offset, 16)).replace(/\0.*$/, "") as ToolId;
    tools.push(value);
  }
  const dataOffset = 32 + toolCount * 16;
  return { width, height, tools, data: new Float32Array(buffer, dataOffset) };
}

export function parseVent(buffer: ArrayBuffer): Float32Array {
  const view = new DataView(buffer);
  assertHeader(view, "HRXV");
  return new Float32Array(buffer, 32);
}
