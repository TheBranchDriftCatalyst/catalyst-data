/**
 * The canonical read layer — ADR-0015 §7's `src/data/canonical/`.
 *
 * Reads `/v1/seats`, `/v1/seats/{seat_id}`, `/v1/officials` and `/v1/findings`, all of which
 * PostgreSQL answers, and returns `Sourced<T, CanonicalProvenance>`. The `store: "canonical"`
 * discriminant makes these values nominally non-interchangeable with anything from the
 * projection, so a component handed one cannot render it as graph data and vice versa — the
 * merge SPEC §13.1 prohibits becomes a compile error rather than a rendering bug nobody
 * notices.
 *
 * Nothing here reads `schema.d.ts`: the response types arrive re-exported from `../../api/`,
 * which ADR-0015 §7 makes the only directory permitted to touch the generated artifact.
 *
 * # A FAILED READ IS NOT AN EMPTY RESULT
 *
 * `ReadResult<T>` is a discriminated union, and that is the whole design of this file. The
 * backend already refuses to answer an unavailable database with an empty page — it returns
 * 503 — and this layer must not undo that by mapping a failure to `[]` on the way to the
 * renderer. An empty table says "we looked and there is nothing"; a failed read says "we
 * could not look". Those are different claims and only one of them is ever true at a time.
 *
 * So there is deliberately no `seats: SeatSummary[]` accessor and no `?? []` anywhere below.
 * A caller must handle `ok: false` to get at the data, which is how the distinction survives
 * contact with a component that just wants to map over an array.
 */

import type {
  ChangeEntry,
  ChangeWindow,
  DigestInventory,
  FindingItem,
  Official,
  OrganizationDetail,
  OrganizationSummary,
  SeatDetail,
  SeatSummary,
  SpineClient,
  WireCanonicalProvenance,
} from "../../api/client";
import type { CanonicalProvenance, Sourced } from "../../provenance";

/** A read that did not happen. Carries WHY, because "unavailable" is an answer. */
export type ReadFailure = {
  readonly ok: false;
  /** HTTP status when the server answered, `null` when the request never completed. */
  readonly status: number | null;
  readonly reason: string;
};

export type ReadResult<T> =
  | { readonly ok: true; readonly value: Sourced<T, CanonicalProvenance> }
  | ReadFailure;

export function isFailure<T>(result: ReadResult<T>): result is ReadFailure {
  return !result.ok;
}

/** One page of a paginated canonical read. */
export type Page<T> = {
  readonly items: readonly T[];
  readonly returned: number;
  readonly limit: number;
  readonly next_cursor: string | null;
};

/**
 * Lift the wire provenance into the render type.
 *
 * Explicit rather than a structural pass-through, so the `store` literal is written HERE —
 * one place that decides a value is canonical, auditable by grep. A spread would make any
 * future wire field silently become render provenance.
 */
function canonical(wire: WireCanonicalProvenance): CanonicalProvenance {
  return {
    store: "canonical",
    authoritative_revision: wire.authoritative_revision ?? null,
    dataset_epoch: wire.dataset_epoch ?? null,
    dataset_id: wire.dataset_id,
    effective_on: wire.effective_on,
  };
}

/**
 * Turn an `openapi-fetch` outcome into a `ReadResult`.
 *
 * The error branch reports the server's own `detail` when it sent one. The spine redacts
 * credentials out of that text before it leaves the process (`api/main.py::_redact`), so
 * surfacing it is safe and is the difference between "PostgreSQL unavailable" and a blank
 * screen the operator has to guess about.
 */
function settle<W extends { data: T; provenance: WireCanonicalProvenance }, T>(
  outcome: { data?: W; error?: unknown; response: Response },
): ReadResult<T> {
  if (outcome.data) {
    return {
      ok: true,
      value: { data: outcome.data.data, provenance: canonical(outcome.data.provenance) },
    };
  }
  const detail =
    typeof outcome.error === "object" && outcome.error !== null && "detail" in outcome.error
      ? String((outcome.error as { detail: unknown }).detail)
      : `HTTP ${outcome.response.status}`;
  return { ok: false, status: outcome.response.status, reason: detail };
}

