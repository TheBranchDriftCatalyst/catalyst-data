"""Synthetic contract evidence, with explicit baseline review rather than auto-approval."""

import hashlib

import pytest
from catalyst_data_sdk.testing.snapshots.baselines import BaselineSelections
from catalyst_data_sdk.testing.snapshots.compatibility import ComparisonPolicy, compare_json
from catalyst_data_sdk.testing.snapshots.receipts import manifest_digest
from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse, SnapshotStore
from catalyst_data_sdk.testing.snapshots.suite import compare_capture

CASE_ID = "provider:synthetic:" + hashlib.sha256(b"{}").hexdigest()


def response(case, content=b'{"amount":"1.00"}'):
    return SnapshotResponse(content, {"case_id": case, "media_type": "application/json"})


@pytest.fixture
def store(tmp_path):
    return SnapshotStore(tmp_path, capture_origin="synthetic")


def capture(store, values):
    return store.record("synthetic", {}, values, {})


def accept(store, path):
    BaselineSelections(store).accept(CASE_ID, path, expected_digest=manifest_digest(path))


def test_missing_baseline_is_incomplete_and_never_accepted(store):
    candidate = capture(store, [response("one")])
    assert compare_capture(store, candidate, case_id=CASE_ID).status == "incomplete"
    assert BaselineSelections(store).resolve(CASE_ID) is None


def test_ordering_is_not_identity(store):
    baseline = capture(store, [response("one"), response("two", b'{"other":true}')])
    accept(store, baseline)
    candidate = capture(store, [response("two", b'{"other":true}'), response("one")])
    assert compare_capture(store, candidate, case_id=CASE_ID).status == "passed"


@pytest.mark.parametrize(
    "content,status",
    [
        (b'{"amount":"1.00","new":true}', "warning"),
        (b"{}", "failed"),
        (b'{"amount":1}', "failed"),
        (b'{"amount":"1.01"}', "failed"),
    ],
)
def test_compatible_and_breaking_changes(store, content, status):
    baseline = capture(store, [response("one")])
    accept(store, baseline)
    candidate = capture(store, [response("one", content)])
    receipt = compare_capture(store, candidate, case_id=CASE_ID)
    assert receipt.status == status
    assert receipt.details["baseline_digest"] == manifest_digest(baseline)
    assert receipt.details["candidate_digest"] == manifest_digest(candidate)
    assert BaselineSelections(store).resolve(CASE_ID) == baseline


@pytest.mark.parametrize(
    "values",
    [
        [response("one"), response("one")],
        [SnapshotResponse(b"{}", {}), SnapshotResponse(b"{}", {})],
    ],
)
def test_ambiguous_responses_fail_closed(store, values):
    baseline = capture(store, [response("one")])
    accept(store, baseline)
    assert compare_capture(store, capture(store, values), case_id=CASE_ID).status == "failed"


def test_acceptance_requires_exact_digest(store):
    candidate = capture(store, [response("one")])
    with pytest.raises(ValueError, match="digest changed"):
        BaselineSelections(store).accept(CASE_ID, candidate, expected_digest="wrong")
    assert BaselineSelections(store).resolve(CASE_ID) is None


def test_volatility_is_explicit_and_does_not_hide_type_drift():
    policy = ComparisonPolicy(volatile_paths=("/time",))
    assert compare_json(b'{"time":1}', b'{"time":2}', policy).status == "passed"
    assert compare_json(b'{"time":1}', b'{"time":"2"}', policy).status == "failed"
    assert compare_json(b'{"amount":1.00}', b'{"amount":1.0}').status == "failed"


def test_stage_revision_and_parent_contract_cannot_inherit_green(store):
    original = SnapshotResponse(b"{}", {"stage": "normalize", "stage_version": "1", "input_ids": ["parse"]})
    baseline = capture(store, [original])
    accept(store, baseline)
    changed = SnapshotResponse(original.content, original.metadata | {"stage_version": "2"})
    receipt = compare_capture(store, capture(store, [changed]), case_id=CASE_ID)
    assert receipt.status == "failed"
    assert receipt.differences[0]["path"].endswith("stage_version")


def test_large_diff_receipt_stays_readable_and_bounded(store):
    import json

    from catalyst_data_sdk.testing.snapshots.receipts import receipts

    baseline = capture(store, [response("one", b"{}")])
    accept(store, baseline)
    candidate = capture(store, [response("one", json.dumps({"x" * 300 + str(i): i for i in range(100)}).encode())])
    receipt = compare_capture(store, candidate, case_id=CASE_ID)
    loaded = receipts(store, candidate)[0]
    assert loaded == receipt
    assert loaded.difference_count == 100
    assert len(loaded.differences) == 20


def test_accepted_manifest_digest_is_immutable_even_when_bytes_still_validate(store):
    import json

    baseline = capture(store, [response("one")])
    accept(store, baseline)
    manifest = json.loads(baseline.read_bytes())
    manifest["verification"] = {"different_review": True}
    baseline.write_text(json.dumps(manifest))
    # Response integrity alone still passes; the accepted manifest pin must not.
    store.read(baseline)
    with pytest.raises(ValueError, match="Baseline manifest changed"):
        BaselineSelections(store).resolve(CASE_ID)


def test_acceptance_rejects_candidate_from_another_case(store):
    candidate = capture(store, [response("one")])
    with pytest.raises(ValueError, match="case identity"):
        BaselineSelections(store).accept("provider:wrong:case", candidate, expected_digest=manifest_digest(candidate))
