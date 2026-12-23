/**
 * THE test. This package exists because `catalyst-data-ui`'s client
 * hardcodes `/viewer/api`, so the property asserted first is that the
 * configured origin — and only the configured origin — is what gets
 * requested.
 *
 * If any of these start failing after a path is added, the path was
 * written as a literal instead of going through the transport.
 */

import { describe, expect, it } from "vitest";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { createDataSdkClient } from "./createClient";
import { DataSdkHtmlResponseError, DataSdkHttpError, joinUrl } from "./http";
import { recordingFetch } from "./__fixtures__/recordingFetch";

describe("origin injection", () => {
  it("resolves the same call against whichever origin the host configured", async () => {
    const asDataSdk = recordingFetch(() => ({ body: '{"runs":[]}' }));
    const asViewerApi = recordingFetch(() => ({ body: '{"runs":[]}' }));

    await createDataSdkClient({ baseUrl: "/data-sdk", fetch: asDataSdk }).bench.runs();
    await createDataSdkClient({ baseUrl: "/viewer/api", fetch: asViewerApi }).bench.runs();

    expect(asDataSdk.onlyUrl).toBe("/data-sdk/bench/runs");
    expect(asViewerApi.onlyUrl).toBe("/viewer/api/bench/runs");
  });

  it("carries an absolute origin through, so a host can mount cross-origin", async () => {
    const fetchImpl = recordingFetch(() => ({ body: '{"runs":[]}' }));
    const client = createDataSdkClient({
      baseUrl: "https://portfoliarr.talos00/data-sdk",
      fetch: fetchImpl,
    });

    await client.bench.runs();

    expect(fetchImpl.onlyUrl).toBe("https://portfoliarr.talos00/data-sdk/bench/runs");
  });

  it("normalises a trailing slash instead of emitting a double slash", async () => {
    const fetchImpl = recordingFetch(() => ({ body: '{"runs":[]}' }));
    const client = createDataSdkClient({ baseUrl: "/data-sdk///", fetch: fetchImpl });

    expect(client.baseUrl).toBe("/data-sdk");
    await client.bench.runs();
    expect(fetchImpl.onlyUrl).toBe("/data-sdk/bench/runs");
  });

  it("refuses to be constructed without an origin — no silent default", () => {
    // @ts-expect-error -- exercising the runtime guard hosts will hit
    expect(() => createDataSdkClient({})).toThrow(/requires a non-empty baseUrl/);
    expect(() => createDataSdkClient({ baseUrl: "  " })).toThrow(/requires a non-empty baseUrl/);
  });

  it("prefixes every endpoint on the surface, not just the ones with tests", async () => {
    // Each row: what the caller does, and the path it must land on
    // *relative to the injected base*. Adding an endpoint without adding
    // a row here leaves it unproven; adding one that hardcodes a prefix
    // makes its row fail.
    const cases: Array<[string, (c: ReturnType<typeof createDataSdkClient>) => unknown, string]> = [
      ["bench.runs", (c) => c.bench.runs(), "/bench/runs"],
      ["bench.report", (c) => c.bench.report("r1"), "/bench/runs/r1/report.json"],
      ["bench.fullReport", (c) => c.bench.fullReport("r1"), "/bench/runs/r1/report.json"],
      ["bench.events", (c) => c.bench.events("r1", 10), "/bench/runs/r1/events?limit=10"],
      ["bench.groundTruthList", (c) => c.bench.groundTruthList(), "/bench/ground-truth"],
      [
        "bench.groundTruth",
        (c) => c.bench.groundTruth("active"),
        "/bench/ground-truth/active.json",
      ],
      ["bench.prompt", (c) => c.bench.prompt("abc123"), "/bench/prompts/abc123"],
      ["bench.runnerConfigs", (c) => c.bench.runnerConfigs(), "/bench/runner/configs"],
      ["s3.list", (c) => c.s3.list("a/"), "/s3/list?prefix=a%2F&delimiter=%2F"],
      ["s3.folderStats", (c) => c.s3.folderStats("a/"), "/s3/folder_stats?prefix=a%2F"],
      ["s3.read", (c) => c.s3.read("a/b.json", 10), "/s3/read?key=a%2Fb.json&max_lines=10"],
      ["s3.search", (c) => c.s3.search("q", "", 5), "/s3/search?q=q&prefix=&limit=5"],
      ["s3.deleteObject", (c) => c.s3.deleteObject("a/b"), "/s3/object?key=a%2Fb"],
      ["s3.deletePrefix", (c) => c.s3.deletePrefix("a/"), "/s3/prefix?prefix=a%2F&confirm=false"],
      ["host.domains", (c) => c.host.domains(), "/domains"],
      ["host.domainDocuments", (c) => c.host.domainDocuments("congress"), "/congress/documents"],
      ["host.bills", (c) => c.host.bills("congress"), "/congress/bills"],
      ["host.mediaDocuments", (c) => c.host.mediaDocuments(), "/media/documents"],
      ["host.documentText", (c) => c.host.documentText("d1"), "/docs/d1/text"],
    ];

    for (const base of ["/data-sdk", "/viewer/api", "https://research-desk.talos00/api/data"]) {
      for (const [name, invoke, expectedPath] of cases) {
        const fetchImpl = recordingFetch(() => ({ body: '{"runs":[]}' }));
        await invoke(createDataSdkClient({ baseUrl: base, fetch: fetchImpl }));
        expect(fetchImpl.onlyUrl, `${name} @ ${base}`).toBe(`${base}${expectedPath}`);
      }
    }
  });

  it("builds raw-bytes URLs on the injected origin too (no fetch involved)", () => {
    const client = createDataSdkClient({ baseUrl: "/data-sdk", fetch: recordingFetch() });
    expect(client.s3.rawUrl("a/b.png")).toBe("/data-sdk/s3/raw?key=a%2Fb.png");
    expect(client.s3.rawUrl("a/b.png", true)).toBe("/data-sdk/s3/raw?key=a%2Fb.png&download=true");
  });
});

