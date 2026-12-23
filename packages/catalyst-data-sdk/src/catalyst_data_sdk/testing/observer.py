"""Test-owned observer that turns a failed pipeline run into a failed receipt.

Split out of ``snapshots/transforms.py``. The recording primitives stayed in
``capture/transforms.py``; this class did not, because writing a failed
``CheckReceipt`` is a *testing* verdict. Keeping it next to the recorder forced
``capture/`` to import ``testing/`` -- via a function-body import that read as
harmless and is not.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from catalyst_data_sdk.capture.digest import manifest_digest
from catalyst_data_sdk.capture.store import SnapshotResponse, SnapshotStore
from catalyst_data_sdk.capture.transforms import record_transform, stage_snapshot
from catalyst_data_sdk.catalog.contracts import CheckReceipt
from catalyst_data_sdk.pipelines.transformations import StageResult
from catalyst_data_sdk.testing.receipts import record_receipt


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
