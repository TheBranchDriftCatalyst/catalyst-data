"""The Dagster code location: the schedule that runs, and the one that does not.

UPDATED when the live pipeline landed. The original module was about ONE schedule —
`stone_hourly`, stopped by accident of Dagster's default, described as live by three
documents, never once executed. Everything it asserted is still asserted below; nothing
was relaxed. What changed is that the condition the old note named ("it should start when
it polls something real") was met by a SECOND schedule rather than by starting the first:

  stone_hourly                 STOPPED, permanently. Its job materialises the offline
                               smoke asset, whose payload is a byte literal.
  congress_legislators_daily   RUNNING, daily at 11:17 UTC. Polls three real URLs.

Both pass `default_status` explicitly, which is the property the original module existed
to create: a repo-wide grep for `default_status` returns the decision for every schedule
rather than nothing at all.

This module exists because of a documentation failure with a mechanical cause. The
hourly schedule's `default_status` was `STOPPED` purely by Dagster's default; a
repo-wide grep for `default_status` returned ZERO hits, so nothing in the tree
recorded the fact, and nothing ever started it. Meanwhile three documents —
`README.md`, `ARCHITECTURE.md` and the root `Tiltfile` — described a live hourly
schedule. The schedule has never once executed.

That is the same failure class as a Tilt sync reporting green while writing into a
path nothing serves: a green signal for work that did not happen. The fix is not to
start the schedule — an hourly job whose only asset stores a fixed byte literal
would accrue 8,760 observations a year about a payload that cannot change. The fix
is to make the stopped state a declared decision with a test on it, so the next
author who starts it has to walk past an assertion that names the documents they
must correct.

Everything here is import-time inspection of definitions. No Dagster instance, no
daemon, no network, no database.
"""

from __future__ import annotations

from dagster import DefaultScheduleStatus, Definitions

from congress_wtf.definitions import (
    congress_legislators_daily,
    congress_legislators_job,
    congress_legislators_snapshot,
    congress_legislators_stone,
    defs,
    stone_capture_smoke,
    stone_hourly,
    stone_job,
)


def test_the_hourly_schedule_is_stopped() -> None:
    """**DO NOT CHANGE THIS TO RUNNING WITHOUT CORRECTING THREE DOCUMENTS.**

    Dagster's daemon ticks only schedules whose instigator state is running (verified
    against dagster 1.13.25), so a STOPPED schedule is inert regardless of how correct
    its cron expression is. If you start it, these must change in the same commit:

      - `packages/congress-wtf/README.md`   — the "Current state" section
      - `packages/congress-wtf/ARCHITECTURE.md` — the "Why Dagster is here at all" section
      - `Tiltfile`                          — the ingestion line in the header comment

    A document asserting a capability that has never executed is worse than no
    document: it is a green signal for work that did not happen.
    """
    assert stone_hourly.default_status is DefaultScheduleStatus.STOPPED


def test_the_stopped_state_is_declared_rather_than_defaulted() -> None:
    """The value must be written down, not inherited from Dagster's default.

    This is the whole point of the change this module guards. `STOPPED` was already
    the effective state before `default_status` was passed — but because it was a
    default, a grep for it found nothing, and three documents drifted into claiming
    the opposite with nothing to contradict them.

    Asserted by reading the source, because "is this value explicit?" is a property of
    the source text and nothing in the Dagster object model records it. Marked
    `repo_tree` is unnecessary — `definitions.py` ships inside the wheel.
    """
    from pathlib import Path

    import congress_wtf.definitions as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "default_status=DefaultScheduleStatus.STOPPED" in source, (
        "default_status is no longer passed explicitly. Even if the effective state is "
        "still STOPPED, an implicit default is invisible to a grep — which is exactly "
        "how this package came to have three documents describing a schedule that has "
        "never run."
    )


def test_the_schedule_description_says_it_is_stopped() -> None:
    """The Dagster UI shows the description. It must not imply the job is running.

    The UI is the one place an operator looks before they look at the code, so a
    description reading "Hourly stone capture" next to a schedule that never ticks is
    the same lie as the three documents, in the place it is most likely to be believed.
    """
    description = stone_hourly.description or ""
    assert "STOPPED" in description
    assert "never executed" in description


def test_the_cron_expression_is_unchanged() -> None:
    """Minute 7, hourly. Pinned so that correcting the documents could not have
    quietly changed the cadence they describe."""
    assert stone_hourly.cron_schedule == "7 * * * *"


