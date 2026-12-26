"""Public docs omit runtime/private evidence while retaining exact contracts."""

from catalyst_data_sdk.catalog.tool_documentation import (
    SnapshotExample,
    ToolCatalog,
    ToolDocumentation,
    render_tool_markdown,
)


def test_deterministic_contract_docs_never_publish_local_capture_metadata():
    example = SnapshotExample(
        provider_id="synthetic",
        generation="private-generation",
        origin="synthetic",
        captured_at="2026-01-01T00:00:00Z",
        tested_at=None,
        manifest_sha256="a" * 64,
        explorer_path="/catalog/snapshots?provider=synthetic&generation=private-generation",
    )
    tool = ToolDocumentation(
        tool_id="example",
        provider_id="synthetic",
        kind="provider",
        description="Example",
        input_schema={"type": "object", "description": "```untrusted"},
        output_schema={"type": "string"},
        availability="available",
        snapshot_examples=(example,),
    )
    catalog = ToolCatalog(tools=(tool,))
    text = render_tool_markdown(catalog)
    assert text == render_tool_markdown(catalog)
    assert "private-generation" not in text
    assert "2026-01-01" not in text
    assert "available" not in text
    assert "\\u0060" in text
    assert text.count("```") == 4
