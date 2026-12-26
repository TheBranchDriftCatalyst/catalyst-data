/**
 * The change stream's client: a PURE reducer over frames, plus the hook that feeds it.
 *
 * `src/data/canonical/` because the stream reads authoritative PostgreSQL like every
 * other canonical read (ADR-0015 §7's directory table), and because the panel must not be
 * where the socket's state machine lives — the distinctions below are the whole point of
 * the surface and a component is the worst place to keep them.
 *
 * # THREE THINGS A SOCKET UI GETS WRONG, AND HOW EACH IS PREVENTED HERE
 *
 * 1. **A dropped connection rendered as a quiet system.** `Liveness` is five states, not
 *    two, and the two that matter are `listening` — open, quiet, and the server's promised
 *    heartbeat arrived recently — versus `unheard`, where the socket is open and the
 *    server has gone past its own published cadence. "Nothing is happening" and "we
 *    stopped listening" are different claims and they get different words. The server
 *    publishes `heartbeat_seconds` in its opening frame precisely so this client can tell
 *    them apart rather than guessing a timeout.
 *
 * 2. **A revision gap smoothed into a list.** Entries are never stored bare: a
 *    `ChangeEntry` carries its own `continuity`, so there is no array of events here for a
 *    renderer to map over without it. `gaps` and `undelivered` are counted as they arrive
 *    so the panel does not have to re-derive them.
 *
 * 3. **A bounded view implying it is the whole record.** The display list is capped — an
 *    unbounded one in a long-lived tab is a leak — and the number dropped is COUNTED and
 *    reported. A silently truncated list is a completeness claim nothing proves, which is
 *    the same defect as the empty page that was really a failed read.
 *
 * NOTHING HERE INVENTS AN ENTRY. There is no sample revision, no placeholder event and no
 * optimistic insert. Before the first frame the view is `connecting` and the entry list is
 * empty, and those are two different statements from "the feed is empty".
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { ModuleHost } from "@gov-os/web-contract";

import {
  CHANGE_STREAM_PATH,
  type ChangeEntry,
  type ChangeStreamFrame,
  type StreamCompleteness,
  type StreamOpened,
  type StreamRead,
} from "../../api/client";

/**
 * Entries retained for display. Bounded because an unbounded list in a tab left open for a
 * day is a leak, and the acceptance loop on the dev cluster commits continuously.
 *
 * The cap is honest rather than silent: `discarded` counts what fell off, and the panel
 * says so and points at `GET /v1/changes` for the rest.
 */
export const RETAINED_ENTRIES = 200;

/** Events the socket asks for behind the head, so a freshly opened panel is not blank. */
export const BACKFILL = 25;

/**
 * How far past the promised heartbeat cadence counts as "we stopped hearing from it".
 *
 * A multiple rather than a fixed number of seconds: the cadence is the SERVER's promise
 * and is published in the opening frame, so the threshold is derived from it instead of
 * duplicated here. Generous enough that one late poll is not an alarm, tight enough that a
 * dead connection does not read as calm for a minute.
 */
export const SILENCE_TOLERANCE = 2.5;

/** Where the socket stands. A union, because the four are not degrees of one thing. */
export type StreamConnection =
  /** The socket is open and the opening frame has not arrived. NOT "the feed is empty". */
  | { readonly phase: "connecting" }
  /**
   * The socket never opened, or dropped without a server frame. A TRANSPORT failure: the
   * spine said nothing, so nothing is known about the feed.
   */
  | { readonly phase: "failed"; readonly reason: string }
  /** Open, with the server's declared origin and cadence. */
  | { readonly phase: "open"; readonly opened: StreamOpened }
  /**
   * The SERVER closed it, on purpose, and said why — an epoch change, an uninitialised
   * dataset, a refused cursor. Distinct from `failed`: this is an answer, and it is
   * re-readable from `GET /v1/changes`.
   */
  | {
      readonly phase: "closed";
      readonly reason: string;
      readonly opened: StreamOpened | null;
    };

/** What the panel renders. Accumulated by `applyFrame`, which is pure. */
export type ChangeStreamState = {
  readonly connection: StreamConnection;
  /** Newest first, for display. Each entry carries its own continuity. */
  readonly entries: readonly ChangeEntry[];
  /** Entries dropped off the end of the retained window. Reported, never hidden. */
  readonly discarded: number;
  /** The socket's own completeness claim. Null until the first frame carrying one. */
  readonly completeness: StreamCompleteness | null;
  /** Whether the server's last poll of the table succeeded. Null before the first beat. */
  readonly read: StreamRead | null;
  /** When the server last said anything, as `Date.now()`. Null before the first frame. */
  readonly lastFrameAt: number | null;
  /** Revisions inside the delivered window that announced nothing. ACCOUNTED silence. */
  readonly silentRevisions: number;
  /** Intervals this socket could not account for. A LOSS, counted separately. */
  readonly undelivered: number;
};