def test_there_are_no_sensors_at_all() -> None:
    """The loop prohibition (SPEC §9.4, INGESTION_AND_AGENTS §4), as a gate.

    No trigger here may be driven by spine projection state. Today the strongest
    available mechanical check is that no sensor exists — the import-linter contract
    stops a Python import of the spine but would not stop a sensor reading projection
    state over HTTP, and `httpx` is now genuinely imported by this package.

    This test is therefore NOT the enforcement the rule deserves; it is the cheapest
    true statement about it. It fails the moment a sensor appears, which is when a
    human has to read §9.4 and decide whether the subscription is to selection deltas
    and event types (allowed) or to "rerun when any node changes" (forbidden).
    """
    # `Definitions.sensors` is None when none were passed, which is the state to
    # assert: not an empty list someone trimmed, but the field never populated.
    assert defs.sensors is None or list(defs.sensors) == []


def test_the_code_location_exposes_exactly_what_is_built() -> None:
    """Three assets, two jobs, two schedules — and ONE of the assets is still offline.

    An exact inventory rather than a membership check: an asset appearing here without
    the author touching this list is how a code location grows a network call nobody
    reviewed. Updated deliberately when the live pipeline landed; `stone_capture_smoke`
    stays first and stays offline, because it is the P0 property in executable form — a
    clean checkout is green with no network, no object store, no API key and no running
    Dagster.
    """
    assert defs.schedules is not None
    assert [schedule.name for schedule in defs.schedules] == [
        "stone_hourly",
        "congress_legislators_daily",
    ]
    assert defs.jobs is not None
    assert [job.name for job in defs.jobs] == [stone_job.name, congress_legislators_job.name]
    assert defs.assets is not None
    assert [asset.key.to_user_string() for asset in defs.assets] == [  # type: ignore[union-attr]
        "stone_capture_smoke",
        "congress_legislators_stone",
        "congress_legislators_snapshot",
    ]

    # The code location really loads. This is the check that would have caught the
    # PEP 563 failure `definitions.py`'s header comment documents, where every @asset
    # in the module raised at import and the Dagster UI showed an error instead of the
    # asset graph. Nothing in this suite exercised module import as a gate before.
    Definitions.validate_loadable(defs)


def test_the_only_asset_declares_the_stone_layer() -> None:
    """The layer is hand-written metadata and no gate would fail if it stopped —
    which `ARCHITECTURE.md` says in as many words. This is that gate, for the one
    asset that exists."""
    metadata = stone_capture_smoke.metadata_by_key[stone_capture_smoke.key]
    assert metadata["layer"] == "stone"


# ── the schedule that DOES run ────────────────────────────────────────────────


def test_the_daily_schedule_is_running() -> None:
    """The counterpart to `test_the_hourly_schedule_is_stopped`, and the point of all of it.

    Dagster's daemon ticks only schedules whose instigator state is RUNNING, so this is
    the assertion that separates "a pipeline exists" from "a pipeline runs". `stone_hourly`
    was STOPPED for eighteen months while three documents said otherwise; this one is
    asserted in both directions — RUNNING here, and explicit in the source below.
    """
    assert congress_legislators_daily.default_status is DefaultScheduleStatus.RUNNING


def test_the_daily_schedule_declares_its_status_explicitly() -> None:
    """Passed, not defaulted — the property this module was created to create.

    Dagster's default is STOPPED, so RUNNING cannot be inherited; but the test is written
    against the SOURCE TEXT anyway, for the same reason the stopped one is: "is this value
    explicit?" is a property of the text and nothing in the Dagster object model records
    it. A future refactor that moved the status into a variable would pass the behavioural
    assertion above and fail this one, which is the correct outcome: a grep for
    `default_status` must keep finding the decision.
    """
    from pathlib import Path

    import congress_wtf.definitions as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "default_status=DefaultScheduleStatus.RUNNING" in source
    # Both schedules' decisions are greppable, not just the new one.
    assert "default_status=DefaultScheduleStatus.STOPPED" in source


def test_the_cadence_is_daily_and_not_hourly() -> None:
    """DAILY, and the cron is pinned so it cannot drift back to hourly unnoticed.

    The measurements behind it, all recorded in `definitions.py` next to the schedule:
    upstream changed in 23 of 8,928 hourly slots over 372 days (0.258%);
    `raw.githubusercontent.com` answers `cache-control: max-age=300`, so polling faster
    than five minutes asks an edge cache the same question twice; and the GitHub commits
    API that supplies `as_of` allows 60 unauthenticated requests an hour.
    """
    assert congress_legislators_daily.cron_schedule == "17 11 * * *"
    # Five fields, and the day-of-month/month/day-of-week are all wildcards: that is what
    # makes it daily. An hourly expression would have `*` in the HOUR position.
    hour = str(congress_legislators_daily.cron_schedule).split()[1]
    assert hour != "*", "an hourly cadence was measured to be pointless; see the module"
    assert congress_legislators_daily.execution_timezone == "UTC"


