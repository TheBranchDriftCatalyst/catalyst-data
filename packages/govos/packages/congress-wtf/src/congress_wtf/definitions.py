"""Dagster definitions — the ingestion trigger layer (ADR-0013 §4).

TWO CODE PATHS, AND ONLY ONE OF THEM TOUCHES THE NETWORK.

  stone_capture_smoke              offline, a byte literal, no schedule that runs.
                                   It is the P0 property in executable form: a clean
                                   checkout materialises it with no network, no object
                                   store, no API key and no running Dagster.

  congress_legislators_stone       the real thing. Three conditional GETs against
  congress_legislators_snapshot    raw.githubusercontent.com, archived
                                   content-addressed, then published as a snapshot
                                   directory plus an `intake-manifest.json` in exactly
                                   the shape `spine intake` consumes.

THE PIPELINE ENDS AT A DIRECTORY. Nothing here imports, calls, or knows about the
spine — the import-linter `independence` contract makes the first unbuildable, and
ADR-0013 §5 as amended makes the seam a PUBLISHED ARTIFACT that the spine PULLS and
hash-verifies. `spine intake congress-legislators --snapshot <dir>` is a separate act
by a separate operator. See `congress_wtf/congress_legislators.py`.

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
from typing import Any, NoReturn

from dagster import (
    AssetExecutionContext,
    DefaultScheduleStatus,
    Definitions,
    MetadataValue,
    RetryRequested,
    ScheduleDefinition,
    asset,
    define_asset_job,
)

from congress_wtf import __version__
from congress_wtf.congress_legislators import (
    SOURCE_ID,
    SOURCES,
    AcquiredFile,
    AcquisitionError,
    acquire,
    publish,
)
from congress_wtf.fetch import (
    Acquirer,
    FetchResult,
    Outcome,
    ValidatorCache,
    build_client,
    withheld_findings,
)
from congress_wtf.layers import Layer
from congress_wtf.store import (
    RETRYABLE_FINDINGS,
    Finding,
    LocalArtifactStore,
    Observation,
    artifact_ref,
)

# Self-identify so a producer declares its own identity IN CODE rather than relying
# on a deployment manifest — the mechanism upstream uses to avoid the
# unresolvable-producer-segment failure its path_builder records a P0 for.
os.environ.setdefault("DAGSTER_CODE_LOCATION", "congress_wtf")


def _store() -> LocalArtifactStore:
    return LocalArtifactStore(os.environ.get("GOVOS_ARTIFACT_ROOT", ".local/stone"))


def _snapshot_root() -> Path:
    """Where published snapshot directories land.

    A SEPARATE root from the stone store, deliberately. The stone store is append-only
    content-addressed archive; a snapshot directory is a mutable publication whose
    `current` link moves. Putting a moving link inside a content-addressed tree is how
    `cas/` stops being trustworthy by inspection.
    """
    return Path(os.environ.get("GOVOS_SNAPSHOT_ROOT", ".local/snapshots"))


@asset(
    group_name="stone",
    compute_kind="http",
    metadata={"layer": Layer.STONE.value},
    description="Stone-layer capture proof: stores a payload content-addressed and records one observation.",
)
def stone_capture_smoke(context: AssetExecutionContext) -> dict[str, str]:
    """Prove the stone path works without touching the network.

    Deliberately offline so `tilt up` is green on a clean checkout with no API key —
    SPEC §1's no-credentials property. It KEEPS that job now that a live pipeline exists
    beside it: `congress_legislators_stone` makes six real HTTP requests, so it is not
    the thing to point at when asking "does a clean checkout work with no network?".
    This is. The senate.gov nine-bucket sweep the payload names is still unbuilt.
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

