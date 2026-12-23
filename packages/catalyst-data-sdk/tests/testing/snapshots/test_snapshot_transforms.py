"""Standalone transformation snapshots; no application, provider or database imports."""

import pytest
from catalyst_data_sdk.testing.assertions import assert_transformation_replay
from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse, SnapshotStore
from catalyst_data_sdk.testing.snapshots.transforms import read_transform, record_transform


def test_generic_pipeline_replay_and_tamper_detection(tmp_path):
    store = SnapshotStore(tmp_path, capture_origin="synthetic")
    source = store.record("example", {}, [SnapshotResponse(b"  sample  ", {})], {})

    def transform(raw):
        clean = raw.strip()
        return [
            SnapshotResponse(clean, {"stage": "strip"}),
            SnapshotResponse(clean.upper(), {"stage": "uppercase"}),
        ]

    output = transform(b"  sample  ")
    path = record_transform(store, source, 0, output, transform="text-demo", version="1")
    _, retained = read_transform(store, source)
    assert retained[1].content == b"SAMPLE"
    assert_transformation_replay(retained, transform(b"  sample  "))
    with pytest.raises(AssertionError, match="output differs"):
        assert_transformation_replay(retained, transform(b"changed"))
    (path.parent / "000.bin").write_bytes(b"tampered")
    with pytest.raises(ValueError):
        read_transform(store, source)


def test_branching_pipeline_snapshots_retain_actual_parents(tmp_path):
    from catalyst_data_sdk.pipelines.transformations import (
        StageValue,
        TransformationPipeline,
        TransformationStage,
    )
    from catalyst_data_sdk.testing.snapshots.transforms import stage_snapshot

    pipeline = TransformationPipeline(
        "synthetic.branch",
        "1",
        (
            TransformationStage(
                "clean",
                "1",
                ("capture",),
                lambda inputs: StageValue(inputs[0].content.strip(), "text/plain"),
            ),
            TransformationStage(
                "upper",
                "1",
                ("clean",),
                lambda inputs: StageValue(inputs[0].content.upper(), "text/plain"),
            ),
            TransformationStage(
                "lower",
                "1",
                ("clean",),
                lambda inputs: StageValue(inputs[0].content.lower(), "text/plain"),
            ),
            TransformationStage(
                "join",
                "1",
                ("upper", "lower"),
                lambda inputs: StageValue(b"|".join(value.content for value in inputs), "text/plain"),
            ),
        ),
    )
    raw = b"  Sample  "
    store = SnapshotStore(tmp_path, capture_origin="synthetic")
    source = store.record("example", {}, [SnapshotResponse(raw, {})], {})
    results = pipeline.run(StageValue(raw, "text/plain"))
    stages = [stage_snapshot(result) for result in results]
    record_transform(store, source, 0, stages, transform=pipeline.pipeline_id, version=pipeline.version)
    _, retained = read_transform(store, source)
    assert retained[2].metadata["input_ids"] == ["clean"]
    assert retained[2].metadata["input_hashes"] == [results[0].output.sha256]
    assert retained[3].metadata["input_hashes"] == [
        results[1].output.sha256,
        results[2].output.sha256,
    ]
    assert retained[3].content == b"SAMPLE|sample"
    forged = SnapshotResponse(stages[2].content, stages[2].metadata | {"input_hashes": ["0" * 64]})
    with pytest.raises(ValueError, match="input hash mismatch"):
        record_transform(
            store,
            source,
            0,
            stages[:2] + [forged],
            transform=pipeline.pipeline_id,
            version=pipeline.version,
        )
