"use client";

import dynamic from "next/dynamic";
import {
  ArrowCounterClockwise,
  Buildings,
  CheckCircle,
  CloudSun,
  Fan,
  Leaf,
  MapPin,
  Path,
  Plant,
  Selection,
  Sparkle,
  Sun,
  ThermometerHot,
  Tree,
  Warning,
  Waves,
} from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef } from "react";

import { formatInteger, formatPaise, formatTemperature, formatTemperatureDelta } from "@/game/format";
import { useSimulationStore } from "@/state/simulationStore";
import type { BaselineBundle, BlockManifest, EngineSnapshot, LensId, ToolId } from "@/types/simulation";

const HeatWorld = dynamic(() => import("@/game/renderer/HeatWorld").then((module) => module.HeatWorld), {
  ssr: false,
  loading: () => <div className="canvas-loading">Preparing city canvas…</div>,
});

type WorkerMessage =
  | { type: "ready"; manifest: BlockManifest; baseline: BaselineBundle; snapshot: EngineSnapshot }
  | { type: "snapshot"; snapshot: EngineSnapshot }
  | { type: "error"; message: string };

const lensOptions: Array<{ id: LensId; label: string; icon: typeof ThermometerHot }> = [
  { id: "thermal", label: "Thermal", icon: ThermometerHot },
  { id: "radiation", label: "Radiation", icon: Sun },
  { id: "airflow", label: "Airflow", icon: Fan },
  { id: "exposure", label: "Exposure", icon: MapPin },
  { id: "regret", label: "Regret", icon: Selection },
];

const toolIcons = { tree: Tree, water: Waves, roof: Buildings, pavement: Path, green: Plant } as const;

function cellCoordinates(cell: number, width: number) {
  return { x: cell % width, y: Math.floor(cell / width) };
}