#: ADR-0008's cadence for the still-unbuilt senate.gov sweep is roughly nine
#: conditional GETs per hour, which is where this expression came from. That sweep will
#: use If-Modified-Since, NOT If-None-Match — senate.gov serves an ETag and does not
#: honour it. `congress_wtf.fetch` encodes that per host:
#: `HOST_POLICIES["senate.gov"].conditional` is IF_MODIFIED_SINCE.
#:
#: The congress-legislators pipeline below is a DIFFERENT host with a different measured
#: answer (IF_NONE_MATCH, no Last-Modified served at all) and a different cadence, which
#: is why it has its own schedule rather than reusing this one.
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
#: WHY IT STAYS STOPPED — and this is now a PERMANENT answer, not "for now". The job
#: it drives materialises `stone_capture_smoke`, whose payload is an inline byte
#: literal. An hourly tick would write one content-addressed copy of that literal
#: (deduped forever after) and 8,760 observations a year about a payload that cannot
#: change. The earlier note said it "should start when it polls something real" — that
#: condition has now been met by a DIFFERENT schedule, `congress_legislators_daily`
#: below, which polls three real URLs and is RUNNING. This one has nothing real to
#: poll and never will, so it stays stopped and keeps earning its place as the
#: offline P0 proof: a clean checkout materialises its asset with no network, no
#: object store, no API key and no running Dagster.
stone_hourly = ScheduleDefinition(
    job=stone_job,
    cron_schedule="7 * * * *",
    name="stone_hourly",
    description=(
        "STOPPED — never executed, and permanently so. Its job materialises the offline "
        "smoke asset, whose payload is a byte literal: an hourly tick would accrue 8,760 "
        "observations a year about bytes that cannot change. The live poll is "
        "congress_legislators_daily, which is RUNNING."
    ),
    default_status=DefaultScheduleStatus.STOPPED,
)

# ══════════════════════════════════════════════════════════════════════════════
# THE REAL PIPELINE — unitedstates/congress-legislators
#
# Two assets, because the two halves fail for different reasons and an operator
# needs to see WHICH half failed without reading a log:
#
#   congress_legislators_stone      the network half. Fails on a withheld fetch, a
#                                   throttle, a rejected body. Its findings are in the
#                                   finding log before the asset raises.
#   congress_legislators_snapshot   the filesystem half. Fails on an implausible record
#                                   count or a digest that does not verify on
#                                   write-back. Touches no network at all.
#
# The split also means the snapshot step is testable with no network and no Dagster:
# `congress_legislators.publish` takes values, not a context.
# ══════════════════════════════════════════════════════════════════════════════


@asset(
    group_name="congress_legislators",
    compute_kind="http",
    metadata={"layer": Layer.STONE.value, "source_id": SOURCE_ID},
    description=(
        "Conditional GET of the three congress-legislators YAML files into the stone "
        "store, with as_of read from the GitHub commits API. Records an observation per "
        "attempt that returned something and a finding per attempt that did not."
    ),
    # NO `retry_policy=`, DELIBERATELY. See `_refuse` below: a `RetryPolicy` retries a
    # step on ANY exception, which would retry a CONTENT_REJECTED — and
    # `store.RETRYABLE_FINDINGS` is explicit that a scheduler "may retry these; it must
    # not retry CONTENT_REJECTED in a tight loop". A declarative policy cannot see the
    # finding kind, so the decision is made where the kinds are known and expressed as
    # `RetryRequested` versus a plain raise.
)
def congress_legislators_stone(context: AssetExecutionContext) -> list[dict[str, Any]]:
    """Acquire all three files, or raise with the findings that explain why not.

    WHAT IT DOES, IN ORDER, PER FILE:

      1. `GET api.github.com/.../commits?path=<file>&per_page=1` — the publisher's last
         edit to that path, which becomes `as_of`. FIRST, so that a commit landing
         between this call and step 3 makes `as_of` understate the bytes' currency
         rather than overstate it.
      2. `GET raw.githubusercontent.com/.../<file>` with `If-None-Match` when a validator
         is cached. MEASURED: this host serves a strong ETag and honours it, serves no
         `Last-Modified`, and ignores `If-Modified-Since`.
      3. Validate the BODY — minimum size, required structural markers, and the
         `404: Not Found` marker rejected explicitly even though this host returns a real
         404 status, because the policy must never take a status code's word for it.
      4. Store content-addressed. Identical bytes are the SAME artifact; the poll records
         a new observation rather than a second copy.
      5. Count records from the bytes (no YAML parse — stone accumulates no schema
         assumptions) and build the completeness sentence from those counts.

    WHAT IT REFUSES:

      * A withheld fetch raises. The finding is already in `findings/<day>.jsonl`; this
        asset fails so the run is RED rather than green-with-two-of-three-files.
      * A 304 with no cached validator state is withheld, not interpreted. There is no
        prior artifact for "unchanged" to be unchanged from.
      * It never substitutes a date for a failed `as_of` lookup. `as_of` stays null and
        the manifest entry's `notes` says which failure produced the null.
    """
    store = _store()
    validators = ValidatorCache(store.root)
    with build_client() as client:
        acquirer = Acquirer(store, client=client, validators=validators)
        acquired, results = acquire(acquirer, store, sources=SOURCES)

    for result in results:
        if result.observation is not None:
            context.log.info(
                "%s %s -> %s (artifact %s)",
                result.outcome.value.upper(),
                result.observation.request_url,
                result.observation.http_status,
                result.observation.artifact_digest,
            )
        elif result.finding is not None:
            context.log.error(
                "WITHHELD %s [%s] %s",
                result.finding.request_url,
                result.finding.kind.value,
                result.finding.detail,
            )

    findings = withheld_findings(results)
    unchanged = sum(1 for f in acquired if f.outcome is Outcome.UNCHANGED)
    context.add_output_metadata(
        {
            "files_acquired": MetadataValue.int(len(acquired)),
            "files_withheld": MetadataValue.int(len(findings)),
            "unchanged_304s": MetadataValue.int(unchanged),
            "as_of_resolved": MetadataValue.int(sum(1 for f in acquired if f.as_of is not None)),
            "store_root": MetadataValue.path(str(Path(store.root).resolve())),
            "detail": MetadataValue.md(
                "\n".join(
                    f"- `{f.source.source_key}` **{f.outcome.value}** "
                    f"sha256:{f.content_sha256[:12]}… {f.record_count} records, "
                    f"as_of {f.as_of or 'null'}"
                    for f in acquired
                )
                or "_nothing acquired_"
            ),
        }
    )

    if findings:
        _refuse(context, findings, results, store)

    return [f.to_payload() for f in acquired]


