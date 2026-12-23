"""Dagster projection of publisher-owned catalogs; no shared filesystem or database."""

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

import dagster as dg

from catalyst_data_sdk.catalog.contracts import CatalogEntry, CatalogProvider, PublishedRef
from catalyst_data_sdk.pipelines.concordance import fingerprint


def key(ref: PublishedRef) -> dg.AssetKey:
    return dg.AssetKey(
        [
            "catalyst",
            ref.publisher_id,
            "scope_" + fingerprint(ref.asset.scope_id)[:16],
            "asset_" + fingerprint(ref.asset.asset_id)[:16],
        ]
    )


def entry_metadata(entry: CatalogEntry, provider: CatalogProvider | None = None) -> dict[str, Any]:
    metadata = {
        "catalog/ref": dg.MetadataValue.json(entry.ref.model_dump(mode="json")),
        "catalog/sha256": entry.sha256,
        "catalog/bytes": entry.byte_length,
        "catalog/source_type": entry.source_type,
        "catalog/availability": entry.availability,
        "catalog/parents": dg.MetadataValue.json([p.model_dump(mode="json") for p in entry.parents]),
        "catalog/restricted_parents": entry.restricted_parent_count,
        "catalog/check_status": ", ".join(c.check + ": " + c.status for c in entry.checks) or "not_checked",
        "catalog/checks": dg.MetadataValue.json([c.model_dump(mode="json") for c in entry.checks]),
    }

    base = getattr(provider, "url", None)
    if entry.kind == "snapshot" and isinstance(base, str):
        url = urlsplit(base)
        if url.scheme in {"http", "https"} and not url.username and not url.password:
            query = urlencode(
                {
                    "provider": entry.ref.asset.scope_id.removeprefix("snapshots."),
                    "generation": entry.ref.asset.asset_id,
                }
            )
            metadata["catalog/snapshot_review"] = dg.MetadataValue.url(
                urlunsplit((url.scheme, url.netloc, "/catalog/snapshots", query, ""))
            )
    return metadata


def inventory(provider: CatalogProvider, scopes: tuple[str, ...]) -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    for scope in scopes:
        after = None
        seen = set()
        while True:
            page = provider.listing(scope, after)
            entries.extend(page.entries)
            if len(entries) > 1000:
                raise ValueError("Catalog projection exceeds 1000 heads; narrow publication")
            if page.next_cursor is None:
                break
            if page.next_cursor in seen:
                raise ValueError("Catalog pagination did not advance")
            seen.add(page.next_cursor)
            after = page.next_cursor
    return entries


def poll(provider: CatalogProvider, previous: dict[str, Any]) -> tuple[dict[str, Any], list[Any]]:
    """Checkpoint before inventory prevents a missed concurrent registration on bootstrap."""
    description = provider.describe()
    scopes = tuple(s.scope_id for s in description.scopes)
    heads = inventory(provider, scopes)
    old = previous.get("heads", {})
    checkpoints = dict(previous.get("checkpoints", {}))
    events: list[Any] = []
    for scope in description.scopes:
        after = checkpoints.get(scope.scope_id, scope.checkpoint)
        # Bounded catch-up; next tick resumes any remaining committed events.
        page = provider.changes(scope.scope_id, after)
        for change in page.changes:
            events.append(
                dg.AssetObservation(
                    asset_key=key(change.entry.ref),
                    metadata={
                        **entry_metadata(change.entry, provider),
                        "catalog/event_id": change.event_id,
                    },
                )
            )
        checkpoints[scope.scope_id] = page.next_cursor
    current = {}
    for entry in heads:
        identity = key(entry.ref).to_user_string()
        value = entry.model_dump(mode="json")
        current[identity] = value
        if value != old.get(identity) or previous.get("stale"):
            events.append(dg.AssetMaterialization(asset_key=key(entry.ref), metadata=entry_metadata(entry, provider)))
    for identity, value in old.items():
        if identity not in current:
            ref = PublishedRef.model_validate_json(json.dumps(value["ref"]))
            events.append(dg.AssetObservation(asset_key=key(ref), metadata={"catalog/availability": "withdrawn"}))
    return {
        "heads": current,
        "checkpoints": {s: checkpoints[s] for s in scopes},
        "stale": False,
    }, events


def federated_definitions(providers: Mapping[str, CatalogProvider]) -> dg.Definitions:
    specs: dict[dg.AssetKey, dg.AssetSpec] = {}
    for publisher, provider in providers.items():
        try:
            description = provider.describe()
            if publisher != description.publisher_id:
                raise ValueError("Publisher identity mismatch")
            for entry in inventory(provider, tuple(s.scope_id for s in description.scopes)):
                specs[key(entry.ref)] = dg.AssetSpec(
                    key=key(entry.ref),
                    deps=[key(parent) for parent in entry.parents],
                    group_name="federated_catalog",
                    description="Publisher-owned retained asset. Read the exact qualified reference through the authorized catalog client.",
                    metadata=entry_metadata(entry, provider),
                )
        except Exception:
            # A disconnected publisher must not prevent other code locations loading.
            continue

    @dg.sensor(
        name="federated_catalog_sync",
        minimum_interval_seconds=15,
        default_status=dg.DefaultSensorStatus.RUNNING,
    )
    def sync(context: dg.SensorEvaluationContext) -> dg.SensorResult:
        state = json.loads(context.cursor or "{}")
        events = []
        for publisher, provider in providers.items():
            previous = state.get(publisher, {})
            try:
                current, emitted = poll(provider, previous)
                state[publisher] = current
                events.extend(emitted)
            except Exception:
                if not previous.get("stale"):
                    for value in previous.get("heads", {}).values():
                        ref = PublishedRef.model_validate_json(json.dumps(value["ref"]))
                        events.append(
                            dg.AssetObservation(asset_key=key(ref), metadata={"catalog/availability": "stale"})
                        )
                state[publisher] = {**previous, "stale": True}
                context.log.warning("Catalog publisher unavailable; retained projection is stale.")
        return dg.SensorResult(asset_events=events, cursor=json.dumps(state, sort_keys=True))

    return dg.Definitions(assets=list(specs.values()), sensors=[sync])
