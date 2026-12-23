"""Read-only snapshot review UI. Captures and check receipts remain the authority."""

from __future__ import annotations

import html
import json
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from catalyst_data_sdk.testing.snapshots.receipts import manifest_digest, receipts
from catalyst_data_sdk.testing.snapshots.store import SnapshotStore
from catalyst_data_sdk.testing.snapshots.viewer.pipeline import PIPELINE_STYLES
from catalyst_data_sdk.testing.snapshots.viewer.preview import (
    formatted_response,
    readable_response,
    response_format,
)
from catalyst_data_sdk.testing.snapshots.viewer.review import pretty_json

STYLES = (
    PIPELINE_STYLES
    + ".stats{display:flex;flex-wrap:wrap;gap:8px}.stats div{padding:8px 12px;background:#141b22;border:1px solid #323644;border-radius:4px}.stats dt{color:#aaa;font-size:11px}.stats dd{margin:4px 0 0;font-weight:600}summary{cursor:pointer;color:#73fbd5;padding:10px 0}details{border-bottom:1px solid #323644}"
    + ":root{color-scheme:dark;font:13px system-ui;background:#090a0f;color:#e4e4ed}*{box-sizing:border-box}body{margin:0;height:100dvh;display:flex;flex-direction:column;overflow:hidden}header{padding:10px 14px;border-bottom:1px solid #323644;display:flex;gap:24px}a{color:#73fbd5;text-decoration:none}a:hover{text-decoration:underline}a:focus-visible{outline:2px solid #73fbd5;outline-offset:2px}.layout{display:grid;grid-template-columns:310px minmax(0,1fr);min-height:0;flex:1}aside,main{overflow:auto;padding:12px}aside{border-right:1px solid #323644}.capture{display:block;padding:10px 8px;border-bottom:1px solid #323644}small{display:block;color:#aaa;overflow-wrap:anywhere;margin-top:4px}.selected,[aria-current=page]{background:#173332}main{padding:12px 20px}h1{font-size:22px;margin:0 0 8px}h2{font-size:16px;margin:20px 0 8px}h3{font-size:13px}p{line-height:1.5;max-width:90ch}nav{display:flex;flex-wrap:wrap;gap:4px;border-bottom:1px solid #323644}nav a{padding:9px 12px}.digest{font:12px monospace;overflow-wrap:anywhere;color:#aaa}.failed{color:#ff7d86}.good{color:#73fbd5}.warning{color:#f5c466}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:8px;border-bottom:1px solid #323644}th{background:#173332}pre{padding:12px;background:#11121b;white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.5 monospace}@media(max-width:700px){.layout{grid-template-columns:160px minmax(0,1fr)}main{padding:10px}}"
)