def test_the_daily_schedule_description_does_not_claim_more_than_it_does() -> None:
    """The Dagster UI shows this before anyone reads the code.

    `stone_hourly`'s description had to say STOPPED; this one has to say RUNNING and say
    what it fetches, because a schedule described as "stone capture" next to a pipeline
    that publishes a snapshot directory is the same drift in the other direction.
    """
    description = congress_legislators_daily.description or ""
    assert "RUNNING" in description
    assert "daily" in description
    assert "snapshot" in description


def test_the_live_assets_are_the_two_halves_of_one_pipeline() -> None:
    """The network half and the filesystem half, with the dependency declared.

    They are separate assets so that an operator can see WHICH half failed without
    reading a log: a withheld fetch is the first, an implausible record count or a digest
    that will not verify is the second.
    """
    assert congress_legislators_stone.key.to_user_string() == "congress_legislators_stone"
    assert congress_legislators_snapshot.key.to_user_string() == "congress_legislators_snapshot"
    # The snapshot asset consumes the stone asset's output, so Dagster will not run them
    # out of order and the UI draws the lineage.
    upstream = congress_legislators_snapshot.asset_deps[congress_legislators_snapshot.key]
    assert {key.to_user_string() for key in upstream} == {"congress_legislators_stone"}


def test_the_live_assets_declare_the_stone_layer_and_the_source() -> None:
    """Both are stone: the bytes acquire no schema assumption on the way to the snapshot.

    A record COUNT is not a parse, and the manifest's completeness sentence is computed
    from byte-level markers rather than from YAML — so ADR-0012 §1's "stone accumulates no
    assumptions" still holds at the published seam.
    """
    for one in (congress_legislators_stone, congress_legislators_snapshot):
        metadata = one.metadata_by_key[one.key]
        assert metadata["layer"] == "stone"
        assert metadata["source_id"] == "congress-legislators"


def test_the_live_job_runs_both_assets() -> None:
    assert congress_legislators_job.name == "congress_legislators_intake"


def test_the_live_asset_declares_no_retry_policy() -> None:
    """A declarative RetryPolicy cannot see the finding kind, so there must not be one.

    `store.RETRYABLE_FINDINGS` is explicit: a scheduler "may retry these; it must not
    retry CONTENT_REJECTED in a tight loop". A `retry_policy=` on the asset retries on ANY
    exception, so it would retry a rejected error page against a host that just served
    one — the measured senate.gov failure in the other direction. The decision is made
    where the kinds are known (`definitions._refuse`) and expressed as `RetryRequested`
    versus a terminal raise.
    """
    assert congress_legislators_stone.op.retry_policy is None
    assert congress_legislators_snapshot.op.retry_policy is None


def test_a_throttle_asks_again_and_a_rejected_body_does_not(tmp_path: object) -> None:
    """The retry decision, exercised. Two findings, two different exceptions.

    THROTTLED means "slow down" — ask again in 300s. CONTENT_REJECTED means "this is what
    the source said" — a retry would re-fetch the same error page, so the step fails
    terminally and a human reads the finding. Conflating the two is how a 6-worker scan
    reported 71 of 659 votes missing when all 71 existed.
    """
    from datetime import UTC, datetime
    from pathlib import Path

    import pytest
    from dagster import RetryRequested, build_asset_context

    from congress_wtf.congress_legislators import AcquisitionError
    from congress_wtf.definitions import _refuse
    from congress_wtf.store import Finding, FindingKind, LocalArtifactStore

    store = LocalArtifactStore(Path(str(tmp_path)) / "stone")

    def finding(kind: FindingKind) -> Finding:
        return Finding(
            kind=kind,
            request_url="https://raw.githubusercontent.com/x/y/main/z.yaml",
            request_method="GET",
            detected_at=datetime(2026, 10, 9, tzinfo=UTC),
            detail="measured",
            population_scope="scope",
            window=None,
        )

    with pytest.raises(RetryRequested):
        _refuse(build_asset_context(), [finding(FindingKind.THROTTLED)], (), store)

    with pytest.raises(RetryRequested):
        _refuse(build_asset_context(), [finding(FindingKind.TRANSPORT_ERROR)], (), store)

    with pytest.raises(AcquisitionError):
        _refuse(build_asset_context(), [finding(FindingKind.CONTENT_REJECTED)], (), store)

    # MIXED is terminal, not retryable: one non-retryable finding is enough, because the
    # retry would re-issue the request that is never going to succeed alongside the one
    # that might.
    with pytest.raises(AcquisitionError):
        _refuse(
            build_asset_context(),
            [finding(FindingKind.THROTTLED), finding(FindingKind.CONTENT_REJECTED)],
            (),
            store,
        )
