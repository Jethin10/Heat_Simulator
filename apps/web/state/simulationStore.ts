import { create } from "zustand";
import type {
  BaselineBundle,
  BlockManifest,
  EngineSnapshot,
  LensId,
  ToolId,
} from "@/types/simulation";

interface SimulationState {
  status: "loading" | "ready" | "error";
  error: string | null;
  manifest: BlockManifest | null;
  baseline: BaselineBundle | null;
  snapshot: EngineSnapshot | null;
  activeLens: LensId;
  activeTool: ToolId | null;
  selectedCell: number;
  hoverCell: number | null;
  setReady: (manifest: BlockManifest, baseline: BaselineBundle, snapshot: EngineSnapshot) => void;
  setSnapshot: (snapshot: EngineSnapshot) => void;
  setError: (message: string) => void;
  setActiveLens: (lens: LensId) => void;
  setActiveTool: (tool: ToolId | null) => void;
  setSelectedCell: (cell: number) => void;
  setHoverCell: (cell: number | null) => void;
}

export const useSimulationStore = create<SimulationState>((set) => ({
  status: "loading",
  error: null,
  manifest: null,
  baseline: null,
  snapshot: null,
  activeLens: "thermal",
  activeTool: "tree",
  selectedCell: 820,
  hoverCell: null,
  setReady: (manifest, baseline, snapshot) => set({ status: "ready", manifest, baseline, snapshot }),
  setSnapshot: (snapshot) => set({ snapshot }),
  setError: (error) => set({ status: "error", error }),
  setActiveLens: (activeLens) => set({ activeLens }),
  setActiveTool: (activeTool) => set({ activeTool }),
  setSelectedCell: (selectedCell) => set({ selectedCell }),
  setHoverCell: (hoverCell) => set({ hoverCell }),
}));
