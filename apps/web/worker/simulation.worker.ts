/// <reference lib="webworker" />

import { parseKernels, parseToolField, parseVent, type KernelBundle, type ToolField } from "./bundle";
import type {
  BaselineBundle,
  BlockManifest,
  EngineSnapshot,
  Placement,
  PortfolioMetrics,
  ToolDefinition,
  ToolId,
} from "@/types/simulation";

type Inbound =
  | { type: "init"; manifestUrl: string }
  | { type: "preview"; tool: ToolId; cell: number | null }
  | { type: "commit"; tool: ToolId; cell: number }
  | { type: "undo" }
  | { type: "optimize" }
  | { type: "reset" };

type Outbound =
  | { type: "ready"; manifest: BlockManifest; baseline: BaselineBundle; snapshot: EngineSnapshot }
  | { type: "snapshot"; snapshot: EngineSnapshot }
  | { type: "error"; message: string };

let manifest: BlockManifest;
let baseline: BaselineBundle;
let kernels: KernelBundle;
let sources: ToolField;
let exposure: ToolField;
let vent: Float32Array;
let placements: Placement[] = [];
let nextPlacementId = 1;

function toolIndex(tool: ToolId): number {
  const index = sources.tools.indexOf(tool);
  if (index < 0) throw new Error(`Unknown tool ${tool}`);
  return index;
}

function toolDefinition(tool: ToolId): ToolDefinition {
  const definition = manifest.tools.find((candidate) => candidate.id === tool);
  if (!definition) throw new Error(`Missing manifest definition for ${tool}`);
  return definition;
}

function sourceAt(tool: ToolId, cell: number): number {
  const index = toolIndex(tool) * kernels.width * kernels.height + cell;
  return sources.data[index] ?? Number.NaN;
}

function exposureAt(tool: ToolId, cell: number): number {
  const index = toolIndex(tool) * kernels.width * kernels.height + cell;
  return exposure.data[index] ?? Number.NaN;
}

function applyPatch(field: Float32Array, tool: ToolId, cell: number): void {
  const strength = sourceAt(tool, cell);
  if (!Number.isFinite(strength)) return;
  const slot = kernels.lookup[cell] ?? -1;
  if (slot < 0) return;
  const patch = kernels.index[slot];
  if (!patch) return;
  const valueStart = patch.dataOffset / 2;
  for (let py = 0; py < patch.h; py += 1) {
    const fieldRow = (patch.y0 + py) * kernels.width + patch.x0;
    const valueRow = valueStart + py * patch.w;
    for (let px = 0; px < patch.w; px += 1) {
      const raw = kernels.values[valueRow + px] ?? 0;
      const fieldIndex = fieldRow + px;
      field[fieldIndex] = (field[fieldIndex] ?? 0) + raw * kernels.scale * strength;
    }
  }
}

function ventilationDelta(tool: ToolId, cell: number): number {
  const definition = toolDefinition(tool);
  return (vent[cell] ?? 0) * definition.porosity_delta;
}

function computeSnapshot(preview?: { tool: ToolId; cell: number } | null): EngineSnapshot {
  const field = Float32Array.from(baseline.fields.surface_k);
  const included = preview ? [...placements, { id: -1, ...preview }] : placements;
  let cost = 0;
  let water = 0;
  let land = 0;
  let exposureValue = baseline.summary.exposure_person_k_h;
  let warning: string | null = null;
  for (const placement of included) {
    const definition = toolDefinition(placement.tool);
    applyPatch(field, placement.tool, placement.cell);
    cost += definition.cost_paise;
    water += definition.water_lpd;
    land += definition.land_m2;
    const direct = exposureAt(placement.tool, placement.cell);
    const ventilation = ventilationDelta(placement.tool, placement.cell);
    exposureValue += direct + ventilation;
    if (placement.id === -1 && ventilation > Math.abs(direct) * 0.35) {
      warning = "This placement restricts a cooling corridor and returns less benefit.";
    }
  }
  const baselineExposure = baseline.summary.exposure_person_k_h;
  const metrics: PortfolioMetrics = {
    cost_paise: cost,
    water_lpd: water,
    land_m2: land,
    exposure_person_k_h: exposureValue,
    exposure_reduction_pct: ((baselineExposure - exposureValue) / baselineExposure) * 100,
  };
  return {
    field,
    placements: placements.map((placement) => ({ ...placement })),
    metrics,
    previewCell: preview?.cell ?? null,
    warning,
  };
}

