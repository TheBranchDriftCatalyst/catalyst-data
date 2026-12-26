"""``BaselineSelections.accept`` under concurrency.

Before the run lock, two concurrent acceptances of *different* candidates both
validated independently and both called ``os.replace``. The selection file never
tore -- ``replace`` is atomic -- but the loser was told it had succeeded while
its selection had ceased to exist. That is the silent last-writer-wins the plan
names: a lost update reported as a 200.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from catalyst_data_sdk.capture.digest import manifest_digest
from catalyst_data_sdk.capture.locking import LOCK_NAME, read_run_lock_owner
from catalyst_data_sdk.capture.store import SnapshotResponse, SnapshotStore
from catalyst_data_sdk.testing.baselines import BaselineConflict, BaselineSelections

CASE_ID = "provider:synthetic:" + hashlib.sha256(json.dumps({}, sort_keys=True).encode()).hexdigest()
CHILD = Path(__file__).resolve().parent.parent / "_lock_child.py"


@pytest.fixture
def store(tmp_path):
    return SnapshotStore(tmp_path, capture_origin="synthetic")


def capture(store: SnapshotStore, marker: bytes) -> Path:
    return store.record("synthetic", {}, [SnapshotResponse(marker, {"case_id": "c"})], {})


def test_current_digest_reports_absence_then_the_pinned_capture(store):
    selections = BaselineSelections(store)
    assert selections.current_digest(CASE_ID) is None
    candidate = capture(store, b'{"v":"A"}')
    selections.accept(CASE_ID, candidate, expected_digest=manifest_digest(candidate))
    assert selections.current_digest(CASE_ID) == manifest_digest(candidate)


def test_unchecked_accept_still_repoints_as_before(store):
    """Re-pointing a baseline is the normal operation and must not become an error."""
    selections = BaselineSelections(store)
    first, second = capture(store, b'{"v":"A"}'), capture(store, b'{"v":"B"}')
    selections.accept(CASE_ID, first, expected_digest=manifest_digest(first))
    selections.accept(CASE_ID, second, expected_digest=manifest_digest(second))
    assert selections.resolve(CASE_ID) == second


def test_a_stale_previous_is_refused_rather_than_overwritten(store):
    selections = BaselineSelections(store)
    first, second = capture(store, b'{"v":"A"}'), capture(store, b'{"v":"B"}')
    selections.accept(CASE_ID, first, expected_digest=manifest_digest(first), previous=None)
    with pytest.raises(BaselineConflict, match="reload before accepting"):
        selections.accept(CASE_ID, second, expected_digest=manifest_digest(second), previous=None)
    assert selections.resolve(CASE_ID) == first


def test_a_matching_previous_is_accepted(store):
    selections = BaselineSelections(store)
    first, second = capture(store, b'{"v":"A"}'), capture(store, b'{"v":"B"}')
    selections.accept(CASE_ID, first, expected_digest=manifest_digest(first), previous=None)
    selections.accept(CASE_ID, second, expected_digest=manifest_digest(second), previous=manifest_digest(first))
    assert selections.resolve(CASE_ID) == second


def test_the_lock_is_released_when_validation_rejects_the_candidate(store):
    selections = BaselineSelections(store)
    candidate = capture(store, b'{"v":"A"}')
    with pytest.raises(ValueError, match="Candidate digest changed"):
        selections.accept(CASE_ID, candidate, expected_digest="wrong")
    assert read_run_lock_owner(selections._transaction(CASE_ID)) is None
    selections.accept(CASE_ID, candidate, expected_digest=manifest_digest(candidate))


def test_different_cases_do_not_block_each_other(store):
    """The lock is per case, so one review does not refuse an unrelated one."""
    from catalyst_data_sdk.capture.locking import acquire_run_lock

    selections = BaselineSelections(store)
    other = "provider:synthetic:" + "0" * 64
    held = acquire_run_lock(selections._transaction(other))
    candidate = capture(store, b'{"v":"A"}')
    selections.accept(CASE_ID, candidate, expected_digest=manifest_digest(candidate))
    held()


def test_two_real_processes_accepting_the_same_case_yield_one_winner(store, tmp_path):
    """The regression test for the race, with two interpreters rather than threads.

    Both children carry the same stale ``previous`` -- "no baseline yet" -- which
    is what two browser tabs would hold. Exactly one acceptance survives and the
    other is told so, instead of both reporting success.
    """
    signals = tmp_path / "signals"
    signals.mkdir(parents=True)
    candidates = {"one": capture(store, b'{"v":"A"}'), "two": capture(store, b'{"v":"B"}')}
    children = {
        name: subprocess.Popen(
            [
                sys.executable,
                str(CHILD),
                "baseline",
                str(signals),
                name,
                str(store.root),
                CASE_ID,
                str(candidate),
                "absent",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for name, candidate in candidates.items()
    }
    deadline = time.monotonic() + 60
    while not all((signals / f"{name}.ready").exists() for name in children):
        assert time.monotonic() < deadline, "children never signalled ready"
        time.sleep(0.005)
    (signals / "go").write_text("")

    outcomes = {}
    for name, child in children.items():
        stdout, stderr = child.communicate(timeout=90)
        assert child.returncode == 0, f"{name} failed: {stderr}"
        outcomes[name] = stdout.strip().split()[-1]
    print("two-process baseline outcome:", outcomes)
    assert sorted(outcomes.values()) == ["accepted", "conflict"], outcomes

    winner = next(name for name, outcome in outcomes.items() if outcome == "accepted")
    selections = BaselineSelections(store)
    assert selections.resolve(CASE_ID) == candidates[winner]
    assert selections.current_digest(CASE_ID) == manifest_digest(candidates[winner])
    assert not (selections._transaction(CASE_ID) / LOCK_NAME).exists(), "lock outlived both writers"
