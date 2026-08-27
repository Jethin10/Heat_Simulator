export const TOOL_IDS = ["tree", "water", "roof", "pavement", "green"] as const;
export type ToolId = (typeof TOOL_IDS)[number];
export type LensId = "thermal" | "radiation" | "airflow" | "exposure" | "regret";

export interface ToolDefinition {
  id: ToolId;
  label: string;
  cost_paise: number;
  water_lpd: number;
  land_m2: number;
  sprite_index: number;
  porosity_delta: number;
}

export interface AssetReference {
  url: string;
  bytes: number;
  sha256: string;
}

export interface BlockManifest {
  block_id: string;
  kernel_version: number;
  grid: { w: number; h: number; cell_size_m: number };
  assets: Record<string, AssetReference>;
  background_url: string;
  sprite_sheet_url: string;
  tools: ToolDefinition[];
  defaults: { budget_paise: number; water_lpd: number; land_m2: number };
  meta_url: string;
}

export interface BaselineBundle {
  block_id: string;
  grid: { w: number; h: number; cell_size_m: number };
  fields: {
    surface_k: number[];
    air_k: number[];
    mrt_k: number[];
    utci_k: number[];
    population: number[];
    land_class: number[];
    fingerprints: number[];
    tool_exposure: Array<number | null>;
    vent_sensitivity: number[];
  };
  fingerprint_names: string[];
  summary: {
    exposure_person_k_h: number;
    surface_min_k: number;
    surface_max_k: number;
  };
}

export interface Placement {
  id: number;
  tool: ToolId;
  cell: number;
}

export interface PortfolioMetrics {
  cost_paise: number;
  water_lpd: number;
  land_m2: number;
  exposure_person_k_h: number;
  exposure_reduction_pct: number;
}

export interface EngineSnapshot {
  field: Float32Array;
  placements: Placement[];
  metrics: PortfolioMetrics;
  previewCell: number | null;
  warning: string | null;
}
