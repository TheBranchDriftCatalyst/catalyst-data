/**
 * The module contract — ADR-0015 §5. TYPES ONLY, no runtime export.
 *
 * This directory is the single narrow exception to "a module may not import the shell". It
 * is importable by anyone, `import type` only, and `make check` asserts it contains no
 * runtime export — so `verbatimModuleSyntax` erases every such import and **no runtime edge
 * exists**. A shared `packages/web-contract` package was rejected: that is the shared leaf
 * package ADR-0013 §5 refuses, and the Makefile's `test ! -d packages/contracts` guard
 * exists to make the refusal mechanical.
 *
 * The shape is a FACTORY, not a component tree. A module exports
 * `(host: ModuleHost) => WebModule`, which is why a module never imports the shell:
 * everything it needs arrives as an argument. It is also why a module is unit-testable with
 * a fake host.
 */

import type { ComponentType } from "react";
import type { RouteObject } from "react-router";

/**
 * What the shell hands a module. Deliberately narrow — a module has nothing else to reach
 * for, which is how §10's security rule stays true rather than remembered.
 */
export interface ModuleHost {
  /**
   * The ONLY way a module talks to the spine. Auth header, base URL, timeout and size
   * limits are already applied.
   *
   * SPEC §15 permits a local admin token in UI memory and forbids embedding it in frontend
   * assets. This function CLOSES OVER that token, so a module never receives it, cannot log
   * it, and cannot persist it. There is deliberately no `token` field on this interface: a
   * module that cannot see the token cannot leak it.
   *
   * The signature is `(input: Request) => Promise<Response>` because that is exactly the
   * custom-fetch seam `openapi-fetch` accepts, so a module's generated client composes with
   * it without an adapter.
   */
  fetch: (input: Request) => Promise<Response>;

  /**
   * Open a SAME-ORIGIN websocket on a path the module names.
   *
   * A second seam rather than a stretch of the first, because `fetch` cannot carry a
   * socket: the browser's `WebSocket` constructor takes a URL and nothing else, and in
   * particular accepts no `Authorization` header. There is no way to compose it with
   * `ModuleHost.fetch`, so the host supplies the ORIGIN and the module supplies the PATH
   * — which keeps both of ADR-0015's directions intact. The shell still owns URL space
   * and never learns a `/v1/` path (`make check` greps for exactly that), and the module
   * still never hard-codes a host.
   *
   * NO TOKEN IS ATTACHED, AND THAT IS A DECISION RATHER THAN AN OVERSIGHT. SPEC §15
   * forbids embedding the admin token in frontend assets, and a query parameter is worse
   * than an asset: it lands in proxy logs and in `Referer`. The token exists to gate
   * MUTATIONS; the canonical reads this socket belongs to are ungated, exactly as their
   * HTTP counterparts are. A stream that needed authentication would need a different
   * mechanism — a short-lived ticket minted over `fetch` — and would be a different
   * change.
   *
   * The returned socket is the caller's to close. A module that opens one in an effect
   * must close it in the teardown, or a long-lived tab accumulates sockets the same way
   * `host.ts` describes a `setTimeout` pair accumulating timers.
   */
  socket: (path: string) => WebSocket;

  /**
   * SERVER-REPORTED, never build-time. Drives the permanent SYNTHETIC DEMO DATA banner
   * (SPEC §13.3). A build-time flag would let a production bundle claim it was demo data or
   * — far worse — let a demo deployment render as real.
   */
  datasetId: string;
  isDemoDataset: boolean;
}

/** One entry in the shell's navigation, owned by the module that contributes it. */
export interface NavEntry {
  /** Route-relative path. The shell prefixes it with the module's assigned `mountPath`. */
  to: string;
  label: string;
}

/** What a module gives the shell. */
export interface WebModule {
  id: string;
  title: string;
  /**
   * react-router route objects, RELATIVE to the mount path. A module never writes an
   * absolute path, because the shell owns URL space — which is what stops a second module
   * colliding with the first.
   */
  routes: RouteObject[];
  navigation: NavEntry[];
  /** Optional chrome contribution, rendered in the shell's status bar. */
  StatusBar?: ComponentType;
}

export type WebModuleFactory = (host: ModuleHost) => WebModule;
