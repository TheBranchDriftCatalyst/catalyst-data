/**
 * PROVISIONAL host-app surface — read the boundary note before using.
 *
 * `catalyst-data-ui/src/api/client.ts` reaches four path families that do
 * not obviously belong to a mountable data SDK:
 *
 *   - `/domains`                         the host's registry of domains
 *   - `/<domain>/documents[/<id>]`       per-domain document lists
 *   - `/<domain>/bills[/...]`           congress-specific partitioned assets
 *   - `/media/documents/...`            media-ingest transcripts, speakers,
 *                                       annotations, diarization
 *   - `/docs/<id>/text`                 raw document text
 *
 * These describe *what the catalyst-data host app happens to serve*, not a
 * capability every mount point will have. portfoliarr has no congress
 * bills; research-desk has no media-ingest diarization. Absorbing them
 * into the SDK's core contract would make every host implement endpoints
 * it does not have.
 *
 * So they live here, behind `client.host`, typed generically — the caller
 * names the row shape, because the SDK does not own these schemas. The
 * open question for a later stage is whether these move to per-domain
 * plugin packages (`data-sdk-ui/congress`, `data-sdk-ui/media`) or stay
 * with the host app entirely. Nothing in `src/components` depends on this
 * namespace today; that is deliberate.
 */

import type { DataSdkTransport } from "./http";

export class HostResource {
  constructor(private readonly transport: DataSdkTransport) {}

  /** `GET <base>/domains` — the host's registered domain list. */
  domains<TDomain = unknown>(signal?: AbortSignal): Promise<TDomain[]> {
    return this.transport.getJson<TDomain[]>("/domains", { signal }).then((d) => d ?? []);
  }

  /** `GET <base>/<domain>/documents` */
  domainDocuments<TDoc = unknown>(domainSlug: string, signal?: AbortSignal): Promise<TDoc[]> {
    return this.transport
      .getJson<TDoc[]>(`/${encodeURIComponent(domainSlug)}/documents`, { signal })
      .then((d) => d ?? []);
  }

  /** `GET <base>/<domain>/documents/<id>` */
  domainDocument<TDoc = unknown>(
    domainSlug: string,
    id: string,
    signal?: AbortSignal,
  ): Promise<TDoc | null> {
    return this.transport.getJson<TDoc>(
      `/${encodeURIComponent(domainSlug)}/documents/${encodeURIComponent(id)}`,
      { signal, tolerate: [404] },
    );
  }

  /** `GET <base>/<domain>/bills` */
  bills<TBill = unknown>(domainSlug: string, signal?: AbortSignal): Promise<TBill[]> {
    return this.transport
      .getJson<TBill[]>(`/${encodeURIComponent(domainSlug)}/bills`, { signal })
      .then((b) => b ?? []);
  }

  /** `GET <base>/<domain>/bills/<partition>` */
  bill<TBill = unknown>(
    domainSlug: string,
    partition: string,
    signal?: AbortSignal,
  ): Promise<TBill | null> {
    return this.transport.getJson<TBill>(
      `/${encodeURIComponent(domainSlug)}/bills/${encodeURIComponent(partition)}`,
      { signal, tolerate: [404] },
    );
  }

  /** `GET <base>/<domain>/bills/<partition>/<asset>` */
  billAsset<TRows = unknown>(
    domainSlug: string,
    partition: string,
    name: string,
    signal?: AbortSignal,
  ): Promise<TRows | null> {
    return this.transport.getJson<TRows>(
      `/${encodeURIComponent(domainSlug)}/bills/${encodeURIComponent(partition)}/${encodeURIComponent(name)}`,
      { signal, tolerate: [404] },
    );
  }

  /** `GET <base>/media/documents[/<id>][/<sub>]` — media-ingest payloads. */
  mediaDocuments<TDoc = unknown>(signal?: AbortSignal): Promise<TDoc[]> {
    return this.transport.getJson<TDoc[]>("/media/documents", { signal }).then((d) => d ?? []);
  }

  mediaDocument<TDoc = unknown>(id: string, signal?: AbortSignal): Promise<TDoc | null> {
    return this.transport.getJson<TDoc>(`/media/documents/${encodeURIComponent(id)}`, {
      signal,
      tolerate: [404],
    });
  }

  /** One media sub-resource: `transcription`, `diarization`, `chunks`, … */
  mediaSubResource<T = unknown>(id: string, sub: string, signal?: AbortSignal): Promise<T | null> {
    return this.transport.getJson<T>(
      `/media/documents/${encodeURIComponent(id)}/${encodeURIComponent(sub)}`,
      { signal, tolerate: [404] },
    );
  }

  /** `GET <base>/docs/<id>/text` — raw source text for a document. */
  async documentText(docId: string, signal?: AbortSignal): Promise<string | null> {
    const res = await this.transport.request(
      `/docs/${encodeURIComponent(docId)}/text`,
      { method: "GET" },
      { signal },
    );
    if (!res.ok) return null;
    return res.text();
  }
}
