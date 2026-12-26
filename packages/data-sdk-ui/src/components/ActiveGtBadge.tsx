/**
 * Active ground-truth badge — the current GT set name + mention count.
 *
 * MOVED from `catalyst-data-ui/src/components/ActiveGtBadge.tsx`. Markup,
 * class names and `data-testid` are unchanged, so the existing e2e
 * selectors keep working. Three things changed, all of them the point of
 * this package:
 *
 *  1. `fetch("/viewer/api/bench/ground-truth")` -> `useGroundTruthList()`,
 *     which goes through the injected client. This file was one of the 13
 *     under `catalyst-data-ui/src` that bypassed the API client entirely.
 *  2. `useRunReport` now resolves through the injected client too.
 *  3. `useSearchParams` from react-router-dom -> an optional `runId` prop
 *     with a `window.location.search` fallback. The original already read
 *     `?gt=` straight off `window.location`, so this makes the two params
 *     consistent and drops react-router from the package's peer deps —
 *     a host with a different router can still pass `runId` down.
 *
 * One behaviour fix went in with the move: the original recomputed the
 * label from `report.ground_truth.reference_model` only, so picking a GT
 * from the dropdown wrote the URL + localStorage but did not re-render
 * the label until something else did. The selection is state here.
 */

import { useCallback, useState } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { ChevronDown } from "lucide-react";
import { useGroundTruthList, useRunReport } from "../hooks/useRunReport";

export interface ActiveGtBadgeProps {
  /**
   * Run whose report supplies the fallback GT name + mention count.
   * Omitted: read from the `?run=` query param, matching the original.
   */
  runId?: string | null;
  /** localStorage key for the operator's pinned GT. */
  storageKey?: string;
}

function readRunIdFromLocation(): string | null {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get("run");
}

/**
 * `window.localStorage` is not always there: Safari private mode throws
 * on access, SSR has no window, and Node 26 defines a global
 * `localStorage` accessor that returns `undefined` unless the process was
 * started with `--localstorage-file` (which is what jsdom sees under
 * test). The original crashed in all three. A pinned GT is a nicety, so
 * losing it is not worth taking the badge down with it.
 */
function safeStorage(): Storage | null {
  try {
    return typeof window !== "undefined" && window.localStorage ? window.localStorage : null;
  } catch {
    return null;
  }
}

function readPinnedGt(storageKey: string): string | undefined {
  if (typeof window === "undefined") return undefined;
  const urlGt = new URLSearchParams(window.location.search).get("gt");
  if (urlGt) return urlGt;
  return safeStorage()?.getItem(storageKey) ?? undefined;
}

function writePinnedGt(storageKey: string, name: string): void {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams(window.location.search);
  params.set("gt", name);
  window.history.replaceState(null, "", `${window.location.pathname}?${params.toString()}`);
  safeStorage()?.setItem(storageKey, name);
}

export function ActiveGtBadge({ runId, storageKey = "viewer:activeGt" }: ActiveGtBadgeProps = {}) {
  const resolvedRunId = runId === undefined ? readRunIdFromLocation() : runId;
  const { data: report } = useRunReport(resolvedRunId);
  const { data: gtList } = useGroundTruthList();

  const [pinnedGt, setPinnedGt] = useState<string | undefined>(() => readPinnedGt(storageKey));
  const selectGt = useCallback(
    (name: string) => {
      writePinnedGt(storageKey, name);
      setPinnedGt(name);
    },
    [storageKey],
  );

  const hasGtList = !!gtList?.names?.length;
  const activeGtName = pinnedGt ?? report?.ground_truth?.reference_model;
  // Inherited quirk, preserved: the count always comes from the run
  // report, which describes the GT *that run scored against*. Pin a
  // different GT and the name changes but the count does not, because the
  // API has no per-GT count endpoint to ask. Worth revisiting when the
  // bench API grows one; changing it here would be a guess.
  const mentionCount = report?.ground_truth?.mention_count;

  const label = activeGtName ? `GT: ${activeGtName} · ${mentionCount ?? "?"} mentions` : "No GT";
  const isBadgeDisabled = !activeGtName;

  // No GT list available, or nothing active — render the read-only badge.
  if (!hasGtList || isBadgeDisabled) {
    return (
      <div
        className={`flex items-center gap-1.5 px-3 h-8 rounded text-xs font-mono ${
          isBadgeDisabled
            ? "text-zinc-500"
            : "text-cyan-300 bg-cyan-950/30 border border-cyan-900/50"
        }`}
        data-testid="active-gt-badge"
      >
        {label}
      </div>
    );
  }

  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          className="flex items-center gap-1.5 px-3 h-8 rounded text-xs font-mono text-cyan-300 bg-cyan-950/30 border border-cyan-900/50 hover:bg-cyan-950/50 hover:border-cyan-800/70 data-[state=open]:bg-cyan-950/60 data-[state=open]:border-cyan-700 transition-colors"
          data-testid="active-gt-badge"
        >
          {label}
          <ChevronDown className="h-3 w-3 opacity-60" />
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          sideOffset={6}
          className="z-50 min-w-[200px] rounded-md border border-white/10 bg-surface-1 shadow-xl py-1 outline-none"
        >
          <div className="px-3 py-1.5 text-[10px] uppercase tracking-wider text-zinc-500 font-mono">
            Ground truth sets
          </div>
          {gtList?.names?.map((name: string) => (
            <DropdownMenu.Item
              key={name}
              onSelect={() => selectGt(name)}
              className="px-3 py-2 text-xs font-mono text-zinc-300 hover:bg-white/[0.04] hover:text-cyan-300 cursor-pointer outline-none data-[highlighted]:bg-white/[0.04] data-[highlighted]:text-cyan-300"
            >
              <div className="flex items-center justify-between gap-3">
                <span>{name}</span>
                {activeGtName === name && <span className="text-cyan-300">✓</span>}
              </div>
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
