/**
 * Object-store resource.
 *
 * Ported from `catalyst-data-ui/src/api/client.ts`, where `s3RawUrl` and
 * the two delete helpers reached past the (already hardcoded) `apiFetch`
 * and wrote `/viewer/api/s3/...` inline. Here they go through
 * `transport.url`, so the raw-bytes URL handed to `<img>`/`<video>` is on
 * the same injected origin as everything else.
 */

import type { DataSdkTransport } from "./http";
import type {
  S3DeleteResult,
  S3FolderStatsResponse,
  S3ListResult,
  S3ReadResult,
  S3SearchResult,
} from "../types/s3";

export class S3Resource {
  constructor(private readonly transport: DataSdkTransport) {}

  async list(prefix = "", delimiter = "/", signal?: AbortSignal): Promise<S3ListResult> {
    const result = await this.transport.getJson<S3ListResult>("/s3/list", {
      query: { prefix, delimiter },
      signal,
    });
    return result ?? { prefix, folders: [], files: [], truncated: false };
  }

  folderStats(prefix = "", signal?: AbortSignal): Promise<S3FolderStatsResponse | null> {
    return this.transport.getJson<S3FolderStatsResponse>("/s3/folder_stats", {
      query: { prefix },
      signal,
    });
  }

  read(key: string, maxLines = 500, signal?: AbortSignal): Promise<S3ReadResult | null> {
    return this.transport.getJson<S3ReadResult>("/s3/read", {
      query: { key, max_lines: maxLines },
      signal,
    });
  }

  search(
    q: string,
    prefix = "",
    limit = 200,
    signal?: AbortSignal,
  ): Promise<S3SearchResult | null> {
    return this.transport.getJson<S3SearchResult>("/s3/search", {
      query: { q, prefix, limit },
      signal,
    });
  }

  /** URL for streaming raw object bytes — `<img>`, `<audio>`, `<video>`, downloads. */
  rawUrl(key: string, download = false): string {
    return this.transport.url("/s3/raw", download ? { key, download: true } : { key });
  }

  deleteObject(key: string, signal?: AbortSignal): Promise<S3DeleteResult> {
    return this.transport.sendJson<S3DeleteResult>("DELETE", "/s3/object", undefined, {
      query: { key },
      signal,
    });
  }

  deletePrefix(prefix: string, confirm = false, signal?: AbortSignal): Promise<S3DeleteResult> {
    return this.transport.sendJson<S3DeleteResult>("DELETE", "/s3/prefix", undefined, {
      query: { prefix, confirm },
      signal,
    });
  }
}
