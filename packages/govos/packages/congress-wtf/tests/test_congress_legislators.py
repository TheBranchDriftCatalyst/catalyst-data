"""The live pipeline, end to end, with no network.

WHAT THIS MODULE IS FOR. Before it, `fetch.py` was a measured, well-tested acquirer that
**nothing called**, and the spine ran off a hand-made seed produced by a process that
existed nowhere in code. The gap between "the acquirer works" and "a snapshot the spine
can consume comes out the other end" was the whole defect, and it is what these tests
cover: conditional fetch → content validation → stone store → snapshot directory →
`intake-manifest.json` in exactly the shape `catalyst_spine.infrastructure.intake` reads.

THE MANIFEST SHAPE IS ASSERTED AGAINST A HARD-CODED KEY SET, and that is not laziness.
The import-linter `independence` contract forbids importing `catalyst_spine` from here, so
there is no shared constant to assert against and there never will be — the seam is a
PUBLISHED ARTIFACT (ADR-0013 §5), not a shared type. The duplication is the price of the
contract. `test_the_manifest_declares_exactly_the_keys_spine_intake_requires` is where
that price is paid: if the spine's `REQUIRED_KEYS` ever changes, this test keeps passing
and `spine intake` starts failing — so the test additionally pins the literal list with a
comment naming the file to re-read, which is the best a one-directional contract allows.

Offline by two independent mechanisms: every response is served through
`httpx.MockTransport`, and `tests/conftest.py` patches `socket.socket.connect` to raise.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from congress_wtf.congress_legislators import (
    COMMITS_URL,
    MANIFEST_NAME,
    NOT_FOUND_MARKER,
    PUBLISHER,
    SOURCE_ID,
    SOURCE_KIND,
    SOURCES,
    AcquiredFile,
    AcquisitionError,
    SourceFile,
    acquire,
    last_commit_date,
    manifest_document,
    publish,
    snapshot_id,
)
from congress_wtf.fetch import Acquirer, Outcome, PolitenessGate, ValidatorCache
from congress_wtf.store import LocalArtifactStore, digest_bytes

FIXTURES = Path(__file__).parent / "fixtures"

#: Real byte PREFIXES of the three committed seed files, cut at top-level item
#: boundaries. See PROVENANCE.md — nothing here is synthesised, and the prefix digests
#: are recorded there alongside the full files' digests.
PREFIXES: dict[str, bytes] = {
    "committees-current.yaml": (
        FIXTURES / "congress_legislators_committees_prefix.yaml"
    ).read_bytes(),
    "committee-membership-current.yaml": (
        FIXTURES / "congress_legislators_membership_prefix.yaml"
    ).read_bytes(),
    "legislators-current.yaml": (
        FIXTURES / "congress_legislators_legislators_prefix.yaml"
    ).read_bytes(),
}

#: The real, unedited GitHub commits API response for `committees-current.yaml`.
COMMITS_BODY = (FIXTURES / "github_commits_committees_current.json").read_bytes()
#: Its `commits[0].commit.committer.date`, which is the `as_of` under test.
COMMIT_DATE = "2026-09-02"
COMMIT_SHA = "46b3d1480d8987b31761df9968d67400191e99d7"
#: The weak ETag the endpoint served with it. See PROVENANCE.md.
COMMITS_ETAG = 'W/"bbb121108a61b8c60aa942dbddb8b19f5a0a55ec0fab2cd2bb04e3321e5a6a1f"'
#: A strong ETag of the shape `raw.githubusercontent.com` serves.
RAW_ETAG = '"f5b85eff5b21c463a2f8b59abc935724ecf2f9eac5dabcc4702de31780cc8d22"'

FIXED_NOW = datetime(2026, 10, 9, 11, 17, tzinfo=UTC)

#: EXACTLY the keys `catalyst_spine.infrastructure.intake.snapshot` accepts on a manifest
#: entry: its `REQUIRED_KEYS` + `NULLABLE_KEYS` + the single free-text `notes`. Hard-coded
#: because this package may not import the spine (ADR-0013 §5). RE-READ
#: `packages/catalyst-spine/src/catalyst_spine/infrastructure/intake/snapshot.py` if this
#: ever needs to change — the key set there is CLOSED, so an extra key is a hard intake
#: failure and a missing one is too.
SPINE_ENTRY_KEYS = frozenset(
    {
        "source_key",
        "publisher",
        "name",
        "url",
        "local_path",
        "source_kind",
        "content_sha256",
        "retrieved_at",
        "record_count",
        "population_scope",
        "window",
        "as_of",
        "notes",
    }
)


# ── harness ───────────────────────────────────────────────────────────────────


def _scaled(source: SourceFile) -> SourceFile:
    """The real declaration, with only the SIZE floors lowered to admit a prefix.

    The `require_substrings` and `reject_substrings` of the real policy are kept
    UNCHANGED, so the structural markers are exercised against real bytes. Only
    `min_bytes` and `min_records` move, and they move because a 5KB prefix of a 1MB file
    cannot satisfy a floor whose entire purpose is to reject a 5KB response — which is
    the floors working, not a test problem.
    """
    return replace(
        source,
        content_policy=replace(source.content_policy, min_bytes=1024),
        min_records=1,
    )


SCALED: tuple[SourceFile, ...] = tuple(_scaled(s) for s in SOURCES)

Handler = Callable[[httpx.Request], httpx.Response]


def _router(
    *,
    raw: Callable[[str], httpx.Response] | None = None,
    commits: Callable[[str], httpx.Response] | None = None,
) -> Handler:
    """Route by host: `api.github.com` to `commits`, raw content to `raw`."""

    def _handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path.rsplit("/", 1)[-1]
        if request.url.host == "api.github.com":
            if commits is None:
                raise AssertionError(f"unexpected commits request: {request.url}")
            return commits(request.url.params.get("path", ""))
        if raw is None:
            raise AssertionError(f"unexpected raw request: {request.url}")
        return raw(path)

    return _handle


def _ok_raw(path: str) -> httpx.Response:
    return httpx.Response(200, content=PREFIXES[path], headers={"etag": RAW_ETAG})


def _ok_commits(_path: str) -> httpx.Response:
    """The SAME real capture for all three paths.

    It is the committees response; serving it for the other two makes the three entries
    share one `as_of`, which is a property of the fixture and not a claim about upstream.
    Three separate captures would be three real files and would test nothing more.
    """
    return httpx.Response(
        200,
        content=COMMITS_BODY,
        headers={"etag": COMMITS_ETAG, "content-type": "application/json"},
    )


def _no_commits(_path: str) -> httpx.Response:
    """The endpoint refusing. 403 is what a rate-limited GitHub actually returns."""
    return httpx.Response(
        403,
        content=b'{"message":"API rate limit exceeded for 203.0.113.7."}',
        headers={"content-type": "application/json"},
    )


@pytest.fixture
def store(tmp_path: Path) -> LocalArtifactStore:
    return LocalArtifactStore(tmp_path / "stone")


@pytest.fixture
def snapshot_root(tmp_path: Path) -> Path:
    return tmp_path / "snapshots"


def _acquirer(store: LocalArtifactStore, handler: Handler) -> Acquirer:
    return Acquirer(
        store,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        validators=ValidatorCache(store.root),
        # Zero-interval gate: the politeness delay is tested directly in test_fetch.py
        # and paying it here would make this module sleep for real.
        gate=PolitenessGate(monotonic=lambda: 0.0, sleep=lambda _: None),
        now=lambda: FIXED_NOW,
    )


def _run(
    store: LocalArtifactStore,
    root: Path,
    handler: Handler,
    *,
    sources: tuple[SourceFile, ...] = SCALED,
) -> tuple[tuple[AcquiredFile, ...], Any]:
    acquired, results = acquire(_acquirer(store, handler), store, sources=sources)
    published = publish(root, acquired, store, results=results, expected=sources)
    return acquired, published


def _entries(manifest: Path) -> list[dict[str, Any]]:
    document = json.loads(manifest.read_text(encoding="utf-8"))
    entries: list[dict[str, Any]] = document["snapshots"]
    return entries


def _observations(store: LocalArtifactStore) -> Iterator[dict[str, Any]]:
    for day in store.log_days():
        yield from store.read_log(day)


def _findings(store: LocalArtifactStore) -> Iterator[dict[str, Any]]:
    for day in store.log_days(findings=True):
        yield from store.read_log(day, findings=True)


# ── the declarations themselves ───────────────────────────────────────────────


def test_the_three_urls_are_the_three_the_committed_manifest_names() -> None:
    """Pinned verbatim. A typo here is a 404, and a 404 reads downstream as absence."""
    assert [s.url for s in SOURCES] == [
        "https://raw.githubusercontent.com/unitedstates/congress-legislators/main/committees-current.yaml",
        "https://raw.githubusercontent.com/unitedstates/congress-legislators/main/committee-membership-current.yaml",
        "https://raw.githubusercontent.com/unitedstates/congress-legislators/main/legislators-current.yaml",
    ]


def test_the_source_keys_are_the_ones_the_spine_adapter_requires_by_name() -> None:
    """`congress_legislators.py` in the spine names these three as constants.

    It "requires them by name, not by discovery", so a renamed key here is not a
    degradation — it is an intake failure with a message about a missing key.
    """
    assert [s.source_key for s in SOURCES] == [
        "congress-committees-current",
        "congress-committee-membership-current",
        "congress-legislators-current",
    ]


@pytest.mark.parametrize("source", SOURCES, ids=lambda s: s.source_key)
def test_every_real_policy_marker_is_present_in_the_real_bytes(source: SourceFile) -> None:
    """The structural markers are checked against real bytes, not invented ones.

    A `require_substrings` entry that is not actually in the file would reject every
    genuine response — the worst possible failure for this package, because it manifests
    as a withheld fetch and withholding reads as absence.
    """
    content = PREFIXES[source.local_path]
    for marker in source.content_policy.require_substrings:
        assert marker in content, f"{source.source_key} requires {marker!r}, absent from the file"
    for marker in source.content_policy.reject_substrings:
        assert marker not in content, f"{source.source_key} rejects {marker!r}, present in the file"


@pytest.mark.parametrize("source", SOURCES, ids=lambda s: s.source_key)
def test_every_real_policy_rejects_the_github_404_body(source: SourceFile) -> None:
    """`404: Not Found` is rejected on CONTENT, whatever the status said.

    MEASURED: this host returns a genuine 404 for a missing path, so the marker is
    belt-and-braces here. It is in the policy because a content check that defers to a
    status code is the defect that let `clerk.house.gov`'s HTTP-200 error page through.
    """
    assert NOT_FOUND_MARKER in source.content_policy.reject_substrings
    assert source.content_policy.rejection(b"404: Not Found") is not None


@pytest.mark.parametrize("source", SOURCES, ids=lambda s: s.source_key)
def test_the_size_floor_is_below_the_measured_size_and_above_the_error_body(
    source: SourceFile,
) -> None:
    """A floor above the real file rejects every real response; one below the error body
    accepts it. Both margins are asserted rather than eyeballed."""
    assert source.content_policy.min_bytes < source.measured_bytes
    assert source.content_policy.min_bytes > len(NOT_FOUND_MARKER)
    assert source.min_records > 0


@pytest.mark.repo_tree
def test_the_record_counters_reproduce_the_hand_written_seed_manifest() -> None:
    """The counters, run on the FULL committed files, must agree with the human.

    This is the test that makes byte-level counting trustworthy instead of plausible. The
    seed `intake-manifest.json` was written by hand against those exact bytes and declares
    `record_count` 49 / 3,895 / 539 and population scopes quoting 181 subcommittees, 230
    rosters and "1,340 of 3,895 rows". Every one of those figures is recomputed here from
    the bytes and compared to the committed file.

    Marked `repo_tree`: it reads `docs/grounding/`, which ships in no wheel. The code it
    exercises is covered offline by the fixture tests above; this one is the calibration.
    """
    seed = Path(__file__).resolve().parents[3] / "docs/grounding/authorities/congress-legislators"
    manifest = seed / MANIFEST_NAME
    if not manifest.is_file():  # pragma: no cover - only outside a full checkout
        pytest.skip(f"{manifest} is not present; this test calibrates against the checkout")

    declared = {entry["source_key"]: entry for entry in _entries(manifest)}
    for source in SOURCES:
        content = (seed / source.local_path).read_bytes()
        entry = declared[source.source_key]
        assert digest_bytes(content) == entry["content_sha256"], (
            f"{source.local_path} on disk is not the bytes the seed manifest declares"
        )
        assert source.count_records(content) == entry["record_count"], (
            f"{source.source_key}: counted {source.count_records(content)}, the hand-written "
            f"seed declares {entry['record_count']}"
        )
        assert source.count_records(content) >= source.min_records

    # The population-scope sentences, number for number, against the human's prose.
    committees = (seed / "committees-current.yaml").read_bytes()
    assert SOURCES[0].describe_scope(committees) == (
        "all 49 parent committees published in this file; the 181 nested subcommittees "
        "are present in the bytes and are NOT read by the adapter"
    )
    membership = (seed / "committee-membership-current.yaml").read_bytes()
    assert SOURCES[1].describe_scope(membership) == (
        "all 230 rosters published in this file; the adapter reads only the 49 "
        "four-character parent-committee keys (1,340 of 3,895 rows) and leaves the 181 "
        "subcommittee rosters unread"
    )
    legislators = (seed / "legislators-current.yaml").read_bytes()
    assert SOURCES[2].describe_scope(legislators) == (
        "all 539 current members published in this file; historical members are in the "
        "separate legislators-historical.yaml, which was not retrieved"
    )


# ── the happy path, end to end ────────────────────────────────────────────────


def test_a_full_run_publishes_a_verifiable_snapshot(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    acquired, published = _run(store, snapshot_root, _router(raw=_ok_raw, commits=_ok_commits))

    assert len(acquired) == 3
    assert published.created is True
    assert published.directory.is_dir()

    entries = _entries(published.manifest_path)
    assert [e["source_key"] for e in entries] == [s.source_key for s in SOURCES]
    for entry in entries:
        path = published.directory / str(entry["local_path"])
        # The spine recomputes exactly this and HARD-FAILS on a mismatch. Doing it here
        # means a bad write is caught by this suite rather than by an operator reading an
        # intake traceback.
        assert digest_bytes(path.read_bytes()) == entry["content_sha256"]
        assert entry["publisher"] == PUBLISHER
        assert entry["source_kind"] == SOURCE_KIND


def test_the_manifest_declares_exactly_the_keys_spine_intake_requires(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """Not a subset and not a superset.

    The spine's loader rejects an unknown key ("so a typo is an error rather than a
    silently ignored field") AND an omitted one, including an omitted `as_of`. So the only
    passing shape is equality, and that is what is asserted.
    """
    _, published = _run(store, snapshot_root, _router(raw=_ok_raw, commits=_ok_commits))
    for entry in _entries(published.manifest_path):
        assert set(entry) == SPINE_ENTRY_KEYS, f"{entry['source_key']} key set drifted"


def test_as_of_is_present_and_null_is_a_value_not_an_omission(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """`"as_of": null` must be a literal null, never a missing key.

    The spine's `NULLABLE_KEYS` comment is explicit about why: `null` says the author
    looked and the source publishes no such value, an absent key says nobody asked, and
    intake refuses the second.
    """
    _, published = _run(store, snapshot_root, _router(raw=_ok_raw, commits=_no_commits))
    raw = json.loads(published.manifest_path.read_text(encoding="utf-8"))
    for entry in raw["snapshots"]:
        assert "as_of" in entry
        assert entry["as_of"] is None


def test_as_of_comes_from_the_publishers_last_commit_to_that_path(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """The fix for `observed_on` falling back to OUR retrieval date.

    SPEC §5.1's error is dating a claim to when we looked. The committer date of the last
    commit touching the path is the publisher's own statement, and the manifest's `notes`
    has to say which commit it came from — a date with no provenance is not better than a
    null, it is a null someone will trust.
    """
    _, published = _run(store, snapshot_root, _router(raw=_ok_raw, commits=_ok_commits))
    for entry in _entries(published.manifest_path):
        assert entry["as_of"] == COMMIT_DATE
        assert COMMIT_SHA in str(entry["notes"])
        assert "committer date" in str(entry["notes"])
        # And it is NOT our retrieval date, which is the whole point.
        assert entry["as_of"] != FIXED_NOW.date().isoformat()
        assert str(entry["retrieved_at"]).startswith("2026-10-09T11:17")


def test_the_commits_response_is_archived_so_as_of_is_backed_by_bytes(
    store: LocalArtifactStore,
) -> None:
    """`as_of` cites an artifact. Someone can re-read the response it came from."""
    commit = last_commit_date(
        _acquirer(store, _router(raw=_ok_raw, commits=_ok_commits)),
        store,
        path="committees-current.yaml",
    )
    assert commit.value is not None
    assert commit.commit_sha == COMMIT_SHA
    assert store.exists(digest_bytes(COMMITS_BODY))
    assert digest_bytes(COMMITS_BODY) in commit.note


def test_the_commits_url_asks_for_one_commit_filtered_to_a_path() -> None:
    """`per_page=1` is load-bearing: without it this is a 30-commit, ~100KB history."""
    url = COMMITS_URL.format(path="committees-current.yaml")
    assert "per_page=1" in url
    assert "path=committees-current.yaml" in url


# ── every attempt is recorded ─────────────────────────────────────────────────


def test_every_attempt_is_recorded_including_the_ones_that_withheld(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """Six requests go out — three commit lookups and three content fetches — and every
    one leaves a record, in `observations/` if it returned something and in `findings/` if
    it did not. Nothing is dropped and nothing lands in the wrong log.

    The split is the store's own invariant: a consumer that reads `observations/` and
    knows nothing about findings must still be unable to read a failure as a successful
    poll. So "the observation log records every attempt" is deliberately NOT true here —
    the LOG PAIR does, and a withheld attempt is in the other half of it.
    """
    _run(store, snapshot_root, _router(raw=_ok_raw, commits=_no_commits))

    observations = list(_observations(store))
    findings = list(_findings(store))
    assert len(observations) == 3, "the three content fetches each returned bytes"
    assert len(findings) == 3, "the three commit lookups were each refused with a 403"
    assert {f["kind"] for f in findings} == {"throttled"}
    assert all(f["effect"] == "withheld" for f in findings)
    # A finding carries no artifact reference, by construction. That absence is the
    # mechanical difference a reader keys on.
    assert all("artifact_digest" not in f for f in findings)
    assert {o["request"]["url"] for o in observations} == {s.url for s in SOURCES}


def test_a_withheld_content_fetch_publishes_nothing_at_all(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """One file missing is not two thirds of a snapshot.

    A 200 carrying the `404: Not Found` body — the case a status-code check gets wrong.
    """

    def raw(path: str) -> httpx.Response:
        if path == "legislators-current.yaml":
            return httpx.Response(200, content=b"404: Not Found")
        return _ok_raw(path)

    acquirer = _acquirer(store, _router(raw=raw, commits=_ok_commits))
    acquired, results = acquire(acquirer, store, sources=SCALED)

    assert len(acquired) == 2
    with pytest.raises(AcquisitionError, match="withheld"):
        publish(snapshot_root, acquired, store, results=results, expected=SCALED)

    assert not (snapshot_root / SOURCE_ID).exists(), (
        "nothing may be written when the scan is incomplete"
    )
    kinds = {f["kind"] for f in _findings(store)}
    assert kinds == {"content_rejected"}


def test_a_refusal_leaves_the_previously_published_snapshot_intact(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """The spine keeps consuming the last snapshot that verified.

    A stale-but-complete snapshot is a state an operator can reason about. A partial one,
    or a `current` link pointing at a directory that is missing a file, is not.
    """
    _, first = _run(store, snapshot_root, _router(raw=_ok_raw, commits=_ok_commits))

    def raw(path: str) -> httpx.Response:
        return httpx.Response(503) if path == "committees-current.yaml" else _ok_raw(path)

    acquirer = _acquirer(store, _router(raw=raw, commits=_ok_commits))
    acquired, results = acquire(acquirer, store, sources=SCALED)
    with pytest.raises(AcquisitionError):
        publish(snapshot_root, acquired, store, results=results, expected=SCALED)

    current = snapshot_root / SOURCE_ID / "current"
    assert current.resolve() == first.directory.resolve()
    assert first.manifest_path.is_file()


def test_a_503_is_a_throttle_and_not_an_absence(store: LocalArtifactStore) -> None:
    """ "Slow down" must never be recorded as "this file does not exist"."""
    acquirer = _acquirer(store, _router(raw=lambda _p: httpx.Response(503), commits=_ok_commits))
    acquired, results = acquire(acquirer, store, sources=SCALED)
    assert acquired == ()
    assert {f["kind"] for f in _findings(store)} == {"throttled"}
    assert all(f["retryable"] is True for f in _findings(store))


def test_an_implausible_record_count_refuses_to_publish(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """A file that validates as bytes but counts as four committees stops the pipeline.

    Handing the spine that file would propose 45 abolished committees. Refusing is the
    only direction that cannot invent absence.
    """
    acquired, results = acquire(
        _acquirer(store, _router(raw=_ok_raw, commits=_ok_commits)),
        store,
        sources=SCALED,
    )
    strict = tuple(replace(s, min_records=10_000) for s in SCALED)
    restated = tuple(
        replace(f, source=next(s for s in strict if s.source_key == f.source.source_key))
        for f in acquired
    )

    with pytest.raises(AcquisitionError, match="implausible"):
        publish(snapshot_root, restated, store, results=results, expected=strict)
    assert not (snapshot_root / SOURCE_ID).exists()


def test_publishing_without_every_expected_key_is_refused(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """The adapter requires all three keys by name, so two is not a snapshot."""
    acquired, results = acquire(
        _acquirer(store, _router(raw=_ok_raw, commits=_ok_commits)),
        store,
        sources=SCALED,
    )
    with pytest.raises(AcquisitionError, match="would omit"):
        publish(snapshot_root, acquired[:2], store, results=results, expected=SCALED)


# ── dedup ─────────────────────────────────────────────────────────────────────


def test_a_second_run_against_unchanged_bytes_writes_no_new_artifact(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """The measured 0.258% change rate is why this matters.

    Second poll: the ETag is cached, the host answers 304, and the result must be one more
    observation per URL against the SAME artifact — no second copy of 1.4MB, no second
    snapshot directory, and no `eco://` ref minted for a zero-byte body.
    """
    _, first = _run(store, snapshot_root, _router(raw=_ok_raw, commits=_ok_commits))
    artifacts_after_first = sorted(
        p.name for p in (Path(store.root) / "cas").rglob("*") if p.is_file()
    )
    observations_after_first = len(list(_observations(store)))

    def raw(path: str) -> httpx.Response:
        return httpx.Response(304, headers={"etag": RAW_ETAG})

    def commits(_path: str) -> httpx.Response:
        return httpx.Response(304, headers={"etag": COMMITS_ETAG})

    acquired, second = _run(store, snapshot_root, _router(raw=raw, commits=commits))

    assert [f.outcome for f in acquired] == [Outcome.UNCHANGED] * 3
    assert second.created is False, "an unchanged poll must write no new snapshot"
    assert second.snapshot_id == first.snapshot_id
    assert (
        sorted(p.name for p in (Path(store.root) / "cas").rglob("*") if p.is_file())
        == artifacts_after_first
    ), "a 304 must not create an artifact"
    # Six more observations: three 304s on the commits API, three on the content.
    assert len(list(_observations(store))) == observations_after_first + 6
    assert not list(_findings(store))
    # `current` is a symlink that also answers is_dir(), so real directories only.
    assert [
        d.name for d in (snapshot_root / SOURCE_ID).iterdir() if d.is_dir() and not d.is_symlink()
    ] == [first.snapshot_id]


def test_a_304_on_the_commits_api_still_yields_an_as_of(store: LocalArtifactStore) -> None:
    """Read the PRIOR artifact. Otherwise `as_of` is unknown exactly when it is knowable.

    A conditional hit returns no body, so a naive implementation loses `as_of` for every
    file that has not changed — the common case. The content-addressed store is what makes
    the 304 usable rather than merely recorded.
    """
    acquirer = _acquirer(store, _router(commits=_ok_commits))
    first = last_commit_date(acquirer, store, path="committees-current.yaml")
    assert first.value is not None

    unchanged = _acquirer(
        store, _router(commits=lambda _p: httpx.Response(304, headers={"etag": COMMITS_ETAG}))
    )
    # Same ValidatorCache root, so the cached etag and prior digest are both present.
    second = last_commit_date(unchanged, store, path="committees-current.yaml")
    assert second.value == first.value
    assert second.commit_sha == COMMIT_SHA


def test_a_changed_as_of_over_identical_bytes_mints_a_new_snapshot(
    store: LocalArtifactStore,
) -> None:
    """The snapshot id covers `as_of`, not just the digests.

    A commit that edits a file and reverts it leaves identical bytes with a later commit
    date. The manifest that would be written is a DIFFERENT declaration, so it gets a
    different directory rather than silently keeping the old date.
    """
    base = AcquiredFile(
        source=SOURCES[0],
        content_sha256=digest_bytes(PREFIXES["committees-current.yaml"]),
        retrieved_at=FIXED_NOW,
        record_count=3,
        population_scope="scope",
        as_of=None,
        as_of_note="note",
        outcome=Outcome.STORED,
    )
    from datetime import date

    assert snapshot_id([base]) != snapshot_id([replace(base, as_of=date(2026, 9, 2))])
    # But the retrieval time is NOT part of it: re-confirming the same bytes must not
    # mint a directory a day.
    later = replace(base, retrieved_at=datetime(2027, 1, 1, tzinfo=UTC))
    assert snapshot_id([base]) == snapshot_id([later])


# ── as_of is never invented ───────────────────────────────────────────────────


def test_a_withheld_commit_lookup_leaves_as_of_null_and_says_why(
    store: LocalArtifactStore,
) -> None:
    """A null with a reason. "We could not read the date it publishes" is a different
    statement from "it publishes no date", and the note is where the difference lives."""
    commit = last_commit_date(
        _acquirer(store, _router(commits=_no_commits)), store, path="committees-current.yaml"
    )
    assert commit.value is None
    assert "throttled" in commit.note
    assert "NOT the same statement" in commit.note
    assert list(_findings(store)), "the refusal is in the finding log, not merely in a note"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        # An object rather than an array — what the endpoint returns for a bad path.
        (b'{"commit":1,"committer":2,"sha":3}', "non-empty JSON array"),
        # An array whose first element is not an object.
        (b'["commit","committer","sha"]', "not an object"),
        (b'[{"sha":"a","commit":{"committer":{"name":"x"}}}]', "absent or not a string"),
        (b'[{"sha":"a","commit":{"committer":{"date":"not-a-date"}}}]', "not an ISO-8601 instant"),
        (b'[{"sha":"a","commit":{"committer":{"date":"2026-09-02T17:40:14"}}}]', "no time zone"),
    ],
)
def test_a_commits_response_it_cannot_read_never_becomes_a_guessed_date(
    store: LocalArtifactStore, body: bytes, expected: str
) -> None:
    """Five malformed shapes, five nulls, zero invented dates.

    Every body here carries the `"commit"`, `"committer"` and `"sha"` markers the content
    policy requires, so it reaches the parser — which is the point: these exercise the
    PARSE refusals, not the content policy. A body missing a marker never gets this far
    (see the test below) and is never stored either.

    Including a NAIVE instant: localising it would make the date depend on where the
    pipeline ran, which is the same ambiguity the spine refuses `retrieved_at` for.
    """
    commit = last_commit_date(
        _acquirer(
            store,
            _router(
                commits=lambda _p: httpx.Response(
                    200,
                    content=body,
                    headers={"content-type": "application/json"},
                )
            ),
        ),
        store,
        path="committees-current.yaml",
    )
    assert commit.value is None
    assert expected in commit.note


def test_an_empty_commits_array_is_rejected_by_the_content_policy(
    store: LocalArtifactStore,
) -> None:
    """`[]` carries none of the required markers, so it never reaches the parser.

    Worth its own test because `[]` is the response for a path that exists in no commit,
    and it is the one malformed shape that is REJECTED rather than parsed-and-refused.
    Either way `as_of` is null; this pins which mechanism catches it, so a future author
    loosening `GITHUB_COMMITS` learns that the parser must then handle the empty array.
    """
    commit = last_commit_date(
        _acquirer(store, _router(commits=lambda _p: httpx.Response(200, content=b"[]"))),
        store,
        path="committees-current.yaml",
    )
    assert commit.value is None
    assert "content_rejected" in commit.note


def test_a_commits_response_missing_its_markers_is_withheld_before_it_is_parsed(
    store: LocalArtifactStore,
) -> None:
    """The content policy runs first, so a wrong-document response never reaches the
    parser — and crucially is never STORED, because validation precedes `put`."""
    commit = last_commit_date(
        _acquirer(
            store,
            _router(commits=lambda _p: httpx.Response(200, content=b'{"sha":"a","no":"commit"}')),
        ),
        store,
        path="committees-current.yaml",
    )
    assert commit.value is None
    assert "content_rejected" in commit.note
    assert not list((Path(store.root) / "cas").rglob("*.json")), "the rejected body was not stored"


# ── the manifest's own contents ───────────────────────────────────────────────


def test_the_manifest_window_is_an_explicit_statement_not_a_default() -> None:
    """ADR-0008 §6 wants an explicit (scope, window) pair, never a boolean or a blank."""
    acquired = AcquiredFile(
        source=SOURCES[0],
        content_sha256=digest_bytes(b"x"),
        retrieved_at=FIXED_NOW,
        record_count=1,
        population_scope="scope",
        as_of=None,
        as_of_note="note",
        outcome=Outcome.STORED,
    )
    entry = manifest_document([acquired])["snapshots"][0]
    assert "no coverage window" in entry["window"]
    assert entry["population_scope"] == "scope"
    assert entry["retrieved_at"] == "2026-10-09T11:17:00Z"


def test_the_payload_round_trip_resolves_the_declaration_by_key() -> None:
    """The two Dagster assets exchange scalars, so a `SourceFile` is re-resolved by key.

    By key and never by position: a payload written before a change to `SOURCES` must fail
    loudly rather than pair one file's bytes with another file's policy and floors.
    """
    original = AcquiredFile(
        source=SOURCES[1],
        content_sha256=digest_bytes(b"y"),
        retrieved_at=FIXED_NOW,
        record_count=7,
        population_scope="scope",
        as_of=None,
        as_of_note="note",
        outcome=Outcome.UNCHANGED,
    )
    assert AcquiredFile.from_payload(original.to_payload(), sources=SOURCES) == original

    with pytest.raises(AcquisitionError, match="not in SOURCES"):
        AcquiredFile.from_payload({**original.to_payload(), "source_key": "nope"}, sources=SOURCES)


def test_the_current_link_is_repointed_atomically(
    store: LocalArtifactStore, snapshot_root: Path
) -> None:
    """`current` must resolve to a complete snapshot at every instant.

    Asserted as the property that it exists and resolves to the directory holding a
    verifiable manifest — the atomicity itself is `os.replace`, which is the one call that
    guarantees a reader sees the old link or the new one and never neither.
    """
    _, published = _run(store, snapshot_root, _router(raw=_ok_raw, commits=_ok_commits))
    current = snapshot_root / SOURCE_ID / "current"
    assert current.exists()
    assert current.resolve() == published.directory.resolve()
    assert (current / MANIFEST_NAME).is_file()
    assert not list((snapshot_root / SOURCE_ID).glob(".staging-*")), "staging was cleaned up"


def test_snapshot_id_over_no_files_is_refused() -> None:
    """A content address over nothing addresses nothing — the same defect class as minting
    a ref over zero bytes."""
    with pytest.raises(ValueError, match="addresses nothing"):
        snapshot_id([])
