/**
 * THE MODULE REGISTRY — ADR-0015 §5. The only file in the repository that imports a module.
 *
 * Static and typed, with `React.lazy` at the call site. Deliberately not two alternatives
 * that were considered and rejected:
 *
 *   - **`import.meta.glob` discovery.** Convention over configuration, and a module's absence
 *     becomes a non-event. Rejected on a concrete ground: glob imports are a Vite transform,
 *     so neither `tsc` nor `dependency-cruiser` can see the resulting edges — the mechanism
 *     would make the §8 boundary unenforceable at exactly the point it matters. An explicit
 *     registry is greppable, type-checked, and visible to the graph tools.
 *   - **Module Federation.** It solves independent deployment by independent teams across
 *     independent build pipelines. Here there is one repository, one image, one release
 *     cadence and one author, so it would buy nothing and cost a runtime failure mode — a
 *     remote that fails to load — in a product whose central honesty rule is that the UI must
 *     not imply knowledge it does not have.
 *
 * THE SHELL ASSIGNS `mountPath`, so the shell owns URL space and a second module cannot
 * collide with the first. A module never writes an absolute route.
 */

import type { WebModuleFactory } from "../contract";

export interface ModuleEntry {
  /** URL prefix the shell assigns. Owned here, never by the module. */
  mountPath: string;
  /** Dynamic import so a module is code-split out of the shell's initial bundle. */
  load: () => Promise<{ default: WebModuleFactory }>;
}

/**
 * ONE ENTRY, HONESTLY. ADR-0015 §3 declines to create `packages/congress-wtf/web`: ADR-0013
 * scopes congress-wtf v0 to stone capture, which has no screen — its triggers, runs and asset
 * lineage are served by Dagster's own UI — and an unimplemented integration must read as *not
 * connected* rather than acquire a placeholder surface. "An empty module directory would be a
 * module with nothing in it."
 *
 * The boundary rules in ADR-0015 §8 are nonetheless written package-generically from the
 * start, so the second module needs no retrofit. R2 — no module may import another module —
 * is currently a rule with nothing to catch, and is written now precisely because "anything
 * may import anything" is what a rule degrades into when it is added after the second module
 * exists.
 */
export const modules: ModuleEntry[] = [
  { mountPath: "/", load: () => import("@gov-os/spine-web") },
];
