"""Portable tool documentation; hosts supply registration and availability facts.

No acquisition, persistence, web framework, or credential discovery belongs here.
"""

from __future__ import annotations

import hashlib
import html
import json
from typing import Literal

from pydantic import Field, JsonValue

from catalyst_data_sdk import AssetModel, Identifier


class SnapshotExample(AssetModel):
    provider_id: Identifier
    generation: Identifier
    origin: Literal["live_provider", "synthetic"]
    captured_at: str
    tested_at: str | None = None
    test_status: Literal["passed", "warning", "failed", "incomplete", "not_checked"] = "not_checked"
    manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    # Host-local route. No raw requests, responses, profile identities or paths.
    explorer_path: str = Field(pattern=r"^/catalog/snapshots\?")


class ToolDocumentation(AssetModel):
    tool_id: Identifier
    provider_id: Identifier
    kind: Literal["provider", "agent_tool", "workspace_command"]
    description: str
    input_schema: dict[str, JsonValue]
    output_schema: dict[str, JsonValue]
    asset_types: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    availability: Literal["available", "disabled", "unconfigured", "not_evaluated"] = "not_evaluated"
    synthetic: bool = False
    sources: tuple[dict[str, JsonValue], ...] = ()
    profile_count: int = Field(default=0, ge=0)
    enabled_profile_count: int = Field(default=0, ge=0)
    snapshot_examples: tuple[SnapshotExample, ...] = ()
    snapshot_limitations: tuple[str, ...] = ()


class ToolCatalog(AssetModel):
    schema_version: Literal["1"] = "1"
    tools: tuple[ToolDocumentation, ...]


def render_tool_markdown(catalog: ToolCatalog) -> str:
    """Deterministic public contract docs. Runtime and capture facts stay local.

    Omitting runtime examples deliberately prevents committing local capture
    identities, configuration, private paths or source observations to docs.
    """
    lines = [
        "# Research tools",
        "",
        "Generated from registered provider capabilities and callable tool schemas.",
        "Runtime availability and exact local snapshot examples are shown in the Research tools page. "
        "A historical passing snapshot does not establish present availability or verify investment claims.",
        "",
        "Capture time and test time are distinct. Older receipts without a test timestamp remain explicitly undated.",
        "",
    ]
    schemas: dict[str, str] = {}
    for item in sorted(catalog.tools, key=lambda entry: entry.tool_id):
        lines += [
            f"## {html.escape(item.tool_id)}",
            "",
            html.escape(item.description),
            "",
            f"Provider: `{item.provider_id}` · Kind: `{item.kind}`",
            "",
            "Asset types: " + (", ".join(f"`{value}`" for value in item.asset_types) or "No asset type registered."),
            "",
        ]
        lines += [
            "Limitations:",
            "",
            *["- " + html.escape(value).replace("\n", " ") for value in item.limitations],
            "",
        ]
        for name, schema in [("Inputs", item.input_schema), ("Outputs", item.output_schema)]:
            encoded = json.dumps(schema, sort_keys=True, indent=2, ensure_ascii=True).replace("`", "\\u0060")
            identity = "schema-" + hashlib.sha256(encoded.encode()).hexdigest()[:12]
            schemas[identity] = encoded
            lines += [f"{name}: [{identity}](#{identity})", ""]
    lines += [
        "## Shared contract schemas",
        "",
        "Identical contracts are emitted once; links above identify the exact input and output schemas.",
        "",
    ]
    for identity, encoded in schemas.items():
        lines += [f"### {identity}", "", "```json", encoded, "```", ""]
    return "\n".join(lines)
