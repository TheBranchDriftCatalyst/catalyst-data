"""Synthetic render captures for prompt contract tests."""

from pathlib import Path

from catalyst_data_sdk.prompts import PromptProvider


def snapshot_prompts(provider: PromptProvider, root: Path) -> Path:
    """Retain local template/render examples with explicitly synthetic test parameters."""
    from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse, SnapshotStore

    responses = []
    for prompt in provider.catalog():
        parameters = {name: f"SYNTHETIC_{name}" for name in prompt.parameters}
        responses.append(
            SnapshotResponse(
                content=prompt.render(**parameters).encode(),
                metadata={
                    "prompt_id": prompt.prompt_id,
                    "version": prompt.version,
                    "template_sha256": prompt.sha256,
                    "parameters": parameters,
                },
            )
        )
    return SnapshotStore(
        root, capture_origin="synthetic", authority="local_prompt_contract_not_model_evaluation"
    ).record(
        "prompts.local",
        {"operation": "render_registered_templates"},
        responses,
        {
            "status": "passed",
            "checks": ["template_integrity", "parameter_contract"],
            "model_quality_evaluated": False,
        },
    )