def _refuse(
    context: AssetExecutionContext,
    findings: list[Finding],
    results: tuple[FetchResult, ...],
    store: LocalArtifactStore,
) -> NoReturn:
    """Fail the step, and decide whether failing is worth retrying.

    IT ALWAYS RAISES. A partially-acquired sweep that returned normally would show green
    in the Dagster UI and in Tilt, and the downstream asset would then be the thing that
    failed — pointing an operator at the filesystem for a network fault.

    WHICH exception is the interesting part. `store.RETRYABLE_FINDINGS` draws a line that
    a declarative `RetryPolicy` cannot see: TRANSPORT_ERROR and THROTTLED mean "ask again
    later", while CONTENT_REJECTED, HTTP_STATUS, EMPTY_BODY and MISSING_VALIDATOR_STATE
    mean "this is what the source said". Retrying the second class is how a tight loop
    against a host that just answered 403 gets an IP banned — which is the measured
    senate.gov failure, in the other direction.

    So: every finding retryable -> `RetryRequested`, 300s apart (the per-host gate already
    spaces individual requests; this spaces whole attempts). Anything else -> a plain
    raise, which Dagster treats as a terminal step failure, and a human reads the finding.
    """
    summary = "; ".join(f"[{f.kind.value}] {f.request_url} — {f.detail}" for f in findings)
    message = (
        f"{len(findings)} of {len(results)} fetch(es) withheld; no snapshot will be "
        f"published. Findings are recorded in {Path(store.root).resolve()}/findings/: "
        f"{summary}"
    )
    if all(f.kind in RETRYABLE_FINDINGS for f in findings):
        context.log.error("%s — RETRYABLE, asking again in 300s", message)
        raise RetryRequested(max_retries=2, seconds_to_wait=300)
    context.log.error("%s — NOT retryable; a human has to read the finding", message)
    raise AcquisitionError(message, findings=findings)