export const INITIAL_STREAM_STATE: ChangeStreamState = {
  connection: { phase: "connecting" },
  entries: [],
  discarded: 0,
  completeness: null,
  read: null,
  lastFrameAt: null,
  silentRevisions: 0,
  undelivered: 0,
};

/**
 * Proof that a switch covered every member of a union. Same guard as `SpineHome`.
 *
 * Declared here as well rather than imported from a panel: a data module must not depend
 * on a panel, and `src/panels/` → `src/data/` is the only permitted direction.
 */
function unhandled(value: never): never {
  throw new Error(`unhandled union member: ${JSON.stringify(value)}`);
}

/**
 * Fold one frame into the state. PURE — no socket, no clock, no React.
 *
 * `at` is passed in rather than read from `Date.now()` so the liveness rule is testable
 * without waiting for real time to pass, and so one frame cannot be folded twice with two
 * different timestamps.
 *
 * The `switch` is exhaustive over `ChangeStreamFrame["type"]` with a `never` fallthrough,
 * so a frame type added to the backend's union and regenerated into `schema.d.ts` is a
 * COMPILE ERROR here rather than a frame silently ignored — which for this surface would
 * mean a stream that quietly stopped reporting something.
 */
export function applyFrame(
  state: ChangeStreamState,
  frame: ChangeStreamFrame,
  at: number,
): ChangeStreamState {
  switch (frame.type) {
    case "stream_opened":
      return {
        ...state,
        connection: { phase: "open", opened: frame },
        lastFrameAt: at,
      };

    case "change": {
      const continuity = frame.entry.continuity;
      const entries = [frame.entry, ...state.entries];
      const kept = entries.slice(0, RETAINED_ENTRIES);
      return {
        ...state,
        entries: kept,
        discarded: state.discarded + (entries.length - kept.length),
        completeness: frame.completeness,
        lastFrameAt: at,
        // The two readings of a jump are counted SEPARATELY and neither is folded into
        // the other. Accounted silence is the normal case and a loss is an incident; one
        // number covering both would make the normal case look like an incident, which is
        // how an honest signal becomes one nobody reads.
        silentRevisions:
          state.silentRevisions +
          (continuity.status === "revisions_without_events" ? continuity.count : 0),
        undelivered: state.undelivered + (continuity.status === "undelivered" ? 1 : 0),
      };
    }

    case "heartbeat":
      return {
        ...state,
        read: frame.read,
        completeness: frame.completeness,
        lastFrameAt: at,
      };

    case "stream_closed":
      return {
        ...state,
        connection: {
          phase: "closed",
          reason: frame.reason,
          opened: state.connection.phase === "open" ? state.connection.opened : null,
        },
        completeness: frame.completeness ?? state.completeness,
        lastFrameAt: at,
      };

    default:
      return unhandled(frame);
  }
}

/**
 * Whether the stream is still being heard from. THE DROPPED-VERSUS-QUIET DISTINCTION.
 *
 * Five states, and the pair that matters is `listening` versus `unheard`. The server
 * promised in its opening frame to say something every `heartbeat_seconds`; silence
 * materially past that is evidence about the CONNECTION, not about the government. A UI
 * with only "connected" and "disconnected" has to pick one of those two readings and it
 * always picks the reassuring one.
 *
 * `silentFor` is reported in both so the viewer sees the number the judgement was made on
 * rather than a bare verdict.
 */
export type Liveness =
  | { readonly state: "connecting" }
  | { readonly state: "failed"; readonly reason: string }
  | { readonly state: "closed"; readonly reason: string }
  | {
      readonly state: "listening";
      readonly silentFor: number;
      readonly heartbeatSeconds: number;
    }
  | {
      readonly state: "unheard";
      readonly silentFor: number;
      readonly heartbeatSeconds: number;
    };

export function liveness(state: ChangeStreamState, now: number): Liveness {
  const connection = state.connection;
  switch (connection.phase) {
    case "connecting":
      return { state: "connecting" };
    case "failed":
      return { state: "failed", reason: connection.reason };
    case "closed":
      return { state: "closed", reason: connection.reason };
    case "open": {
      const heartbeatSeconds = connection.opened.heartbeat_seconds;
      const silentFor = (now - (state.lastFrameAt ?? now)) / 1000;
      return silentFor > heartbeatSeconds * SILENCE_TOLERANCE
        ? { state: "unheard", silentFor, heartbeatSeconds }
        : { state: "listening", silentFor, heartbeatSeconds };
    }
    default:
      return unhandled(connection);
  }
}

/**
 * A frame, or a stated reason the message could not be read.
 *
 * A socket delivers text, and `JSON.parse` on untrusted text throws. Returning the failure
 * rather than throwing keeps a malformed message from tearing down a working stream — and
 * keeps it from being silently dropped, which would be a gap the server knows nothing
 * about and so cannot report.
 */
