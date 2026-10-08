"""Dagster definitions — the ingestion trigger layer (ADR-0013 §4).

SCAFFOLD STATE: one asset that proves the stone path end-to-end against a local
fixture, plus the schedule shape. The live senate.gov sweep is the next step.

Why Dagster is here at all, stated honestly: for v0's literal scope — nine URLs on
a timer — a cron job would do. It is here because bronze/iron/silver genuinely are
a lineage and partition problem, and migrating a cron job's accrued state into an
asset system later is work with no payoff.

THE LOOP PROHIBITION (SPEC §9.4, INGESTION_AND_AGENTS §4): no trigger in this file
may ever be driven by spine projection state. Trivially satisfied in v0 — there is
no spine coupling at all — but the obvious P1 feature ("re-poll when the graph shows
a stale seat") is exactly the circular dependency the spec forbids. Later triggers
subscribe to selection deltas and event types, never "rerun when any node changes".
"""

# NO `from __future__ import annotations` IN THIS FILE, and it is not an oversight.
#
# PEP 563 turns every annotation into a string at def time. Dagster's
# `_validate_context_type_hint` reads `inspect.signature(fn).parameters[0].annotation`
# and compares it by IDENTITY against the AssetExecutionContext / OpExecutionContext
# / AssetCheckExecutionContext classes. Under PEP 563 it receives the *string*
# "AssetExecutionContext", which is in none of those, so every @asset in the module
# fails at import with:
#
#   DagsterInvalidDefinitionError: Cannot annotate `context` parameter with type
#   AssetExecutionContext. `context` must be annotated with AssetExecutionContext, ...
#
# — a message that reads like the annotation is wrong when the annotation is right
# and the *representation* is wrong. The whole code location fails to load, so the
# Dagster UI shows an error rather than the asset graph. Verified against
# dagster 1.13.25.
#
# Python 3.13 evaluates `dict[str, str]` and `str | None` natively, so the import
# buys this module nothing anyway.

import os
from datetime import UTC, datetime
from pathlib import Path

from dagster import (
    AssetExecutionContext,
    DefaultScheduleStatus,
    Definitions,
    MetadataValue,
    ScheduleDefinition,
    asset,
    define_asset_job,
)

from congress_wtf import __version__
from congress_wtf.layers import Layer
from congress_wtf.store import LocalArtifactStore, Observation, artifact_ref

# Self-identify so a producer declares its own identity IN CODE rather than relying
# on a deployment manifest — the mechanism upstream uses to avoid the
# unresolvable-producer-segment failure its path_builder records a P0 for.
os.environ.setdefault("DAGSTER_CODE_LOCATION", "congress_wtf")


def _store() -> LocalArtifactStore:
    return LocalArtifactStore(os.environ.get("GOVOS_ARTIFACT_ROOT", ".local/stone"))


@asset(
    group_name="stone",
    compute_kind="http",
    metadata={"layer": Layer.STONE.value},
    description="Stone-layer capture proof: stores a payload content-addressed and records one observation.",
)
def stone_capture_smoke(context: AssetExecutionContext) -> dict[str, str]:
    """Prove the stone path works without touching the network.

    Deliberately offline so `tilt up` is green on a clean checkout with no API key —
    SPEC §1's no-credentials property. The live sweep replaces the payload, not the
    path.
    """
    store = _store()
    payload = (
        b'{"_scaffold":"congress-wtf stone capture smoke",'
        b'"note":"replaced by the senate.gov nine-bucket sweep"}'
    )
    digest = store.put(payload)

    observation = Observation(
        artifact_digest=digest,
        request_url="fixture://scaffold/stone-capture-smoke",
        request_method="GET",
        retrieved_at=datetime.now(UTC),
        http_status=200,
        # An explicit (scope, window) pair, never a boolean — see store.Observation.
        population_scope="scaffold_fixture",
        window=None,
        api_version="n/a",
        client_version=__version__,
    )
    store.record_observation(observation)

    ref = artifact_ref(digest)
    context.add_output_metadata(
        {
            "artifact_ref": MetadataValue.text(ref),
            "sha256": MetadataValue.text(digest),
            "bytes": MetadataValue.int(len(payload)),
            "store_root": MetadataValue.path(str(Path(store.root).resolve())),
        }
    )
    context.log.info("stone artifact stored ref=%s bytes=%d", ref, len(payload))
    return {"artifact_ref": ref, "sha256": digest}


stone_job = define_asset_job("stone_capture", selection=[stone_capture_smoke])

#: ADR-0008 cadence for the real sweep is roughly nine conditional GETs per hour.
#: Hourly here; the live sweep will use If-Modified-Since, NOT If-None-Match —
#: senate.gov serves an ETag but does not honour it. `congress_wtf.fetch` encodes
#: that per host: `HOST_POLICIES["senate.gov"].conditional` is IF_MODIFIED_SINCE.
#:
#: ════════════════════════════════════════════════════════════════════════════════
#: THIS SCHEDULE IS STOPPED. IT HAS NEVER ONCE EXECUTED.
#: ════════════════════════════════════════════════════════════════════════════════
#:
#: `default_status` is passed EXPLICITLY, and it is passed with the value Dagster
#: would have defaulted to anyway. That is the point. Before this line the stopped
#: state was an accident of the default: a repo-wide grep for `default_status`
#: returned ZERO hits, so nothing in the tree recorded that the schedule does not
#: run — while three documents described it as live. Verified against dagster
#: 1.13.25: the daemon ticks only schedules whose instigator state is RUNNING, so a
#: STOPPED schedule is inert no matter how correct its cron is.
#:
#: An explicit value turns an accident into a decision and gives the grep something
#: to find. `tests/test_definitions.py` asserts it, so starting the schedule means
#: deliberately changing a test — and that test names the three documents that have
#: to change with it.
#:
#: WHY IT STAYS STOPPED FOR NOW: the only asset in this code location is an offline
#: smoke test. Starting an hourly schedule would write one content-addressed copy of
#: a fixed byte literal and 8,760 observations a year about it — accruing cost for a
#: payload that cannot change. It should start when it polls something real.
stone_hourly = ScheduleDefinition(
    job=stone_job,
    cron_schedule="7 * * * *",
    name="stone_hourly",
    description=(
        "STOPPED — never executed. Hourly stone capture, minute 7 to avoid the "
        "top-of-hour thundering herd. Starting it requires setting default_status to "
        "RUNNING here and correcting README.md, ARCHITECTURE.md and the Tiltfile."
    ),
    default_status=DefaultScheduleStatus.STOPPED,
)

defs = Definitions(
    assets=[stone_capture_smoke],
    jobs=[stone_job],
    schedules=[stone_hourly],
)
