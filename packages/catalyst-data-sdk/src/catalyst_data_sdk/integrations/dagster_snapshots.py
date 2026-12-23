"""Optional catalog/check projection of retained provider captures. No acquisition."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import dagster as dg

from catalyst_data_sdk.integrations.dagster import guarded
from catalyst_data_sdk.pipelines.concordance import fingerprint
from catalyst_data_sdk.testing.snapshots.store import SnapshotStore


@dataclass(frozen=True)
class SuiteResult:
    passed: int
    failed: int
    skipped: int
    warnings: int = 0
    incomplete: int = 0

    @property
    def complete(self) -> bool:
        return self.passed > 0 and self.failed == 0 and self.skipped == 0 and self.incomplete == 0

    @property
    def status(self) -> Literal["passed", "warning", "failed", "incomplete"]:
        if self.failed:
            return "failed"
        if not self.complete:
            return "incomplete"
        return "warning" if self.warnings else "passed"


@dataclass(frozen=True)
class ProviderSuite:
    provider_id: str
    entry: str
    replay: Callable[[], SuiteResult]


def inventory(store: SnapshotStore, provider: str) -> dict[str, Any]:
    """Verify every retained generation; return only bounded operational metadata."""
    folder = store.resolve_path(provider)
    paths = sorted(folder.glob("*/manifest.json"))
    if not paths or len(paths) > 1000:
        raise ValueError("Missing captures or catalog generation bound exceeded")
    generations = []
    response_count = byte_count = 0
    origins = set()
    for path in paths:
        manifest, responses = store.read(path)
        if manifest["provider_id"] != provider:
            raise ValueError("Provider mismatch")
        generations.append(
            {
                "generation": path.parent.name,
                "manifest_sha256": fingerprint(path.read_bytes().hex()),
            }
        )
        response_count += len(responses)
        byte_count += sum(len(response.content) for response in responses)
        origins.add(manifest["capture_origin"])
    return {
        "snapshot/generations": len(paths),
        "snapshot/responses": response_count,
        "snapshot/bytes": byte_count,
        "snapshot/origins": ", ".join(sorted(origins)),
        "snapshot/inventory_digest": fingerprint(generations),
    }


def snapshot_definitions(store: SnapshotStore, suites: tuple[ProviderSuite, ...], explorer: Path) -> dg.Definitions:
    assets = []
    checks = []
    providers = [suite.provider_id for suite in suites]
    if len(set(providers)) != len(providers):
        raise ValueError("Duplicate provider suite")
    for suite in suites:
        # Validate provider names even when no captures have been recorded yet.
        store._provider(suite.provider_id)
        key = dg.AssetKey(["catalyst", "provider_snapshots", suite.provider_id])
        assets.append(
            dg.AssetSpec(
                key=key,
                group_name="provider_snapshots",
                description="Retained provider test captures. Integrity and offline replay are separate checks; neither establishes claim truth. Refresh through the explicit host capture command.",
                metadata={
                    "snapshot/suite_entry": suite.entry,
                    "snapshot/explorer": dg.MetadataValue.path(str(explorer)),
                    "snapshot/storage": dg.MetadataValue.path(str(store.resolve_path(suite.provider_id))),
                },
            )
        )

        def provider_checks(bound: ProviderSuite, asset_key: dg.AssetKey) -> list[Any]:
            @dg.asset_check(asset=asset_key, name="retained_bytes")
            def retained_bytes() -> dg.AssetCheckResult:
                try:
                    values = inventory(store, bound.provider_id)
                except Exception:
                    return dg.AssetCheckResult(
                        passed=False,
                        description="Capture missing, corrupt, outside storage bounds, or invalid. No response content logged.",
                    )
                return dg.AssetCheckResult(passed=True, metadata=values)

            @dg.asset_check(asset=asset_key, name="offline_provider_suite")
            def offline_provider_suite() -> dg.AssetCheckResult:
                result = guarded(bound.replay)
                return dg.AssetCheckResult(
                    passed=result.status == "passed",
                    severity=dg.AssetCheckSeverity.ERROR if result.failed else dg.AssetCheckSeverity.WARN,
                    description="Offline adapter/invariant suite; skipped coverage is incomplete. No live provider calls requested.",
                    metadata={
                        "suite/passed": result.passed,
                        "suite/failed": result.failed,
                        "suite/skipped": result.skipped,
                        "suite/warnings": result.warnings,
                        "suite/incomplete": result.incomplete,
                        "suite/status": result.status,
                        "suite/entry": bound.entry,
                    },
                )

            return [retained_bytes, offline_provider_suite]

        checks.extend(provider_checks(suite, key))

    @dg.sensor(
        name="provider_snapshot_catalog",
        minimum_interval_seconds=30,
        default_status=dg.DefaultSensorStatus.RUNNING,
    )
    def snapshot_sensor(context: dg.SensorEvaluationContext) -> dg.SensorResult:
        import json

        cursor = json.loads(context.cursor or "{}")
        events = []
        for provider in providers:
            try:
                values = inventory(store, provider)
            except Exception:
                # Missing/corrupt input is not a new successful capture. Checks expose it.
                continue
            digest = values["snapshot/inventory_digest"]
            if cursor.get(provider) != digest:
                events.append(
                    dg.AssetMaterialization(
                        asset_key=dg.AssetKey(["catalyst", "provider_snapshots", provider]),
                        metadata=values,
                    )
                )
                cursor[provider] = digest
        return dg.SensorResult(asset_events=events, cursor=json.dumps(cursor, sort_keys=True))

    return dg.Definitions(
        assets=assets,
        asset_checks=checks,
        sensors=[snapshot_sensor],
        jobs=[
            dg.define_asset_job(
                "provider_snapshot_checks",
                selection=dg.AssetSelection.all_asset_checks(),
                executor_def=dg.in_process_executor,
            )
        ],
    )