function thrown(error: unknown): ReadFailure {
  return {
    ok: false,
    status: null,
    reason: error instanceof Error ? error.message : String(error),
  };
}

/** `GET /v1/seats` — the offices, with the occupancy decided from published facts. */
export async function readSeats(
  client: SpineClient,
  query: { limit?: number; cursor?: string } = {},
): Promise<ReadResult<Page<SeatSummary>>> {
  try {
    return settle(await client.GET("/v1/seats", { params: { query } }));
  } catch (error) {
    return thrown(error);
  }
}

/** `GET /v1/organizations` — organizations heard of, and how many memberships are observed. */
export async function readOrganizations(
  client: SpineClient,
  query: { limit?: number; cursor?: string } = {},
): Promise<ReadResult<Page<OrganizationSummary>>> {
  try {
    return settle(await client.GET("/v1/organizations", { params: { query } }));
  } catch (error) {
    return thrown(error);
  }
}

/** `GET /v1/organizations/{organization_id}` — one body and every membership observed for it. */
export async function readOrganization(
  client: SpineClient,
  organizationId: string,
): Promise<ReadResult<OrganizationDetail>> {
  try {
    return settle(
      await client.GET("/v1/organizations/{organization_id}", {
        params: { path: { organization_id: organizationId } },
      }),
    );
  } catch (error) {
    return thrown(error);
  }
}

/** `GET /v1/seats/{seat_id}` — one office, its published facts and their evidence. */
export async function readSeat(
  client: SpineClient,
  seatId: string,
): Promise<ReadResult<SeatDetail>> {
  try {
    return settle(
      await client.GET("/v1/seats/{seat_id}", { params: { path: { seat_id: seatId } } }),
    );
  } catch (error) {
    return thrown(error);
  }
}

/** `GET /v1/officials` — people with a published OCCUPIES fact. */
export async function readOfficials(
  client: SpineClient,
  query: { limit?: number; cursor?: string } = {},
): Promise<ReadResult<Page<Official>>> {
  try {
    return settle(await client.GET("/v1/officials", { params: { query } }));
  } catch (error) {
    return thrown(error);
  }
}

/** `GET /v1/findings` — the review queue, oldest outstanding first. */
export async function readFindings(
  client: SpineClient,
  query: { limit?: number; cursor?: string } = {},
): Promise<ReadResult<Page<FindingItem>>> {
  try {
    return settle(await client.GET("/v1/findings", { params: { query } }));
  } catch (error) {
    return thrown(error);
  }
}

/**
 * One page of the change stream. `Page<T>` plus the WINDOW the page can prove.
 *
 * The window is not optional and there is no accessor that drops it, for the same reason
 * `ReadResult` has no `?? []`: a list of changes without its bounds is a list that looks
 * like the whole feed. `through` and `after` are what make it a slice.
 */
export type ChangeFeedPage = Page<ChangeEntry> & {
  readonly window: ChangeWindow;
};

/** `GET /v1/changes` — the feed, oldest first, with each entry's continuity. */
export async function readChanges(
  client: SpineClient,
  query: { limit?: number; cursor?: string } = {},
): Promise<ReadResult<ChangeFeedPage>> {
  try {
    return settle(await client.GET("/v1/changes", { params: { query } }));
  } catch (error) {
    return thrown(error);
  }
}

/** `GET /v1/digests` — the four digest families, each in its own shape. */
export async function readDigests(
  client: SpineClient,
): Promise<ReadResult<DigestInventory>> {
  try {
    return settle(await client.GET("/v1/digests", {}));
  } catch (error) {
    return thrown(error);
  }
}