@asset(
    group_name="congress_legislators",
    compute_kind="filesystem",
    metadata={"layer": Layer.STONE.value, "source_id": SOURCE_ID},
    description=(
        "Publishes the acquired bytes as a snapshot directory plus intake-manifest.json "
        "in exactly the shape `spine intake` consumes. Content-keyed, so an unchanged "
        "poll writes nothing."
    ),
)
def congress_legislators_snapshot(
    context: AssetExecutionContext,
    congress_legislators_stone: list[dict[str, Any]],
) -> dict[str, str]:
    """Write the snapshot directory, or refuse and leave the previous one in place.

    The directory is named by a digest over every `(source_key, content_sha256, as_of)`
    triple, so a day on which nothing upstream changed resolves to the directory that is
    already there: `created` comes back False and not one byte is written. That is the
    dedup property, and it is reported in the asset metadata rather than left to be
    inferred from a timestamp.

    On refusal NOTHING is written and `current` is not moved, so the spine keeps
    consuming the last snapshot that verified. A stale-but-complete snapshot is a state
    an operator can reason about; a partial one is not.
    """
    store = _store()
    files = [
        AcquiredFile.from_payload(payload, sources=SOURCES)
        for payload in congress_legislators_stone
    ]
    published = publish(_snapshot_root(), files, store, expected=SOURCES)

    context.add_output_metadata(
        {
            "snapshot_id": MetadataValue.text(published.snapshot_id),
            "directory": MetadataValue.path(str(published.directory.resolve())),
            "created": MetadataValue.bool(published.created),
            "deduped": MetadataValue.bool(not published.created),
            "current_link": MetadataValue.path(str(published.current)),
            "files": MetadataValue.int(len(files)),
            "spine_command": MetadataValue.text(
                f"uv run spine intake {SOURCE_ID} --snapshot "
                f"{published.directory.resolve()} --dry-run"
            ),
        }
    )
    context.log.info(
        "snapshot %s %s at %s",
        published.snapshot_id,
        "CREATED" if published.created else "already present (deduped, nothing written)",
        published.directory,
    )
    return {"snapshot_id": published.snapshot_id, "directory": str(published.directory)}


congress_legislators_job = define_asset_job(
    "congress_legislators_intake",
    selection=[congress_legislators_stone, congress_legislators_snapshot],
    description=(
        "Fetch the three congress-legislators files and publish a verified snapshot "
        "directory for `spine intake` to pull."
    ),
)

#: ════════════════════════════════════════════════════════════════════════════════
#: THIS SCHEDULE RUNS. DAILY. `default_status` IS PASSED EXPLICITLY.
#: ════════════════════════════════════════════════════════════════════════════════
#:
#: WHY DAILY AND NOT HOURLY — the numbers, not a preference:
#:
#:   * MEASURED upstream change rate: `legislators-current.yaml` changed in **23 of
#:     8,928 hourly slots over 372 days — 0.258%**. An hourly schedule would issue
#:     8,760 conditional GETs a year to observe ~23 changes. 364 daily polls observe
#:     the same changes with a worst-case staleness of one day, against a source whose
#:     own publication latency (a human opening a pull request) is larger than that.
#:   * MEASURED CDN TTL: `raw.githubusercontent.com` answers
#:     `cache-control: max-age=300`, and the measured 304 came back `x-cache: HIT`.
#:     Polling faster than the TTL asks an edge cache the same question twice, so
#:     sub-10-minute polling is physically incapable of seeing a change sooner.
#:   * The GitHub commits API that supplies `as_of` allows **60 unauthenticated
#:     requests per hour per IP**, and a 304 from it still costs one unit (MEASURED:
#:     `x-ratelimit-remaining` 58 -> 57 across a 304). Three paths once a day is 3 of
#:     1,440 daily units, so no token is needed. Hourly would be 72 of 1,440 — still
#:     fine, which is worth saying so the rate limit is not mistaken for the reason.
#:
#: 11:17 UTC: late enough to pick up a full US working day of upstream edits (the
#: commit behind the current `as_of` landed 17:40Z), minute 17 to miss the
#: top-of-hour thundering herd. `execution_timezone` is pinned to UTC so the cadence
#: does not shift twice a year under DST — a schedule that silently moves by an hour
#: is a schedule whose observation timestamps cannot be compared across March.
congress_legislators_daily = ScheduleDefinition(
    job=congress_legislators_job,
    cron_schedule="17 11 * * *",
    name="congress_legislators_daily",
    execution_timezone="UTC",
    description=(
        "RUNNING — daily at 11:17 UTC. Fetches the three congress-legislators files "
        "conditionally and publishes a verified snapshot directory. Daily rather than "
        "hourly because upstream changed in 23 of 8,928 hourly slots over 372 days "
        "(0.258%) and the CDN TTL is 300s."
    ),
    default_status=DefaultScheduleStatus.RUNNING,
)

defs = Definitions(
    assets=[stone_capture_smoke, congress_legislators_stone, congress_legislators_snapshot],
    jobs=[stone_job, congress_legislators_job],
    schedules=[stone_hourly, congress_legislators_daily],
)
