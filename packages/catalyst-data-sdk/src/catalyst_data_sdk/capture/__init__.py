"""Capture primitives shared by every consumer of retained provider recordings.

This package is the *bottom* of the SDK's snapshot seam. It owns storage,
identity, digests, bounds, credential scrubbing, path hardening, atomic writes
and run-level write locking, and it imports **nothing** from ``testing/``,
``benchmark/`` or ``viewer/``. Both the pass/fail harness (``testing/``) and the
scoring harness (``benchmark/``) build on it without ever reaching across to
each other.

Enforced by ``tests/architecture/test_package_boundaries.py``.
"""

from catalyst_data_sdk.capture.atomic import write_private as write_private
from catalyst_data_sdk.capture.digest import manifest_digest as manifest_digest
from catalyst_data_sdk.capture.identity import keyed_responses as keyed_responses
from catalyst_data_sdk.capture.identity import response_key as response_key
from catalyst_data_sdk.capture.locking import RunLocked as RunLocked
from catalyst_data_sdk.capture.locking import RunLockError as RunLockError
from catalyst_data_sdk.capture.locking import acquire_run_lock as acquire_run_lock
from catalyst_data_sdk.capture.locking import read_run_lock_owner as read_run_lock_owner
from catalyst_data_sdk.capture.locking import run_lock as run_lock
from catalyst_data_sdk.capture.store import SnapshotResponse as SnapshotResponse
from catalyst_data_sdk.capture.store import SnapshotStore as SnapshotStore
