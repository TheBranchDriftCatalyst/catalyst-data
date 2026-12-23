"""Compact pipeline inspection from verified test artifacts, never production execution."""

from __future__ import annotations

import html
import json
from pathlib import Path

from catalyst_data_sdk.testing.snapshots.receipts import receipts
from catalyst_data_sdk.testing.snapshots.store import SnapshotStore
from catalyst_data_sdk.testing.snapshots.transforms import read_transform
from catalyst_data_sdk.testing.snapshots.viewer.preview import formatted_response

esc = html.escape

PIPELINE_STYLES = """
.pipeline-run{margin:14px 0;border:1px solid #323644;border-radius:5px;padding:12px}
.pipeline-run h3{margin:0 0 6px}.pipeline-chain{display:flex;gap:6px;flex-wrap:wrap;margin:12px 0;list-style:none;padding:0}
.pipeline-chain a{display:block;padding:8px 12px;background:#173332;border:1px solid #427f75;border-radius:4px}
.pipeline-stage{border-top:1px solid #323644;padding:12px 0;scroll-margin-top:10px}
.pipeline-stage pre{max-height:360px;overflow:auto;margin:8px 0;white-space:pre-wrap}
.pipeline-stage .stage-heading{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.pipeline-stage .stage-heading h3{font-size:15px}.stage-heading span{color:#b4bbcb}
.pipeline-stage dl{display:grid;grid-template-columns:160px minmax(0,1fr);gap:6px;margin:8px 0}
.pipeline-stage dd{margin:0;overflow-wrap:anywhere}.pipeline-stage dt{color:#aeb6c8}
.pipeline-run summary:focus-visible{outline:2px solid #73fbd5}
"""


def stage_preview(content: bytes, metadata: dict) -> str:
    text, _ = formatted_response(content, metadata)
    try:
        value = json.loads(content)
    except (ValueError, UnicodeError):
        value = None
    if isinstance(value, dict) and "mask_sha256" in value:
        mask = value["mask"]
        warnings = value.get("warnings", [])
        fields = {
            "Policy": f"{mask['name']} · v{mask['version']}",
            "Content region": value["selected_region"],
            "Keep preference": " → ".join(mask["keep"]),
            "Exclude selectors": ", ".join(mask["exclude"]),
            "Removed nodes": ", ".join(f"{k}: {v}" for k, v in value["removed_nodes"].items() if v)
            or "None inside selected region",
            "Size": f"{value['input_bytes']:,} → {value['output_bytes']:,} bytes (serialized HTML)",
            "Readable characters": str(value["text_characters"]),
            "Extraction warnings": ", ".join(warnings) or "None",
        }
        return (
            "<dl>"
            + "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in fields.items())
            + "</dl><details><summary>Exact mask report</summary><pre>"
            + esc(text[:100000])
            + "</pre></details>"
        )
    if isinstance(value, dict) and isinstance(value.get("pages"), list):
        text = "\n\n".join(f"Page {p.get('number', '?')}\n{p.get('text', '')}" for p in value["pages"])
    return "<pre>" + esc(text[:100000]) + "</pre>"


def render_pipeline_runs(store: SnapshotStore, source: Path, *, history: bool) -> str:
    runs = sorted((source.parent / "transformations/pipeline").glob("*/manifest.json"), reverse=True)
    if not runs:
        return "<h2>Transformation chain</h2><p>No transformation snapshots retained. Run the provider suite with --refresh-transformation-snapshots.</p>"
    body = "<h2>Transformation chain</h2><p>Latest retained run per response. Select a stage to inspect its output; arrows name actual inputs, including branches. Original bytes remain unchanged.</p>"
    seen = set()
    for run in runs:
        transformed = read_transform(store, source, run.parent.name)
        assert transformed is not None
        manifest, stages = transformed
        response = manifest["request"]["source_response"]
        earlier = response in seen
        seen.add(response)
        if earlier and not history:
            continue
        checks = receipts(SnapshotStore(source.parent / "transformations", capture_origin="synthetic"), run)
        status = " · ".join(c.check + ": " + c.status for c in checks) or "Not checked — no test receipt"
        tone = (
            "failed"
            if any(c.status == "failed" for c in checks)
            else "good"
            if checks and all(c.status == "passed" for c in checks)
            else "warning"
        )
        prefix = "run-" + run.parent.name
        body += f'<section class="pipeline-run"><h3>Response {response + 1} · {"Earlier" if earlier else "Latest"} pipeline</h3><span class="{tone}">{esc(status)}</span><small>{esc(run.parent.name)} · {len(stages)} stages</small><ol class="pipeline-chain" aria-label="Transformation stages">'
        for i, stage in enumerate(stages):
            identity = str(stage.metadata["stage"])
            inputs = ", ".join(stage.metadata.get("input_ids", ["previous stage"]))
            body += f'<li><a href="#{prefix}-{i}">{i + 1}. {esc(identity.replace("-", " "))}<small>{esc(inputs)} → {esc(identity)}</small></a></li>'
        body += "</ol>"
        for i, stage in enumerate(stages):
            meta = stage.metadata
            coverage = str(meta.get("coverage", "unknown"))
            tone = "warning" if coverage in {"degraded", "unsupported", "needs_ocr", "unknown"} else "good"
            body += f'<section id="{prefix}-{i}" class="pipeline-stage"><div class="stage-heading"><h3>{i + 1}. {esc(str(meta["stage"]).replace("-", " ").capitalize())}</h3><span class="{tone}">{esc(coverage)}</span><span>{len(stage.content):,} bytes · {esc(str(meta.get("media_type", "unknown")))}</span></div>'
            body += stage_preview(stage.content, meta)
            details = {
                k: meta.get(k)
                for k in (
                    "stage_version",
                    "transform_version",
                    "input_ids",
                    "input_hashes",
                    "output_sha256",
                )
            }
            body += (
                "<details><summary>Version &amp; exact lineage</summary><pre>"
                + esc(json.dumps(details, indent=2))
                + "</pre></details></section>"
            )
        body += "</section>"
    return body
