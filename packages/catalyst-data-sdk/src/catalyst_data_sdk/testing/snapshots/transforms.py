"""Immutable transformation runs beneath an exact source capture generation."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from catalyst_data_sdk.pipelines.transformations import StageResult
from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse, SnapshotStore


def record_transform(
    store: SnapshotStore,
    source: Path,
    response: int,
    stages: list[SnapshotResponse],
    *,
    transform: str,
    version: str,
) -> Path:
    manifest, originals = store.read(source)
    if not 0 <= response < len(originals) or not stages:
        raise ValueError("Invalid transformation input")
    linked = _link_stages(originals[response].content, stages, transform, version)
    derived = SnapshotStore(
        source.parent / "transformations",
        capture_origin=manifest["capture_origin"],
        authority="derived_extraction_not_verified_fact",
    )
    return derived.record(
        "pipeline",
        {
            "source_provider_id": manifest["provider_id"],
            "source_manifest_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "source_response": response,
            "source_sha256": hashlib.sha256(originals[response].content).hexdigest(),
        },
        linked,
        {"status": "not_checked", "requires_independent_validation": True},
    )


def read_transform(store: SnapshotStore, source: Path, generation: str = ""):
    store.read(source)
    derived = SnapshotStore(source.parent / "transformations", capture_origin="synthetic")
    path = derived.resolve_path(f"pipeline/{generation}/manifest.json") if generation else derived.latest("pipeline")
    if path is None:
        return None
    manifest, stages = derived.read(path)
    if manifest["request"]["source_manifest_sha256"] != hashlib.sha256(source.read_bytes()).hexdigest():
        raise ValueError("Transformation source mismatch")
    _, originals = store.read(source)
    index = manifest["request"]["source_response"]
    if type(index) is not int or not 0 <= index < len(originals):
        raise ValueError("Invalid transformation source response")
    _validate_stages(originals[index].content, stages)
    return manifest, stages


def stage_snapshot(result: StageResult) -> SnapshotResponse:
    """Test adapter for a production stage result; the stage knows no storage paths."""
    return SnapshotResponse(
        result.output.content,
        {
            "stage": result.stage_id,
            "stage_version": result.version,
            "media_type": result.output.media_type,
            "coverage": result.output.coverage,
            "input_ids": list(result.input_ids),
            "input_hashes": list(result.input_sha256),
            "output_hash": result.output.sha256,
        },
    )


def _link_stages(raw: bytes, stages: list[SnapshotResponse], transform: str, version: str) -> list[SnapshotResponse]:
    known = {"capture": hashlib.sha256(raw).hexdigest()}
    previous = "capture"
    linked = []
    for stage in stages:
        identity = stage.metadata.get("stage")
        if not isinstance(identity, str) or not identity or identity in known:
            raise ValueError("Invalid or duplicate transformation stage")
        inputs = stage.metadata.get("input_ids", [previous])
        if (
            not isinstance(inputs, list)
            or not inputs
            or any(not isinstance(key, str) or key not in known for key in inputs)
        ):
            raise ValueError("Invalid transformation input references")
        hashes = [known[key] for key in inputs]
        if "input_hashes" in stage.metadata and stage.metadata["input_hashes"] != hashes:
            raise ValueError("Transformation input hash mismatch")
        digest = hashlib.sha256(stage.content).hexdigest()
        if stage.metadata.get("output_hash", digest) != digest:
            raise ValueError("Transformation output hash mismatch")
        linked.append(
            SnapshotResponse(
                stage.content,
                stage.metadata
                | {
                    "input_ids": inputs,
                    "input_hashes": hashes,
                    "input_sha256": hashes[0],
                    "output_sha256": digest,
                    "transform": transform,
                    "transform_version": version,
                },
            )
        )
        known[identity] = digest
        previous = identity
    return linked


def _validate_stages(raw: bytes, stages: list[SnapshotResponse]) -> None:
    # The same linker checks actual dependencies for both capture and replay.
    # Old captures without explicit input IDs retain their linear interpretation.
    expected = _link_stages(raw, stages, transform="replay", version="verification")
    for stored, verified in zip(stages, expected, strict=True):
        if stored.metadata.get("input_sha256") != verified.metadata["input_sha256"]:
            raise ValueError("Transformation input mismatch")
        if stored.metadata.get("output_sha256") != verified.metadata["output_sha256"]:
            raise ValueError("Transformation output mismatch")


class PipelineSnapshotObserver:
    """Test-owned observer for production stages, retaining completed work on error.

    Attach ``observe`` to TransformationPipeline.run. Close this context around
    execution. A failed pipeline retains completed stages with a failed receipt;
    successful capture remains unchecked until independent replay assertions run.
    """

    def __init__(self, store: SnapshotStore, source: Path, response: int, *, transform: str, version: str):
        self.store = store
        self.source = source
        self.response = response
        self.transform = transform
        self.version = version
        self.stages: list[SnapshotResponse] = []
        self.path: Path | None = None

    def observe(self, result: StageResult) -> None:
        self.stages.append(stage_snapshot(result))

    def __enter__(self) -> PipelineSnapshotObserver:
        return self

    def __exit__(self, exc_type, exc, traceback) -> Literal[False]:
        if self.stages:
            self.path = record_transform(
                self.store,
                self.source,
                self.response,
                self.stages,
                transform=self.transform,
                version=self.version,
            )
            if exc_type is not None:
                from catalyst_data_sdk.catalog.contracts import CheckReceipt
                from catalyst_data_sdk.testing.snapshots.receipts import (
                    manifest_digest,
                    record_receipt,
                )

                derived = SnapshotStore(self.source.parent / "transformations", capture_origin="synthetic")
                record_receipt(
                    derived,
                    self.path,
                    CheckReceipt(
                        check="pipeline_execution",
                        subject_digest=manifest_digest(self.path),
                        status="failed",
                        passed=len(self.stages),
                        failed=1,
                    ),
                )
        return False