describe("no hardcoded origins anywhere in src/", () => {
  // The original failure mode was not the client — it was the 13 other
  // files that wrote fetch("/viewer/api/...") themselves. A unit test
  // per endpoint cannot catch a file that never goes near the client, so
  // this one reads the source.
  const srcRoot = join(import.meta.dirname, "..");

  function walk(dir: string): string[] {
    return readdirSync(dir).flatMap((entry) => {
      const full = join(dir, entry);
      if (statSync(full).isDirectory()) return walk(full);
      return /\.tsx?$/.test(entry) ? [full] : [];
    });
  }

  const sources = walk(srcRoot).filter((f) => !f.endsWith(".test.ts") && !f.endsWith(".test.tsx"));

  it("finds source files to check", () => {
    expect(sources.length).toBeGreaterThan(8);
  });

  it.each(sources.map((f) => [f.slice(srcRoot.length + 1), f]))(
    "%s has no root-relative fetch and no API-prefix literal",
    (_label, file) => {
      const body = readFileSync(file, "utf8");
      // Strip block + line comments: the doc comments in this package
      // legitimately quote the old hardcoded paths when explaining them.
      const code = body.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
      expect(code, "bare fetch() on a root-relative path").not.toMatch(/\bfetch\s*\(\s*[`"']\//);
      expect(code, "hardcoded API prefix literal").not.toMatch(
        /[`"'](\/viewer\/api|\/data-sdk|\/viewer\/media)\b/,
      );
      expect(code, "import.meta.env read at module scope").not.toMatch(/import\.meta\.env/);
    },
  );
});

describe("transport behaviour", () => {
  it("joins bases and paths without doubling or dropping slashes", () => {
    expect(joinUrl("/viewer/api", "bench/runs")).toBe("/viewer/api/bench/runs");
    expect(joinUrl("/viewer/api/", "/bench/runs")).toBe("/viewer/api/bench/runs");
    expect(joinUrl("https://h/x/", "/y")).toBe("https://h/x/y");
    expect(joinUrl("/base", "")).toBe("/base");
  });

  it("reports the configured URL in the error, so a 404 names the real origin", async () => {
    const fetchImpl = recordingFetch(() => ({ status: 500, body: "boom" }));
    const client = createDataSdkClient({ baseUrl: "/data-sdk", fetch: fetchImpl });
    await expect(client.bench.runs()).rejects.toThrow(DataSdkHttpError);
    await expect(client.bench.runs()).rejects.toThrow("/data-sdk/bench/runs");
  });

  it("tolerates 404 where the API means 'not yet', rather than throwing", async () => {
    const fetchImpl = recordingFetch(() => ({ status: 404, body: "" }));
    const client = createDataSdkClient({ baseUrl: "/data-sdk", fetch: fetchImpl });
    await expect(client.bench.report("in-flight")).resolves.toBeNull();
  });

  it("fails loudly when the prefix falls through to the SPA shell", async () => {
    const fetchImpl = recordingFetch(() => ({ body: "<!doctype html><html><body>app" }));
    const client = createDataSdkClient({ baseUrl: "/wrong-prefix", fetch: fetchImpl });
    await expect(client.bench.runs()).rejects.toThrow(DataSdkHtmlResponseError);
  });
});
