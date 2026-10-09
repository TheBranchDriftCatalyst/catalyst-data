/**
 * The platform layer: the admin token, and the one fetch every module is given.
 *
 * ADR-0015 §10 and SPEC §15. The token is React state in this layer and **nowhere else**:
 *
 *   - no `localStorage`
 *   - no `sessionStorage`
 *   - no cookie
 *   - no `VITE_`-prefixed environment variable
 *
 * The last one is the subtle one and it is the reason the rule is written as a prohibition
 * rather than a preference: **Vite inlines `VITE_*` into built assets**, so putting the token
 * there is literally SPEC §15's prohibited case — "never embedded in frontend assets". A
 * `make check` grep guard fails on any of the four appearing under `packages/web/` or
 * `packages/<pkg>/web/` — spelled with a placeholder rather than a glob on purpose: a
 * star followed by a slash ENDS a block comment, so the glob form silently truncated
 * this docstring and the file stopped parsing.
 *
 * A module receives `ModuleHost.fetch`, which CLOSES OVER the token. There is no `token`
 * field on `ModuleHost`, so a module cannot read it, log it, or persist it. That is the
 * difference between a rule and a structure.
 *
 * No API base URL is baked in either: the Vite dev proxy forwards `/v1` and `/health` to the
 * spine, so requests are same-origin and there is no CORS configuration to get wrong.
 */

import type { ModuleHost } from "@gov-os/web-contract";

/** Requests are abandoned rather than hanging forever. A hung probe reads as "down". */
const REQUEST_TIMEOUT_MS = 10_000;

/**
 * Build the fetch a module is given.
 *
 * `getToken` is a callback rather than a value so the host does not capture a stale token
 * when the operator enters or clears it — the module holds one `ModuleHost` for its lifetime,
 * and a captured string would freeze the first value forever.
 */
export function createModuleFetch(getToken: () => string): ModuleHost["fetch"] {
  return async (input: Request): Promise<Response> => {
    const token = getToken();
    const headers = new Headers(input.headers);
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }

    // AbortSignal.timeout rather than a manual setTimeout/clearTimeout pair: the latter leaks
    // a timer on every request that settles early, which over a 5s polling loop is thousands
    // of live timers in a long-lived tab.
    const signal = AbortSignal.timeout(REQUEST_TIMEOUT_MS);
    return fetch(new Request(input, { headers, signal }));
  };
}

/**
 * Open a same-origin websocket on a module-supplied path.
 *
 * `window.location` rather than a configured base URL, for the same reason `fetch` has
 * no base URL: the Vite dev proxy forwards `/v1` to the spine, so the socket is
 * same-origin and there is no host to get wrong or to bake into an asset. The scheme is
 * derived from the page's — `wss:` under HTTPS — because a `ws:` socket from an HTTPS
 * page is blocked as mixed content with an error that reads like a server fault.
 *
 * THE DEV PROXY NEEDS `ws: true` ON THE `/v1` ROUTE. Without it Vite answers the upgrade
 * request over plain HTTP, the handshake fails, and the failure surfaces in the module as
 * a socket that closes immediately — which is indistinguishable from a backend that
 * refused it. See the comment on `server.proxy` in `vite.config.ts`.
 *
 * No token: see `ModuleHost.socket` in the contract for why, and why it is a decision
 * rather than an omission.
 */
export function createModuleSocket(): ModuleHost["socket"] {
  return (path: string): WebSocket => {
    const url = new URL(path, window.location.href);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    return new WebSocket(url);
  };
}

/**
 * Assemble the host handed to every module.
 *
 * `datasetId` and `isDemoDataset` are SERVER-REPORTED, threaded in from
 * `/v1/projection-status`. Never a build-time constant: a build-time flag would let a
 * production bundle claim it was demo data or — far worse — let a demo deployment render as
 * real, and SPEC §13.3 requires a permanent SYNTHETIC DEMO DATA banner in demo mode.
 */
export function createHost(options: {
  getToken: () => string;
  datasetId: string;
  isDemoDataset: boolean;
}): ModuleHost {
  return {
    fetch: createModuleFetch(options.getToken),
    socket: createModuleSocket(),
    datasetId: options.datasetId,
    isDemoDataset: options.isDemoDataset,
  };
}