function withinConstraints(tool: ToolId, metrics: PortfolioMetrics): boolean {
  const definition = toolDefinition(tool);
  return (
    metrics.cost_paise + definition.cost_paise <= manifest.defaults.budget_paise &&
    metrics.water_lpd + definition.water_lpd <= manifest.defaults.water_lpd &&
    metrics.land_m2 + definition.land_m2 <= manifest.defaults.land_m2
  );
}

function send(message: Outbound): void {
  self.postMessage(message);
}

async function initialize(manifestUrl: string): Promise<void> {
  manifest = (await fetch(manifestUrl).then((response) => response.json())) as BlockManifest;
  const [baselineValue, kernelBuffer, sourceBuffer, exposureBuffer, ventBuffer] = await Promise.all([
    fetch(manifest.assets.baseline!.url).then((response) => response.json()) as Promise<BaselineBundle>,
    fetch(manifest.assets.kernels!.url).then((response) => response.arrayBuffer()),
    fetch(manifest.assets.source!.url).then((response) => response.arrayBuffer()),
    fetch(manifest.assets.exposure!.url).then((response) => response.arrayBuffer()),
    fetch(manifest.assets.vent!.url).then((response) => response.arrayBuffer()),
  ]);
  baseline = baselineValue;
  kernels = parseKernels(kernelBuffer);
  sources = parseToolField(sourceBuffer, "HRXS");
  exposure = parseToolField(exposureBuffer, "HRXE");
  vent = parseVent(ventBuffer);
  send({ type: "ready", manifest, baseline, snapshot: computeSnapshot() });
}

function optimize(): void {
  placements = [];
  nextPlacementId = 1;
  const count = kernels.width * kernels.height;
  const candidates: Array<{ tool: ToolId; cell: number; score: number }> = [];
  for (const tool of sources.tools) {
    const definition = toolDefinition(tool);
    for (let cell = 0; cell < count; cell += 1) {
      const direct = exposureAt(tool, cell);
      if (!Number.isFinite(direct)) continue;
      const total = direct + ventilationDelta(tool, cell);
      candidates.push({ tool, cell, score: -total / Math.max(1, definition.cost_paise) });
    }
  }
  candidates.sort((a, b) => b.score - a.score || a.cell - b.cell || a.tool.localeCompare(b.tool));
  const occupied = new Set<number>();
  for (const candidate of candidates) {
    if (placements.length >= 36 || occupied.has(candidate.cell)) continue;
    const snapshot = computeSnapshot();
    if (!withinConstraints(candidate.tool, snapshot.metrics)) continue;
    placements.push({ id: nextPlacementId++, tool: candidate.tool, cell: candidate.cell });
    occupied.add(candidate.cell);
  }
  send({ type: "snapshot", snapshot: computeSnapshot() });
}

self.onmessage = (event: MessageEvent<Inbound>) => {
  const message = event.data;
  try {
    if (message.type === "init") {
      void initialize(message.manifestUrl).catch((error: unknown) => {
        send({ type: "error", message: error instanceof Error ? error.message : "Bundle load failed" });
      });
      return;
    }
    if (message.type === "preview") {
      send({
        type: "snapshot",
        snapshot: computeSnapshot(message.cell === null ? null : { tool: message.tool, cell: message.cell }),
      });
      return;
    }
    if (message.type === "commit") {
      const strength = sourceAt(message.tool, message.cell);
      const current = computeSnapshot();
      if (!Number.isFinite(strength)) {
        send({ type: "snapshot", snapshot: { ...current, warning: "This intervention is not legal on the selected surface." } });
        return;
      }
      if (!withinConstraints(message.tool, current.metrics)) {
        send({ type: "snapshot", snapshot: { ...current, warning: "This placement exceeds a resource constraint." } });
        return;
      }
      placements.push({ id: nextPlacementId++, tool: message.tool, cell: message.cell });
      send({ type: "snapshot", snapshot: computeSnapshot() });
      return;
    }
    if (message.type === "undo") {
      placements.pop();
      send({ type: "snapshot", snapshot: computeSnapshot() });
      return;
    }
    if (message.type === "reset") {
      placements = [];
      send({ type: "snapshot", snapshot: computeSnapshot() });
      return;
    }
    optimize();
  } catch (error) {
    send({ type: "error", message: error instanceof Error ? error.message : "Simulation failed" });
  }
};

export {};
