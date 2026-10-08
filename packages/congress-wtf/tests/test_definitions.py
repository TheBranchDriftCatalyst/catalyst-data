"""The Dagster code location — and specifically, the schedule that does not run.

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

from congress_wtf.definitions import defs, stone_capture_smoke, stone_hourly, stone_job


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


def test_the_code_location_exposes_exactly_the_scaffold() -> None:
    """One asset, one job, one schedule — and the asset is the offline one.

    Guards the P0 property the whole package is held to: a clean checkout is green
    with no network, no object store, no API key and no running Dagster.
    """
    assert defs.schedules is not None
    assert [schedule.name for schedule in defs.schedules] == ["stone_hourly"]
    assert defs.jobs is not None
    assert [job.name for job in defs.jobs] == [stone_job.name]
    assert stone_capture_smoke.key.to_user_string() == "stone_capture_smoke"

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