def render_browser(
    store: SnapshotStore,
    *,
    provider: str = "",
    generation: str = "",
    tab: str = "checks",
    response: int = 0,
    history: bool = False,
    preview: Callable[[bytes, dict[str, Any]], tuple[str, dict[str, str]]] = formatted_response,
) -> str:
    esc = html.escape

    def link(p: str, g: str, t: str = "checks", r: int = 0) -> str:
        return "?" + esc(
            urlencode(
                {
                    "provider": p,
                    "generation": g,
                    "tab": t,
                    "response": r,
                    "history": str(history).lower(),
                }
            )
        )

    navigation = []
    paths = sorted(store.root.glob("*/*/manifest.json"), reverse=True)
    latest: dict[str, str] = {}
    for path in paths:
        p, g = path.parent.parent.name, path.parent.name
        latest.setdefault(p, g)
        if not history and latest[p] != g and (p, g) != (provider, generation):
            continue
        navigation.append(
            f'<a class="capture {"selected" if (p, g) == (provider, generation) else ""}" href="{link(p, g)}"><strong>{esc("Prompt library" if p == "prompts.local" else p)}</strong><small>{"Latest" if latest[p] == g else "Earlier generation"} · {esc(g)}</small></a>'
        )
    body = "<h1>Snapshot tests</h1><p>Select a retained generation to inspect its test receipts and original data.</p>"
    if provider or generation:
        store._provider(provider)
        if not generation or any(
            c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in generation
        ):
            raise ValueError("Invalid generation")
        path = store.resolve_path(f"{provider}/{generation}/manifest.json")
        manifest, responses = store.read(path)
        checks = receipts(store, path)
        digest = manifest_digest(path)
        tabs = "".join(
            f'<a aria-current="{"page" if tab == t else "false"}" href="{link(provider, generation, t)}">{label}</a>'
            for t, label in [
                ("checks", "Test receipts"),
                ("manifest", "Manifest"),
                ("responses", "Response data"),
                ("transforms", "Transformations"),
            ]
        )
        body = f'<h1>{esc("Prompt library" if provider == "prompts.local" else provider)}</h1><p>{esc(generation)}</p><p><span class="good">Retained bytes verified</span> · {esc(manifest["capture_origin"])} · {esc(manifest["captured_at"])}</p><p class="digest">Manifest SHA-256 {digest}</p><nav>{tabs}</nav>'
        if tab == "checks":
            rows = "".join(
                f'<tr><td>{esc(c.check)}</td><td class="{"good" if c.status == "passed" else "failed" if c.status == "failed" else "warning"}">{c.status}</td><td>{c.passed}</td><td>{c.failed}</td><td>{c.skipped}</td><td>{c.warnings}</td></tr>'
                for c in checks
            )
            body += "<h2>Recorded test results</h2><p>Bound to this exact manifest digest. A new capture does not inherit these results.</p>"
            body += (
                (
                    "<table><thead><tr><th>Suite / check</th><th>Result</th><th>Passed</th><th>Failed</th><th>Skipped</th><th>Warnings</th></tr></thead><tbody>"
                    + rows
                    + "</tbody></table>"
                )
                if checks
                else '<p class="warning">Not checked — no test receipt recorded for this generation.</p>'
            )
            for check in checks:
                if check.check != "api_compatibility":
                    continue
                body += "<h2>Baseline comparison</h2>"
                body += (
                    "<p>"
                    + esc(
                        "Unreviewed candidate — no accepted baseline"
                        if check.status == "incomplete"
                        else check.status.title()
                    )
                    + "</p>"
                )
                body += (
                    "<dl>"
                    + "".join(
                        "<dt>"
                        + esc(key.replace("_", " ").title())
                        + "</dt><dd class='digest'>"
                        + esc(str(check.details.get(key, "Not selected")))
                        + "</dd>"
                        for key in (
                            "case_id",
                            "baseline_digest",
                            "candidate_digest",
                            "policy_version",
                        )
                    )
                    + "</dl>"
                )
                if check.differences:
                    body += (
                        "<table><thead><tr><th>Field / stage</th><th>Change</th><th>Compatible</th></tr></thead><tbody>"
                    )
                    body += "".join(
                        "<tr><td>"
                        + esc(str(item.get("path", "")))
                        + "</td><td>"
                        + esc(str(item.get("kind", "")))
                        + "</td><td>"
                        + ("Yes" if item.get("compatible") else "No")
                        + "</td></tr>"
                        for item in check.differences
                    )
                    body += (
                        "</tbody></table><p>" + str(check.difference_count) + " differences; bounded preview shown.</p>"
                    )
            body += "<p>Receipts currently retain suite totals; individual test names and failure traces were not recorded. Passing tests validate the provider contract, not the factual truth of source claims.</p>"
            body += (
                "<h2>Exact retained receipts</h2><pre>"
                + esc(json.dumps([c.model_dump(mode="json") for c in checks], indent=2))
                + "</pre>"
            )
        elif tab == "transforms":
            from catalyst_data_sdk.testing.snapshots.viewer.pipeline import render_pipeline_runs

            body += render_pipeline_runs(store, path, history=history)
        elif tab == "manifest":
            body += "<h2>Capture manifest</h2><pre>" + esc(pretty_json(path.read_text())) + "</pre>"
        elif tab == "responses":
            if not 0 <= response < len(responses):
                raise ValueError("Response unavailable")
            body += (
                "<nav>"
                + "".join(
                    f'<a href="{link(provider, generation, "responses", i)}">{esc(str(responses[i].metadata.get("prompt_id", "Prompt " + str(i + 1)))) if provider == "prompts.local" else "Response " + str(i + 1)}</a>'
                    for i in range(len(responses))
                )
                + "</nav>"
            )
            item = responses[response]
            text, stats = preview(item.content, item.metadata)
            try:
                text = pretty_json(text)
            except (ValueError, RecursionError):
                pass
            body += f'<h2>Response {response + 1}</h2><p>{len(item.content):,} original bytes</p><p class="digest">SHA-256 {esc(manifest["responses"][response]["sha256"])}</p>'
            body += (
                "<dl class=stats>"
                + "".join("<div><dt>" + esc(k) + "</dt><dd>" + esc(v) + "</dd></div>" for k, v in stats.items())
                + "</dl>"
            )
            if provider == "prompts.local":
                body += (
                    "<h2>"
                    + esc(str(item.metadata.get("prompt_id", "Prompt")))
                    + "</h2><p>Version "
                    + esc(str(item.metadata.get("version", "unknown")))
                    + " · Rendered with synthetic parameters. Contract checks do not evaluate model quality.</p>"
                )
            body += (
                '<p><a href="'
                + link(provider, generation, "transforms")
                + '">View retained transformation examples and test results</a></p>'
            )
            download_label = (
                "Open original PDF"
                if response_format(item.content, item.metadata) == "application/pdf"
                else "Download original bytes"
            )
            body += f'<p><a href="{link(provider, generation, "download", response)}" target="_blank" rel="noopener">{download_label}</a></p>'
            body += (
                "<details><summary>Response metadata · structured JSON</summary><pre>"
                + esc(json.dumps(item.metadata, indent=2))
                + "</pre></details><h3>Readable content</h3><pre>"
                + esc(text[:100000])
                + "</pre>"
            )
            original_text, binary = readable_response(item.content, item.metadata)
            if not binary and original_text != text:
                body += (
                    "<details><summary>View original source text</summary><pre>"
                    + esc(original_text[:100000])
                    + "</pre></details>"
                )
            if len(text) > 100000:
                body += '<p class="warning">Preview limited to 100,000 characters. Complete bytes remain in the retained capture.</p>'
        else:
            raise ValueError("Unknown view")
    history_link = "?" + esc(
        urlencode(
            {
                "provider": provider,
                "generation": generation,
                "tab": tab,
                "response": response,
                "history": str(not history).lower(),
            }
        )
    )
    navigation.insert(
        0,
        f'<p><a href="{history_link}">{"Show latest only" if history else "Show generation history"}</a></p>',
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Snapshot tests · Catalyst Data</title><style>
{STYLES}
</style></head><body><header><strong>Catalyst Data / Snapshot tests</strong><a href="/app/">Research desk</a></header><div class="layout"><aside aria-label="Snapshot generations">{"".join(navigation) or "<p>No retained captures.</p>"}</aside><main>{body}</main></div></body></html>"""
