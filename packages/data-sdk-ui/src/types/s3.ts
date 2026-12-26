/**
 * Object-store explorer schema.
 *
 * Ported from `catalyst-data-ui/src/api/client.ts`, where these interfaces
 * were interleaved with the hardcoded fetch calls. Split out here so the
 * types are consumable without dragging in a transport.
 */

export interface S3Folder {
  prefix: string;
  name: string;
  /** Aggregated size across all descendant objects (only with `with_stats=true`). */
  total_size?: number;
  /** Number of descendant files (only with `with_stats=true`). */
  file_count?: number;
  /** Most-recent `last_modified` of any descendant (only with `with_stats=true`). */
  last_modified?: string;
}

export interface S3PrefixStats {
  total_size: number;
  file_count: number;
  folder_count: number;
  immediate_files: number;
  last_modified: string;
}

export interface S3File {
  key: string;
  name: string;
  size: number;
  last_modified: string;
}

export interface S3ListResult {
  prefix: string;
  folders: S3Folder[];
  files: S3File[];
  truncated: boolean;
}

export interface S3FolderStats {
  total_size: number;
  file_count: number;
  last_modified: string;
}

export type S3FolderStatsResponse =
  | {
      prefix: string;
      status: "ready";
      age_seconds: number;
      folder_stats: Record<string, S3FolderStats>;
      prefix_stats: S3PrefixStats;
    }
  | { prefix: string; status: "computing" };

export interface S3ReadResult {
  key: string;
  size: number;
  content_type: string;
  format: string;
  data: unknown;
  total_lines?: number;
  truncated?: boolean;
  error?: string;
  preview?: string;
}

export interface S3SearchHit {
  key: string;
  name: string;
  size: number;
  last_modified: string;
  score: number;
  /** Indices into `key` of matched query characters (for highlighting). */
  match_indices: number[];
}

export interface S3SearchResult {
  q: string;
  prefix: string;
  total: number;
  hits: S3SearchHit[];
}

export interface S3DeleteResult {
  deleted: number;
  /** Single-object deletes echo the key; prefix deletes echo the prefix. */
  key?: string;
  prefix?: string;
  /** Set when the target didn't exist — the operation is idempotent. */
  missing?: boolean;
  /** Set on a dry-run prefix delete (confirm=false). */
  would_delete?: number;
  dry_run?: boolean;
  errors?: unknown[];
}
