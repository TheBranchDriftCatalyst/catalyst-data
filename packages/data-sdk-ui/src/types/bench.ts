/**
 * Response shapes for the bench endpoints that are *not* part of the
 * report schema proper. See `./benchmark.ts` for the report itself.
 */

/** `GET <base>/bench/runs` */
export interface RunIndex {
  runs?: string[];
  latest?: string | null;
  live?: string | null;
}

/** `GET <base>/bench/ground-truth` — the list of available GT sets. */
export interface GroundTruthList {
  names: string[];
  uri: string;
}

/**
 * Narrow view of `report.json` for callers that only read scores +
 * ground-truth meta. The full schema is `BenchmarkReport`; this is the
 * subset the badge and trend rails consume, kept structurally
 * compatible so a `BenchmarkReport` satisfies it.
 */
export interface RunReportGroundTruth {
  available: boolean;
  reference_model?: string;
  manually_reviewed?: boolean;
  mention_count?: number;
}

export interface RunModelEntry {
  name: string;
  type: string;
  scores?: Record<string, number | undefined>;
  /** Free-form per-model stats bag; fields vary by model type. */
  stats?: Record<string, unknown>;
}

export interface RunReport {
  generated_at: string;
  model_count: number;
  model_names: string[];
  ground_truth?: RunReportGroundTruth;
  models: RunModelEntry[];
}
