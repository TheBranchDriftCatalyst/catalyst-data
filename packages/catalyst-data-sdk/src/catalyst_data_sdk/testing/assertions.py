"""Optional assertions for host adapter suites; no pytest or database dependency."""

from __future__ import annotations

import hashlib

from catalyst_data_sdk import AssetEnvelope, AssetRef, AssetRegistry
from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse


def assert_registered_capture(
    registry: AssetRegistry,
    ref: AssetRef,
    response: SnapshotResponse,
    expected_envelope: AssetEnvelope,
) -> None:
    """Check a raw capture's retained bytes and independently specified provenance.

    Pass a response from SnapshotStore.read(), which verifies the capture hash.
    This checks retention, not extraction correctness or truth of a source claim.
    Failure messages deliberately exclude source bodies and metadata.
    """
    asset = registry.get(ref)
    assert asset.ref == ref, "Registry returned a different asset revision"
    assert asset.envelope == expected_envelope, "Asset provenance differs from the expected envelope"
    assert asset.byte_length == len(response.content), "Asset byte length differs from capture"
    assert asset.content_sha256 == hashlib.sha256(response.content).hexdigest(), "Asset hash differs from capture"
    assert registry.read(ref) == response.content, "Retained asset bytes differ from capture"


def assert_transformation_replay(expected: list[SnapshotResponse], actual: list[SnapshotResponse]) -> None:
    """Compare a fresh deterministic pipeline against retained stage bytes.

    The caller must run the transforms again; do not supply retained bytes as actual.
    This is regression evidence, not proof of semantic correctness. Independently
    assert domain values in fixture tests. Never print source content on failure.
    """
    assert len(expected) == len(actual), "Transformation stage count differs"
    for index, (baseline, replay) in enumerate(zip(expected, actual, strict=True)):
        assert baseline.metadata.get("stage") == replay.metadata.get("stage"), f"Stage {index} identity differs"
        assert hashlib.sha256(baseline.content).digest() == hashlib.sha256(replay.content).digest(), (
            f"Stage {index} output differs"
        )
