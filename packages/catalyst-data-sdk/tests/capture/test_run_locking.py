"""Run-level write locking: exclusion, release, reclamation policy, real contention.

The two-process test at the bottom is the one that matters. Thread-level
contention in one interpreter shares a pid and a GIL and will happily pass
against a lock that corrupts the moment two real writers meet.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from catalyst_data_sdk.capture.locking import (
    LOCK_NAME,
    UNKNOWN_IDENTITY,
    LockOwner,
    RunLocked,
    RunLockError,
    acquire_run_lock,
    boot_identity,
    filesystem_kind,
    read_run_lock_owner,
    reclaim_verdict,
    run_lock,
)

CHILD = Path(__file__).resolve().parent.parent / "_lock_child.py"


@pytest.fixture
def run(tmp_path):
    return tmp_path / "run"


def plant(run: Path, **overrides) -> LockOwner:
    """Install a lock owned by a fabricated writer, as a crash would leave it."""
    pid = overrides.pop("pid")
    fields = {
        "token": f"{pid}-deadbeef",
        "pid": pid,
        "hostname": socket.gethostname(),
        "boot_id": boot_identity(),
        "acquired_at": "2026-01-01T00:00:00+00:00",
        **overrides,
    }
    owner = LockOwner(**fields)
    lock = run / LOCK_NAME
    lock.mkdir(parents=True)
    (lock / owner.token).write_bytes(owner.encode())
    return owner


def dead_pid() -> int:
    """A pid that definitely belonged to a process and definitely does not now."""
    child = subprocess.Popen([sys.executable, "-c", ""])
    assert child.wait(timeout=60) == 0
    return child.pid


def test_acquire_release_reacquire(run):
    release = acquire_run_lock(run)
    assert read_run_lock_owner(run).pid == os.getpid()
    release()
    assert read_run_lock_owner(run) is None
    assert not (run / LOCK_NAME).exists()
    acquire_run_lock(run)()
    assert read_run_lock_owner(run) is None


def test_release_is_idempotent(run):
    release = acquire_run_lock(run)
    release()
    release()


def test_second_acquirer_is_refused_while_the_first_holds_it(run):
    release = acquire_run_lock(run)
    with pytest.raises(RunLocked) as refusal:
        acquire_run_lock(run)
    assert str(run) in str(refusal.value)
    # Refusal must not have damaged the incumbent.
    assert read_run_lock_owner(run).pid == os.getpid()
    release()
    acquire_run_lock(run)()


def test_a_refused_acquirer_leaves_no_debris(run):
    release = acquire_run_lock(run)
    with pytest.raises(RunLocked):
        acquire_run_lock(run)
    release()
    assert sorted(path.name for path in run.iterdir()) == []


def test_release_happens_on_exception_not_only_clean_exit(run):
    with pytest.raises(ZeroDivisionError), run_lock(run):
        assert read_run_lock_owner(run) is not None
        _ = 1 / 0
    assert read_run_lock_owner(run) is None
    acquire_run_lock(run)()


def test_body_exception_is_never_replaced_by_a_release_failure(run):
    """The caller needs the real error, not a lock-cleanup complaint on top of it."""
    with pytest.raises(ValueError, match="the actual problem"), run_lock(run):
        # Simulate someone force-breaking the lock mid-transaction: release will
        # then fail, and must stay quiet about it.
        for entry in (run / LOCK_NAME).iterdir():
            entry.unlink()
        raise ValueError("the actual problem")


def test_release_reports_a_lock_broken_underneath_it(run):
    release = acquire_run_lock(run)
    for entry in (run / LOCK_NAME).iterdir():
        entry.unlink()
    with pytest.raises(RunLockError, match="removed by someone else"):
        release()


def test_a_file_where_the_lock_belongs_is_a_layout_error_not_a_refusal(run):
    run.mkdir(parents=True)
    (run / LOCK_NAME).write_text("")
    with pytest.raises(RunLockError, match="not a lock directory"):
        acquire_run_lock(run)


def test_stale_lock_from_a_dead_local_process_is_reclaimed(run):
    owner = plant(run, pid=dead_pid())
    assert reclaim_verdict(owner, run) == (True, "same boot, pid is gone")
    release = acquire_run_lock(run)
    assert read_run_lock_owner(run).pid == os.getpid()
    release()


def test_stale_lock_from_another_host_is_never_reclaimed(run):
    owner = plant(run, pid=dead_pid(), hostname="some-other-machine")
    reclaim, reason = reclaim_verdict(owner, run)
    assert reclaim is False
    assert "cross-host reclamation is never attempted" in reason
    with pytest.raises(RunLocked, match="another host"):
        acquire_run_lock(run)
    # And the foreign lock is still intact afterwards.
    assert read_run_lock_owner(run).hostname == "some-other-machine"


def test_a_live_local_pid_is_not_reclaimed(run):
    owner = plant(run, pid=os.getpid())
    assert reclaim_verdict(owner, run)[0] is False
    with pytest.raises(RunLocked, match="pid reads as alive"):
        acquire_run_lock(run)


def test_a_different_boot_excludes_pid_recycling_and_is_reclaimed(run):
    owner = plant(run, pid=os.getpid(), boot_id="darwin-kern.boottime:1.000000")
    reclaim, reason = reclaim_verdict(owner, run)
    assert reclaim is True
    assert "different kernel boot" in reason
    acquire_run_lock(run)()


def test_an_unknown_boot_identity_blocks_reclamation(run):
    """No stable boot id means a pid cannot be attributed, so the lock stands."""
    owner = plant(run, pid=dead_pid(), boot_id=UNKNOWN_IDENTITY)
    assert reclaim_verdict(owner, run) == (
        False,
        "no stable boot identity on this platform, so a pid cannot be attributed to a boot",
    )
    with pytest.raises(RunLocked):
        acquire_run_lock(run)


def test_an_unreadable_owner_record_is_never_reclaimed(run):
    lock = run / LOCK_NAME
    lock.mkdir(parents=True)
    (lock / "1-garbage").write_text("not json")
    assert read_run_lock_owner(run) is None
    with pytest.raises(RunLocked):
        acquire_run_lock(run)


def test_owner_records_pid_hostname_and_boot_identity(run):
    release = acquire_run_lock(run)
    entry = next((run / LOCK_NAME).iterdir())
    recorded = json.loads(entry.read_bytes())
    assert recorded["pid"] == os.getpid()
    assert recorded["hostname"] == socket.gethostname()
    assert recorded["boot_id"] == boot_identity()
    assert recorded["boot_id"] != UNKNOWN_IDENTITY, "macOS and Linux both have a usable boot identity"
    release()


def test_boot_identity_is_self_describing_and_never_invented():
    identity = boot_identity()
    assert identity.startswith(("linux-boot-id:", "darwin-kern.boottime:")) or identity == UNKNOWN_IDENTITY


def test_the_temporary_directory_is_a_confirmed_local_filesystem(tmp_path):
    """Reclamation is gated on this; if it ever returns None the gate closes."""
    assert filesystem_kind(tmp_path) is not None


def test_locking_refuses_remote_storage(run, monkeypatch):
    monkeypatch.setattr("catalyst_data_sdk.capture.locking.filesystem_kind", lambda path: "nfs4")
    with pytest.raises(RunLockError, match="requires local storage"):
        acquire_run_lock(run)


def test_zero_timeout_refuses_without_waiting(run):
    """The default is the TypeScript behaviour: refuse now, do not queue."""
    acquire_run_lock(run)
    started = time.monotonic()
    with pytest.raises(RunLocked):
        acquire_run_lock(run)
    assert time.monotonic() - started < 0.25


def test_a_timeout_waits_before_giving_up(run):
    acquire_run_lock(run)
    started = time.monotonic()
    with pytest.raises(RunLocked):
        acquire_run_lock(run, timeout=0.2)
    assert time.monotonic() - started >= 0.2


def test_a_timeout_acquires_once_the_incumbent_releases(run):
    release = acquire_run_lock(run)
    threading.Timer(0.05, release).start()
    second = acquire_run_lock(run, timeout=30)
    assert read_run_lock_owner(run) is not None
    second()


def test_unrelated_runs_do_not_contend(tmp_path):
    first = acquire_run_lock(tmp_path / "one")
    second = acquire_run_lock(tmp_path / "two")
    first()
    second()


def test_two_real_processes_contend_and_exactly_one_wins(tmp_path):
    """The test the plan insists on: two processes, one run, one winner.

    The winner holds until ``stop``, and ``stop`` is only written once both
    children have reported, so the loser was genuinely refused rather than
    arriving after the lock was free.
    """
    signals, target = tmp_path / "signals", tmp_path / "run"
    signals.mkdir(parents=True)
    children = {
        name: subprocess.Popen(
            [sys.executable, str(CHILD), "lock", str(signals), name, str(target)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for name in ("one", "two")
    }
    deadline = time.monotonic() + 60

    def settled() -> bool:
        return all(
            (signals / f"{name}.acquired").exists() or (signals / f"{name}.refused").exists() for name in children
        )

    while not all((signals / f"{name}.ready").exists() for name in children):
        assert time.monotonic() < deadline, "children never signalled ready"
        time.sleep(0.005)
    (signals / "go").write_text("")
    while not settled():
        assert time.monotonic() < deadline, "children never settled"
        time.sleep(0.005)
    # Both outcomes are now fixed, with the winner still holding the lock.
    assert read_run_lock_owner(target) is not None, "nobody holds the run"
    (signals / "stop").write_text("")

    outcomes = {}
    for name, child in children.items():
        stdout, stderr = child.communicate(timeout=90)
        assert child.returncode == 0, f"{name} failed: {stderr}"
        outcomes[name] = stdout.strip().split()[-1]
    print("two-process outcome:", outcomes)
    assert sorted(outcomes.values()) == ["acquired", "refused"], outcomes
    assert read_run_lock_owner(target) is None, "the winner did not release"
