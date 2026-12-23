"""Optional Dagster catalog and concordance graph; install catalyst-data-sdk[dagster]."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypeVar

import dagster as dg

from catalyst_data_sdk import AssetRef, DataAssetRevision
from catalyst_data_sdk.pipelines.concordance import (
    PIPELINE_PREFIX,
    fingerprint,
    projection_metadata,
)
from catalyst_data_sdk.testing.snapshots.viewer.review import write_private


@dataclass(frozen=True)
class CatalogEvent:
    sequence: int
    asset: DataAssetRevision


@dataclass(frozen=True)
class CatalogPage:
    events: tuple[CatalogEvent, ...]
    next_cursor: int


class PipelineHost(Protocol):
    def scopes(self) -> tuple[str, ...]: ...
    def catalog(self, scope: str) -> tuple[DataAssetRevision, ...]: ...
    def events(self, scope: str, after: int) -> CatalogPage: ...
    def pin(self, scope: str, refs: tuple[AssetRef, ...]) -> AssetRef: ...
    def mentions(self, scope: str, ref: AssetRef) -> AssetRef: ...
    def concordance(self, scope: str, ref: AssetRef) -> AssetRef: ...
    def describe(self, ref: AssetRef) -> DataAssetRevision: ...


def scope_key(scope: str) -> str:
    return "scope_" + fingerprint(scope)[:16]


def source_key(ref: AssetRef) -> dg.AssetKey:
    return dg.AssetKey(["catalyst", scope_key(ref.scope_id), "source_" + fingerprint(ref.asset_id)[:16]])


def metadata(asset: DataAssetRevision) -> dict[str, Any]:
    return {
        key: dg.MetadataValue.json(value) if isinstance(value, dict) else value
        for key, value in projection_metadata(asset).items()
    }


T = TypeVar("T")


def guarded(action: Callable[[], T]) -> T:
    # Fail outside the exception handler so source/provider values never become
    # a chained exception in Dagster's persisted error log.
    try:
        return action()
    except Exception:
        pass
    raise dg.Failure(
        description="Catalyst operation failed validation, integrity, scope or current-policy checks. No source content is logged."
    )


class ReferenceIOManager(dg.ConfigurableIOManager):
    """Only exact AssetRefs are persisted, keyed by Dagster's run/step/output identifier."""

    root: str

    def _path(self, identifier: Sequence[str]) -> Path:
        directory = Path(self.root).resolve()
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        directory.chmod(0o700)
        return directory / (fingerprint(identifier) + ".json")

    def handle_output(self, context: dg.OutputContext, obj: AssetRef) -> None:
        def save() -> None:
            ref = AssetRef.model_validate(obj)
            write_private(self._path(context.get_identifier()), ref.model_dump_json())

        guarded(save)

    def load_input(self, context: dg.InputContext) -> AssetRef:
        def load() -> AssetRef:
            if context.upstream_output is None:
                raise ValueError("A pinned upstream output is required")
            path = self._path(context.upstream_output.get_identifier())
            if path.stat().st_size > 4096:
                raise ValueError("Reference receipt exceeds bounds")
            return AssetRef.model_validate_json(path.read_bytes())

        return guarded(load)


class SourceSelection(dg.Config):
    # Empty selects eligible heads once, in the first stage; downstream inputs are pinned.
    source_refs_json: str = "[]"