export function HeatRxApp() {
  const state = useSimulationStore();
  const { setError, setHoverCell, setReady, setSnapshot } = state;
  const workerRef = useRef<Worker | null>(null);
  const previewFrame = useRef<number | null>(null);
  const pendingPreview = useRef<number | null>(null);

  useEffect(() => {
    const worker = new Worker(new URL("../worker/simulation.worker.ts", import.meta.url), { type: "module" });
    workerRef.current = worker;
    worker.onmessage = (event: MessageEvent<WorkerMessage>) => {
      const message = event.data;
      if (message.type === "ready") setReady(message.manifest, message.baseline, message.snapshot);
      if (message.type === "snapshot") setSnapshot(message.snapshot);
      if (message.type === "error") setError(message.message);
    };
    worker.onerror = () => setError("The simulation worker stopped unexpectedly.");
    worker.postMessage({ type: "init", manifestUrl: "/blocks/synthetic-40/manifest.json" });
    return () => {
      if (previewFrame.current !== null) cancelAnimationFrame(previewFrame.current);
      worker.terminate();
      workerRef.current = null;
    };
  }, [setError, setReady, setSnapshot]);

  const sendPreview = useCallback(
    (cell: number | null) => {
      setHoverCell(cell);
      if (!state.activeTool) return;
      pendingPreview.current = cell;
      if (previewFrame.current !== null) return;
      previewFrame.current = requestAnimationFrame(() => {
        previewFrame.current = null;
        workerRef.current?.postMessage({ type: "preview", tool: state.activeTool, cell: pendingPreview.current });
      });
    },
    [setHoverCell, state.activeTool],
  );

  const commit = useCallback((tool: ToolId, cell: number) => {
    workerRef.current?.postMessage({ type: "commit", tool, cell });
  }, []);

  const inspection = useMemo(() => {
    if (!state.baseline || !state.manifest) return null;
    const count = state.baseline.grid.w * state.baseline.grid.h;
    const cell = state.selectedCell;
    const offset = cell * 5;
    const fingerprints = state.baseline.fingerprint_names.map((name, index) => ({
      name,
      value: state.baseline?.fields.fingerprints[offset + index] ?? 0,
    })).sort((a, b) => b.value - a.value);
    const recommendations = state.manifest.tools.map((tool, index) => {
      const rawDirect = state.baseline?.fields.tool_exposure[index * count + cell];
      const direct = typeof rawDirect === "number" ? rawDirect : Number.NaN;
      const vent = (state.baseline?.fields.vent_sensitivity[cell] ?? 0) * tool.porosity_delta;
      return { label: tool.label, benefit: Number.isFinite(direct) ? -(direct + vent) : -Infinity };
    }).filter((entry) => Number.isFinite(entry.benefit)).sort((a, b) => b.benefit - a.benefit);
    return { fingerprints, recommendations };
  }, [state.baseline, state.manifest, state.selectedCell]);

  if (state.status === "error") {
    return <main className="fatal-state"><Warning size={30} /><h1>HeatRx could not start</h1><p>{state.error}</p><button onClick={() => location.reload()}>Reload simulator</button></main>;
  }
  if (!state.manifest || !state.baseline || !state.snapshot) {
    return <main className="boot-state"><div className="boot-mark"><CloudSun size={38} /></div><p>Loading the synthetic block…</p></main>;
  }

  const { manifest, baseline, snapshot } = state;
  const coordinates = cellCoordinates(state.selectedCell, baseline.grid.w);
  const selectedTemperature = snapshot.field[state.selectedCell] ?? baseline.fields.surface_k[state.selectedCell] ?? 0;
  const spriteIndexes = Object.fromEntries(manifest.tools.map((tool) => [tool.id, tool.sprite_index])) as Record<ToolId, number>;

  return (
    <main className="app-shell">
      <header className="metric-strip">
        <div className="brand"><div className="brand-mark"><CloudSun weight="duotone" /></div><div><strong>Heat<span className="rx">Rx</span></strong><span>Diagnose the heat. Prescribe the city.</span></div></div>
        <div className="metric-group">
          <div className="metric"><span>Heat exposure</span><strong>{snapshot.metrics.exposure_reduction_pct.toFixed(1)}%</strong><small>reduction</small></div>
          <div className="metric"><span>Portfolio</span><strong>{formatPaise(snapshot.metrics.cost_paise)}</strong><small>of {formatPaise(manifest.defaults.budget_paise)}</small></div>
          <div className="metric"><span>Water</span><strong>{formatInteger(snapshot.metrics.water_lpd)} L</strong><small>daily</small></div>
          <div className="metric"><span>Land</span><strong>{formatInteger(snapshot.metrics.land_m2)} m²</strong><small>allocated</small></div>
        </div>
        <div className="status-pill"><span /> Synthetic block</div>
      </header>

      <aside className="lens-rail" aria-label="Scientific lenses">
        <span className="rail-label">Lenses</span>
        {lensOptions.map((lens) => {
          const Icon = lens.icon;
          return <button key={lens.id} className={state.activeLens === lens.id ? "active" : ""} aria-label={`${lens.label} lens`} title={lens.label} onClick={() => state.setActiveLens(lens.id)}><Icon weight="duotone" /><span>{lens.label}</span></button>;
        })}
      </aside>

      <section className="world-panel">
        <div className="world-title"><span>Jaipur · Ward 58</span><strong>{lensOptions.find((option) => option.id === state.activeLens)?.label} lens</strong></div>
        <HeatWorld
          baseline={baseline}
          field={snapshot.field}
          lens={state.activeLens}
          snapshot={snapshot}
          selectedCell={state.selectedCell}
          activeTool={state.activeTool}
          backgroundUrl={manifest.background_url}
          spriteSheetUrl={manifest.sprite_sheet_url}
          spriteIndexes={spriteIndexes}
          onHover={sendPreview}
          onSelect={state.setSelectedCell}
          onCommit={commit}
        />
        <div className="legend"><span>Cooler</span><i /><span>Hotter</span></div>
        {snapshot.warning && <div className="map-warning"><Warning weight="fill" />{snapshot.warning}</div>}
      </section>

      <aside className="inspector">
        <div className="inspector-heading"><div><span>Selected cell</span><strong>{coordinates.x + 1} · {coordinates.y + 1}</strong></div><MapPin weight="duotone" /></div>
        <div className="temperature-card"><span>Surface temperature</span><strong>{formatTemperature(selectedTemperature)}</strong><small>{formatTemperatureDelta(selectedTemperature - (baseline.fields.surface_k[state.selectedCell] ?? selectedTemperature))} delta</small></div>
        <section><h2>Why it is hot</h2>{inspection?.fingerprints.slice(0, 3).map((fingerprint) => <div className="factor" key={fingerprint.name}><span>{fingerprint.name}</span><div><i style={{ width: `${fingerprint.value * 100}%` }} /></div><b>{Math.round(fingerprint.value * 100)}</b></div>)}{inspection?.fingerprints[0] && <div className="cause-callout"><Sun weight="duotone" /><p><strong>Dominant mechanism</strong>{inspection.fingerprints[0].name} is the strongest local heat driver.</p></div>}</section>
        <section><h2>Would respond to</h2>{inspection?.recommendations.slice(0, 3).map((recommendation, index) => <div className="recommendation" key={recommendation.label}><span>{index + 1}</span><strong>{recommendation.label}</strong><small>{recommendation.benefit.toFixed(1)} person·K·h</small></div>)}</section>
        <div className="evidence-note"><CheckCircle weight="fill" /><p><strong>Physics-owned recommendation</strong>Derived from the bundle’s response fields, not UI rules.</p></div>
        <div className="uncertainty-note"><Warning weight="fill" /><p><strong>Development evidence</strong>Uncertainty bands unlock with validated benchmark bundles.</p></div>
      </aside>

      <footer className="tool-dock">
        <div className="dock-label"><Leaf weight="duotone" /><span>Prescribe</span></div>
        <div className="tools">
          {manifest.tools.map((tool) => {
            const Icon = toolIcons[tool.id];
            return <button key={tool.id} className={state.activeTool === tool.id ? "active" : ""} onClick={() => state.setActiveTool(state.activeTool === tool.id ? null : tool.id)}><Icon weight="duotone" /><span>{tool.label}</span><small>{formatPaise(tool.cost_paise)}</small></button>;
          })}
        </div>
        <div className="dock-actions">
          <button className="undo" disabled={snapshot.placements.length === 0} onClick={() => workerRef.current?.postMessage({ type: "undo" })}><ArrowCounterClockwise />Undo</button>
          <button className="optimize" onClick={() => workerRef.current?.postMessage({ type: "optimize" })}><Sparkle weight="fill" />Optimize</button>
        </div>
      </footer>
    </main>
  );
}
