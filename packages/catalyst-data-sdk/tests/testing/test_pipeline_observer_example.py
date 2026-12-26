"""Executable companion to ARCHITECTURE.md: two stages, test-owned snapshots."""

from pathlib import Path

import pytest
from catalyst_data_sdk.capture.store import SnapshotResponse, SnapshotStore
from catalyst_data_sdk.capture.transforms import read_transform
from catalyst_data_sdk.pipelines.transformations import (
    StageValue,
    TransformationPipeline,
    TransformationStage,
)
from catalyst_data_sdk.testing.observer import PipelineSnapshotObserver
from catalyst_data_sdk.testing.receipts import receipts


def trim(inputs: tuple[StageValue, ...]) -> StageValue:
    return StageValue(inputs[0].content.strip(), "text/plain")


def uppercase(inputs: tuple[StageValue, ...]) -> StageValue:
    return StageValue(inputs[0].content.upper(), "text/plain")


def test_two_stage_example(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path / "snapshots", capture_origin="synthetic")
    source = store.record("example.text", {}, [SnapshotResponse(b"  hello  ", {"media_type": "text/plain"})], {})
    pipeline = TransformationPipeline(
        "clean-text",
        "1",
        (
            TransformationStage("trim", "1", ("capture",), trim),
            TransformationStage("uppercase", "1", ("trim",), uppercase),
        ),
    )
    with PipelineSnapshotObserver(
        store, source, 0, transform=pipeline.pipeline_id, version=pipeline.version
    ) as snapshots:
        results = pipeline.run(StageValue(b"  hello  ", "text/plain"), observe=snapshots.observe)
        assert results[0].output.content == b"hello"
        assert results[1].output.content == b"HELLO"
    assert snapshots.path is not None
    retained = read_transform(store, source, snapshots.path.parent.name)
    assert retained is not None
    assert [stage.content for stage in retained[1]] == [b"hello", b"HELLO"]
    assert retained[1][1].metadata["input_ids"] == ["trim"]
    assert store.read(source)[1][0].content == b"  hello  "


def test_later_failure_retains_completed_stage_and_failed_receipt(tmp_path: Path) -> None:
    def fail(inputs: tuple[StageValue, ...]) -> StageValue:
        raise ValueError("Synthetic later-stage failure")

    store = SnapshotStore(tmp_path, capture_origin="synthetic")
    source = store.record("example.text", {}, [SnapshotResponse(b" hello ", {})], {})
    pipeline = TransformationPipeline(
        "failure-example",
        "1",
        (
            TransformationStage("trim", "1", ("capture",), trim),
            TransformationStage("broken", "1", ("trim",), fail),
        ),
    )
    with pytest.raises(ValueError, match="Synthetic later-stage failure"):
        with PipelineSnapshotObserver(
            store, source, 0, transform=pipeline.pipeline_id, version=pipeline.version
        ) as snapshots:
            pipeline.run(StageValue(b" hello ", "text/plain"), observe=snapshots.observe)
    assert snapshots.path is not None
    retained = read_transform(store, source, snapshots.path.parent.name)
    assert retained is not None
    assert [s.metadata["stage"] for s in retained[1]] == ["trim"]
    derived = SnapshotStore(source.parent / "transformations", capture_origin="synthetic")
    check = next(c for c in receipts(derived, snapshots.path) if c.check == "pipeline_execution")
    assert check.status == "failed" and check.failed == 1
