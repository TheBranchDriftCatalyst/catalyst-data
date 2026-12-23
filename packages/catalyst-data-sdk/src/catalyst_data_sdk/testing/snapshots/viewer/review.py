"""Build a private, offline review index without changing captured response bytes."""

from __future__ import annotations

import html
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from catalyst_data_sdk.formatting.json import pretty_json as pretty_json
from catalyst_data_sdk.testing.snapshots.store import SnapshotStore
from catalyst_data_sdk.testing.snapshots.viewer.preview import readable_response


@dataclass(frozen=True)
class SnapshotReview:
    path: Path
    manifests: tuple[Path, ...]


def write_private(path: Path, content: str) -> None:
    # Atomic derived files: readers never see half-written HTML or previews.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        staged = Path(handle.name)
        try:
            os.chmod(staged, 0o600)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def build_snapshot_review(store: SnapshotStore, *, providers: tuple[str, ...] = ()) -> SnapshotReview:
    """Verify retained captures and generate a private offline explorer, without fetching."""
    output = store.resolve_path("review")
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(output, 0o700)
    escape = html.escape
    sections = []
    manifests = []
    discovered = {path.parent.parent.name for path in store.root.glob("*/*/manifest.json")}
    provider_ids = sorted(set(providers) | discovered)
    for provider in provider_ids:
        store._provider(provider)  # Validate discovered names before rendering links.
        captures = sorted((store.root / provider).glob("*/manifest.json"), reverse=True)
        rows = []
        for path in captures:
            manifest, responses = store.read(path)
            manifests.append(path)
            generation = path.parent.name
            manifest_link = quote("../" + path.relative_to(store.root).as_posix(), safe="/")
            items = []
            for index, response in enumerate(responses):
                content, binary = readable_response(response.content, response.metadata)
                try:
                    display = pretty_json(content)
                except (ValueError, RecursionError):
                    display = content
                filename = f"{provider}-{generation}-{index:03d}.txt"
                write_private(output / filename, display)
                raw = quote(
                    "../" + (path.parent / f"{index:03d}.bin").relative_to(store.root).as_posix(),
                    safe="/",
                )
                entry = manifest["responses"][index]
                metadata = json.dumps(response.metadata, indent=2, ensure_ascii=False)
                items.append(f'''<article><h3>Response {index + 1} · {len(response.content):,} bytes</h3>
<p><a href="{raw}">Exact original bytes</a> · <a href="{quote(filename)}">{"Format information" if binary else "Full readable text"}</a></p>
<p class="hash">SHA-256 {escape(entry["sha256"])}</p>
<details><summary>Response metadata</summary><pre>{escape(metadata)}</pre></details>
<pre>{escape(display[:12000])}</pre>{"<p>Preview limited to 12,000 characters; full text is linked above.</p>" if len(display) > 12000 else ""}</article>''')
            request = json.dumps(manifest["request"], indent=2, ensure_ascii=False)
            verification = json.dumps(manifest["verification"], indent=2, ensure_ascii=False)
            rows.append(f'''<section class="generation"><h2>{escape(manifest["captured_at"])}</h2>
<p>{escape(manifest["capture_origin"])} capture · {len(responses)} response(s) · hashes verified</p>
<p><a href="{manifest_link}">Capture manifest</a></p>
<div class="columns"><div><h3>Request settings</h3><pre>{escape(request)}</pre></div>
<div><h3>Recorded verification</h3><pre>{escape(verification)}</pre></div></div>
{"".join(items)}</section>''')
        sections.append(
            f'<section id="{provider}"><h1>{provider}</h1>{"".join(rows) if rows else "<p>No capture recorded.</p>"}</section>'
        )
    navigation = " · ".join(f'<a href="#{name}">{name}</a>' for name in provider_ids)
    document = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Catalyst Data · Snapshot explorer</title><style>
:root{{color-scheme:dark}}body{{margin:0;background:#090a0f;color:#e4e4ed;font:14px system-ui}}
header{{position:sticky;top:0;background:#11121b;padding:12px 20px;border-bottom:1px solid #323644}}
main{{max-width:1300px;margin:auto;padding:16px}}a{{color:#73fbd5}}h1{{color:#73fbd5;font-size:22px}}
h2{{font-size:18px}}h3{{font-size:14px}}section,article{{margin-bottom:20px}}.generation{{border:1px solid #323644;padding:14px}}
article{{border-top:1px solid #323644;padding-top:8px}}pre{{background:#14151f;padding:10px;overflow:auto;max-height:450px;white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}}
.columns{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}.hash{{font:11px monospace;overflow-wrap:anywhere;color:#a8acbe}}
@media(max-width:700px){{.columns{{grid-template-columns:1fr}}main{{padding:8px}}}}
</style><header><strong>Catalyst Data / Snapshot explorer</strong><p>{navigation}</p></header>
<main><p>Private local review. Captures remain immutable; this view verifies hashes and escapes all source content. Provider responses may contain private data. No external scripts, fonts or requests are loaded.</p>
<p>Captured content records an observation, not verification of its claims. Coverage and usage limitations remain in each manifest. Readable JSON previews alter whitespace only and preserve exact numeric tokens.</p>
{"".join(sections)}</main></html>"""
    path = output / "index.html"
    write_private(path, document)
    return SnapshotReview(path=path, manifests=tuple(manifests))