export type ParsedFrame =
  | { readonly ok: true; readonly frame: ChangeStreamFrame }
  | { readonly ok: false; readonly reason: string };

export function parseFrame(data: unknown): ParsedFrame {
  if (typeof data !== "string") {
    return { ok: false, reason: "the socket delivered a non-text message" };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(data);
  } catch (error) {
    return {
      ok: false,
      reason: `the socket delivered unparseable JSON: ${
        error instanceof Error ? error.message : String(error)
      }`,
    };
  }
  if (typeof parsed !== "object" || parsed === null || !("type" in parsed)) {
    return { ok: false, reason: "the socket delivered a message with no frame type" };
  }
  const type = (parsed as { type: unknown }).type;
  if (
    type !== "stream_opened" &&
    type !== "change" &&
    type !== "heartbeat" &&
    type !== "stream_closed"
  ) {
    return { ok: false, reason: `unknown frame type ${JSON.stringify(type)}` };
  }
  return { ok: true, frame: parsed as ChangeStreamFrame };
}

/**
 * Subscribe to the change stream for the life of the component.
 *
 * ONE socket, opened once, closed on teardown. The effect depends on `host.socket` alone,
 * so a parent re-render does not reconnect — a reconnect loop would show as a stream that
 * is permanently `connecting`, which is the state that looks most like a backend problem.
 *
 * NO AUTOMATIC RECONNECT, and that is deliberate for P0. A silent reconnect would start a
 * NEW socket with a new origin, and everything the old one delivered would merge into the
 * same list with a continuity gap that the server — which never saw the break — cannot
 * report. The honest alternative is to tell the viewer the connection ended and let them
 * reconnect, which `reconnect` does by remounting the socket explicitly.
 */
export function useChangeStream(host: ModuleHost): {
  readonly state: ChangeStreamState;
  readonly liveness: Liveness;
  readonly reconnect: () => void;
} {
  const [state, setState] = useState<ChangeStreamState>(INITIAL_STREAM_STATE);
  const [attempt, setAttempt] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const socket = host.socket;
  const closedByServer = useRef(false);

  useEffect(() => {
    closedByServer.current = false;
    setState(INITIAL_STREAM_STATE);

    let live: WebSocket;
    try {
      live = socket(`${CHANGE_STREAM_PATH}?backfill=${BACKFILL}`);
    } catch (error) {
      setState((previous) => ({
        ...previous,
        connection: {
          phase: "failed",
          reason: error instanceof Error ? error.message : String(error),
        },
      }));
      return;
    }

    const onMessage = (event: MessageEvent<unknown>) => {
      const parsed = parseFrame(event.data);
      if (!parsed.ok) {
        // A message we cannot read is a message we cannot account for, so the stream is
        // reported as failed rather than left looking healthy with one frame missing.
        setState((previous) => ({
          ...previous,
          connection: { phase: "failed", reason: parsed.reason },
        }));
        return;
      }
      if (parsed.frame.type === "stream_closed") {
        closedByServer.current = true;
      }
      setState((previous) => applyFrame(previous, parsed.frame, Date.now()));
    };

    const onClose = (event: CloseEvent) => {
      // A `stream_closed` frame already said why, with far more than a close code can
      // carry. Overwriting it with "the connection closed" would replace the server's
      // reason with a tautology.
      if (closedByServer.current) return;
      setState((previous) => ({
        ...previous,
        connection: {
          phase: "failed",
          reason: `the connection closed without a reason from the server (code ${event.code}). Nothing is known about changes after this point.`,
        },
      }));
    };

    const onError = () => {
      if (closedByServer.current) return;
      setState((previous) => ({
        ...previous,
        connection: {
          phase: "failed",
          reason:
            "the websocket reported an error. In dev this is most often the proxy: the /v1 route needs `ws: true` or the upgrade is served as plain HTTP.",
        },
      }));
    };

    live.addEventListener("message", onMessage);
    live.addEventListener("close", onClose);
    live.addEventListener("error", onError);

    return () => {
      live.removeEventListener("message", onMessage);
      live.removeEventListener("close", onClose);
      live.removeEventListener("error", onError);
      // CLOSING is the teardown, and it must not then report itself as a failure — hence
      // the flag is set before `close()`. A tab navigating away would otherwise flash
      // "the connection closed without a reason".
      closedByServer.current = true;
      live.close();
    };
  }, [socket, attempt]);

  // A ticker, so "silent for N seconds" advances without a frame. Without it the liveness
  // verdict would only ever be recomputed when the server spoke — so a dead connection
  // would stay rendered as `listening` forever, which is the exact failure this hook
  // exists to prevent.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  const reconnect = useCallback(() => setAttempt((n) => n + 1), []);
  const verdict = useMemo(() => liveness(state, now), [state, now]);

  return { state, liveness: verdict, reconnect };
}
