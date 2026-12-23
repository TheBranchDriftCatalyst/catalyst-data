import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

/**
 * Node 26 defines its own `localStorage` accessor on globalThis that
 * yields `undefined` unless the process was started with
 * `--localstorage-file`, and it shadows the one jsdom installs. Give the
 * tests a real in-memory Storage so components that persist operator
 * preferences are exercised rather than silently skipped.
 */
if (typeof window !== "undefined" && !window.localStorage) {
  const store = new Map<string, string>();
  const shim: Storage = {
    get length() {
      return store.size;
    },
    clear: () => store.clear(),
    getItem: (k) => store.get(k) ?? null,
    key: (i) => [...store.keys()][i] ?? null,
    removeItem: (k) => void store.delete(k),
    setItem: (k, v) => void store.set(k, String(v)),
  };
  Object.defineProperty(window, "localStorage", { value: shim, configurable: true });
}

afterEach(() => {
  window.localStorage?.clear();
  cleanup();
});