def definitions(host: PipelineHost, receipt_root: Path) -> dg.Definitions:
    assets: list[Any] = []
    jobs = []
    scopes = host.scopes()
    for scope in scopes:
        group = scope_key(scope)
        prefix = ["catalyst", group]
        known = host.catalog(scope)
        original = [asset for asset in known if not asset.envelope.source_type.startswith(PIPELINE_PREFIX)]
        for asset in original:
            assets.append(
                dg.AssetSpec(
                    key=source_key(asset.ref),
                    group_name=group,
                    description="Retained external source. Exact revision and source type are in metadata. Published by the host registry; no provider request is made here.",
                    metadata=metadata(asset),
                )
            )

        def pipeline_assets(
            bound_scope: str,
            bound_prefix: list[str],
            bound_group: str,
            inputs: list[DataAssetRevision],
        ) -> list[Any]:
            @dg.asset(
                name="pinned_sources",
                key_prefix=bound_prefix,
                group_name=bound_group,
                deps=[source_key(asset.ref) for asset in inputs],
                io_manager_key="sdk_refs",
                description="Freeze 1–100 eligible source revisions. Empty config selects eligible heads at run start; explicit source_refs_json replays exact revisions.",
            )
            def pinned_sources(context: dg.AssetExecutionContext, config: SourceSelection) -> AssetRef:
                def run() -> AssetRef:
                    if len(config.source_refs_json) > 100000:
                        raise ValueError("Selection exceeds bounds")
                    value = json.loads(config.source_refs_json)
                    if not isinstance(value, list) or len(value) > 100:
                        raise ValueError("Invalid source selection")
                    refs = tuple(AssetRef.model_validate(item) for item in value)
                    return host.pin(bound_scope, refs)

                ref = guarded(run)
                context.add_output_metadata(guarded(lambda: metadata(host.describe(ref))))
                return ref

            @dg.asset(
                name="entity_observations",
                key_prefix=bound_prefix,
                group_name=bound_group,
                ins={"pinned_sources": dg.AssetIn(key=dg.AssetKey(bound_prefix + ["pinned_sources"]))},
                io_manager_key="sdk_refs",
                description="Extract explicit structured identifiers and SEC CIKs; keep unsupported sources explicit. No LLM or network calls.",
            )
            def entity_observations(context: dg.AssetExecutionContext, pinned_sources: AssetRef) -> AssetRef:
                ref = guarded(lambda: host.mentions(bound_scope, pinned_sources))
                context.add_output_metadata(guarded(lambda: metadata(host.describe(ref))))
                return ref

            @dg.asset(
                name="concordance_candidates",
                key_prefix=bound_prefix,
                group_name=bound_group,
                ins={"entity_observations": dg.AssetIn(key=dg.AssetKey(bound_prefix + ["entity_observations"]))},
                io_manager_key="sdk_refs",
                description="Group exact namespaced identifiers into review candidates. Names never merge identities; no accepted knowledge-base entities are created.",
            )
            def concordance_candidates(context: dg.AssetExecutionContext, entity_observations: AssetRef) -> AssetRef:
                ref = guarded(lambda: host.concordance(bound_scope, entity_observations))
                context.add_output_metadata(guarded(lambda: metadata(host.describe(ref))))
                return ref

            return [pinned_sources, entity_observations, concordance_candidates]

        computed = pipeline_assets(scope, prefix, group, original)
        assets.extend(computed)
        jobs.append(
            dg.define_asset_job(
                "concordance_" + group,
                selection=dg.AssetSelection.assets(*computed),
                description="Local source-to-concordance proof of concept; retained inputs only, no external calls.",
            )
        )

    @dg.sensor(
        name="sdk_catalog_events",
        minimum_interval_seconds=15,
        default_status=dg.DefaultSensorStatus.RUNNING,
    )
    def catalog_sensor(context: dg.SensorEvaluationContext) -> dg.SensorResult:
        def poll() -> dg.SensorResult:
            cursor = json.loads(context.cursor or "{}")
            if not isinstance(cursor, dict):
                raise ValueError("Invalid catalog cursor")
            events = []
            for scope in scopes:
                after = cursor.get(scope, 0)
                if type(after) is not int or after < 0:
                    raise ValueError("Invalid catalog cursor")
                page = host.events(scope, after)
                for event in page.events:
                    # Pipeline outputs have their own executable Dagster assets.
                    if event.asset.envelope.source_type.startswith(PIPELINE_PREFIX):
                        continue
                    events.append(
                        dg.AssetMaterialization(
                            asset_key=source_key(event.asset.ref),
                            metadata={
                                **metadata(event.asset),
                                "sdk/event_id": f"{scope_key(scope)}:{event.sequence}",
                            },
                        )
                    )
                cursor[scope] = page.next_cursor
            return dg.SensorResult(asset_events=events, cursor=json.dumps(cursor, sort_keys=True))

        return guarded(poll)

    return dg.Definitions(
        assets=assets,
        jobs=jobs,
        sensors=[catalog_sensor],
        resources={"sdk_refs": ReferenceIOManager(root=str(receipt_root))},
    )
