"""The acquirer — ADR-0008, ADR-0013 §2, and the four measured failures in
`src/congress_wtf/fetch.py`'s docstring.

**NO NETWORK.** Every test here drives a real `httpx.Client` over an
`httpx.MockTransport`, so the request construction, header handling and response
parsing are httpx's real code paths while nothing leaves the process. The bodies are
real captured bytes — see `tests/fixtures/PROVENANCE.md`, which also labels the two
responses that are necessarily synthetic (a 403 and a connection error) and says why.

The test that earns its place is `test_a_200_carrying_an_error_page_is_withheld`. It
uses the actual 65 bytes `clerk.house.gov` serves for a roll call that does not
exist, and that response is **HTTP 200**, **`content-type: application/xml`**, and
**well-formed XML**. Three independent signals a reasonable acquirer would trust all
say "success". Only inspecting the body for the document's root element says
otherwise, which is why `ContentPolicy.require_substrings` exists and why status
codes are never consulted for validity anywhere in `fetch.py`.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ElementTree
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from congress_wtf.fetch import (
    HOUSE_ROLLCALL_VOTE,
    PERMISSIVE,
    RECORDED_HEADERS,
    USER_AGENT,
    Acquirer,
    ConditionalMode,
    ContentPolicy,
    FetchResult,
    HostPolicy,
    Outcome,
    PolitenessGate,
    ValidatorCache,
    permitted_workers,
    policy_for,
    scan_is_complete,
    withheld_findings,
)
from congress_wtf.store import (
    EMPTY_SHA256,
    FindingKind,
    LocalArtifactStore,
    Observation,
    digest_bytes,
)

FIXTURES = Path(__file__).parent / "fixtures"

#: The real 65-byte HTTP 200 error page. See PROVENANCE.md.
ERROR_PAGE = (FIXTURES / "clerk_house_roll700_error_200.xml").read_bytes()
#: A real 94,390-byte House roll-call vote document.
REAL_VOTE = (FIXTURES / "clerk_house_roll023_success_200.xml").read_bytes()

ERROR_URL = "https://clerk.house.gov/evs/2025/roll700.xml"
VOTE_URL = "https://clerk.house.gov/evs/2025/roll023.xml"
GITHUB_URL = (
    "https://raw.githubusercontent.com/unitedstates/congress-legislators/main/"
    "legislators-current.yaml"
)

#: Captured response headers, minus the ~3.2KB of CSP (see the fixture sidecars).
ERROR_HEADERS = {"content-type": "application/xml; charset=UTF-8", "content-length": "65"}
VOTE_HEADERS = {"content-type": "application/xml; charset=UTF-8", "content-length": "94390"}
#: The real ETag from the captured 304. See `raw_githubusercontent_304.headers.json`.
GITHUB_ETAG = '"313a16b1dd1d07726f37fda6d1e0c5b10b69e4e5513e929bb60f255521a34ee6"'

FIXED_NOW = datetime(2026, 10, 8, 22, 39, tzinfo=UTC)
SCOPE = "house_rollcall_votes_2025"


# ── harness ───────────────────────────────────────────────────────────────────


class Recorder:
    """Captures the requests the acquirer actually issued.

    Needed because the conditional-request tests are about what was SENT, and the
    only honest way to check that is to look at the request objects httpx built.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []


def _client(
    handler: object, recorder: Recorder | None = None, *, follow_redirects: bool = True
) -> httpx.Client:
    def _wrapped(request: httpx.Request) -> httpx.Response:
        if recorder is not None:
            recorder.requests.append(request)
        return handler(request)  # type: ignore[operator]

    return httpx.Client(transport=httpx.MockTransport(_wrapped), follow_redirects=follow_redirects)


def _responder(status: int, body: bytes = b"", headers: dict[str, str] | None = None) -> object:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body, headers=headers or {})

    return _handler


@pytest.fixture
def store(tmp_path: Path) -> LocalArtifactStore:
    return LocalArtifactStore(tmp_path / "stone")


def _acquirer(
    store: LocalArtifactStore,
    handler: object,
    *,
    recorder: Recorder | None = None,
    gate: PolitenessGate | None = None,
) -> Acquirer:
    return Acquirer(
        store,
        client=_client(handler, recorder),
        validators=ValidatorCache(store.root),
        # A zero-interval gate so the behavioural tests do not pay the politeness
        # delay. The delay itself is tested directly, on PolitenessGate.
        gate=gate
        if gate is not None
        else PolitenessGate(monotonic=lambda: 0.0, sleep=lambda _: None),
        now=lambda: FIXED_NOW,
    )


def _observations(store: LocalArtifactStore) -> list[dict[str, object]]:
    return [r for day in store.log_days() for r in store.read_log(day)]


def _findings(store: LocalArtifactStore) -> list[dict[str, object]]:
    return [r for day in store.log_days(findings=True) for r in store.read_log(day, findings=True)]


def _artifact_files(store: LocalArtifactStore) -> list[Path]:
    cas = Path(store.root) / "cas"
    return [p for p in cas.rglob("*") if p.is_file()] if cas.exists() else []


def _assert_nothing_stored_at_the_empty_digest(store: LocalArtifactStore) -> None:
    """The store holds no artifact at the sha256 of zero bytes.

    Checked on the filesystem rather than through `exists()`, because `exists()`
    REFUSES the question: addressing the empty digest at all is a bug, so
    `cas_key` raises instead of answering. Both halves are asserted — the guard
    fires, and there is genuinely no file.
    """
    with pytest.raises(ValueError, match="zero bytes"):
        store.exists(EMPTY_SHA256)
    fanout = Path(store.root) / "cas" / "sha256" / EMPTY_SHA256[:2] / EMPTY_SHA256[2:4]
    assert not list(fanout.glob(f"{EMPTY_SHA256}*"))


# ── the fixture is what the audit says it is ──────────────────────────────────


def test_the_error_page_fixture_defeats_every_signal_except_the_body() -> None:
    """Pin why content validation is the only thing that works here.

    If any of these four assertions ever stops holding, the error-page test below
    stops demonstrating the problem it was written for, and nobody would notice.
    """
    assert len(ERROR_PAGE) == 65
    assert ERROR_PAGE == b'<xml>Error sanitizing file "roll700.xml". Please try again.</xml>'

    # It is WELL-FORMED XML. A parse-based validator accepts it.
    root = ElementTree.fromstring(ERROR_PAGE.decode("utf-8"))
    assert root.tag == "xml"

    # And the real document is the same content type from the same host, so content
    # type cannot separate them either.
    assert ERROR_HEADERS["content-type"] == VOTE_HEADERS["content-type"]

    # The only difference a machine can use.
    assert b"<rollcall-vote" not in ERROR_PAGE
    assert b"<rollcall-vote" in REAL_VOTE


# ── a 200 carrying an error page ──────────────────────────────────────────────


def test_a_200_carrying_an_error_page_is_withheld(store: LocalArtifactStore) -> None:
    """HTTP 200 + 65 bytes of error text must produce a finding and NOTHING else.

    The four things that must not happen, each asserted: no observation, no stored
    artifact, no minted ref, and no `eco://` anywhere in what was written.
    """
    acquirer = _acquirer(store, _responder(200, ERROR_PAGE, ERROR_HEADERS))
    result = acquirer.fetch(ERROR_URL, population_scope=SCOPE, content_policy=HOUSE_ROLLCALL_VOTE)

    assert result.outcome is Outcome.WITHHELD
    assert result.withheld
    assert result.observation is None
    assert result.minted_ref is None

    assert result.finding is not None
    assert result.finding.kind is FindingKind.CONTENT_REJECTED
    assert result.finding.http_status == 200, "the status really was 200"

    assert _observations(store) == [], "a failure must not appear in the observation log"
    assert _artifact_files(store) == [], "the error page must never reach the store"
    assert not store.exists(digest_bytes(ERROR_PAGE))

    findings = _findings(store)
    assert len(findings) == 1
    assert "eco://" not in json.dumps(findings)


def test_the_finding_for_an_error_page_records_the_bytes_that_arrived(
    store: LocalArtifactStore,
) -> None:
    """An operator must be able to recognise the failure a week later.

    `body_excerpt` holding the literal error text is the difference between "the
    fetch was rejected" and "the source said the file could not be sanitised".
    """
    acquirer = _acquirer(store, _responder(200, ERROR_PAGE, ERROR_HEADERS))
    result = acquirer.fetch(ERROR_URL, population_scope=SCOPE, content_policy=HOUSE_ROLLCALL_VOTE)

    assert result.finding is not None
    assert result.finding.body_bytes == 65
    assert result.finding.body_excerpt is not None
    assert "Error sanitizing file" in result.finding.body_excerpt

    (record,) = _findings(store)
    assert record["effect"] == "withheld"
    assert record["retryable"] is False, (
        "a server-side error page is not a throttle; retrying it in a tight loop is "
        "the wrong response"
    )
    assert "roll700.xml" in str(record["detail"]) or "roll700.xml" in str(
        record["response"]["body_excerpt"]  # type: ignore[index]
    )


def test_a_short_body_is_rejected_even_without_the_known_error_marker(
    store: LocalArtifactStore,
) -> None:
    """`min_bytes` is an independent guard, not decoration.

    A future error page with different wording would slip past
    `reject_substrings`. Two of the three checks have to fail open for a 65-byte
    response to be accepted as a 94KB roll call.
    """
    policy = ContentPolicy(min_bytes=1024, require_substrings=(b"<rollcall-vote",))
    acquirer = _acquirer(
        store, _responder(200, b"<xml>Some new error wording.</xml>", ERROR_HEADERS)
    )
    result = acquirer.fetch(ERROR_URL, population_scope=SCOPE, content_policy=policy)

    assert result.outcome is Outcome.WITHHELD
    assert result.finding is not None
    assert result.finding.kind is FindingKind.CONTENT_REJECTED
    assert "below the 1024-byte minimum" in result.finding.detail


# ── a genuine success ─────────────────────────────────────────────────────────


def test_a_genuine_success_stores_the_artifact_and_mints_one_ref(
    store: LocalArtifactStore,
) -> None:
    """The real 94KB roll-call document: stored, observed, ref minted, once each."""
    acquirer = _acquirer(store, _responder(200, REAL_VOTE, VOTE_HEADERS))
    result = acquirer.fetch(VOTE_URL, population_scope=SCOPE, content_policy=HOUSE_ROLLCALL_VOTE)

    assert result.outcome is Outcome.STORED
    assert not result.withheld
    assert result.finding is None

    digest = digest_bytes(REAL_VOTE)
    assert result.minted_ref == f"eco://sha256/{digest}"
    assert store.exists(digest)
    assert store.get(digest) == REAL_VOTE, "the stored bytes round-trip and verify"

    assert _findings(store) == [], "a success must not file a finding"
    (record,) = _observations(store)
    assert record["record_type"] == "observation"
    assert record["artifact_digest"] == digest
    assert record["artifact_ref"] == result.minted_ref
    assert record["response"]["http_status"] == 200  # type: ignore[index]
    assert record["completeness"]["population_scope"] == SCOPE  # type: ignore[index]


def test_a_success_records_only_the_filtered_response_headers(
    store: LocalArtifactStore,
) -> None:
    """The CSP filter, asserted on the real header that motivated it.

    MEASURED: `clerk.house.gov` sends `content-security-policy` and
    `x-content-security-policy` at ~1.6KB each on every response. Recording
    `response.headers` wholesale would put ~3.4KB of someone else's CSP into every
    line of the file whose durability this package just spent a fix on.
    """
    csp = "default-src * blob:; " + "script-src 'self' *.googletagmanager.com; " * 40
    assert len(csp) > 1500, "the fixture must be realistically large to be a real guard"

    acquirer = _acquirer(
        store,
        _responder(200, REAL_VOTE, {**VOTE_HEADERS, "content-security-policy": csp}),
    )
    result = acquirer.fetch(VOTE_URL, population_scope=SCOPE, content_policy=HOUSE_ROLLCALL_VOTE)

    assert result.observation is not None
    assert "content-security-policy" not in result.observation.response_headers
    assert set(result.observation.response_headers) <= set(RECORDED_HEADERS)
    assert result.observation.response_headers["content-type"] == VOTE_HEADERS["content-type"]

    line = store.observation_log_path("2026-10-08").read_text(encoding="utf-8")
    assert "googletagmanager" not in line
    assert len(line) < 2048, f"one observation line grew to {len(line)} bytes"


def test_a_success_caches_the_validators_for_the_next_poll(
    store: LocalArtifactStore,
) -> None:
    acquirer = _acquirer(
        store,
        _responder(
            200,
            REAL_VOTE,
            {**VOTE_HEADERS, "etag": GITHUB_ETAG, "last-modified": "Wed, 07 Oct 2026 10:00:00 GMT"},
        ),
    )
    acquirer.fetch(GITHUB_URL, population_scope=SCOPE)

    cached = ValidatorCache(store.root).get(GITHUB_URL)
    assert cached is not None
    assert cached.etag == GITHUB_ETAG
    assert cached.last_modified == "Wed, 07 Oct 2026 10:00:00 GMT"
    assert cached.artifact_digest == digest_bytes(REAL_VOTE)


def test_the_request_identifies_this_client(store: LocalArtifactStore) -> None:
    """An anonymous scraper is the one that gets blanket-banned."""
    recorder = Recorder()
    acquirer = _acquirer(store, _responder(200, REAL_VOTE, VOTE_HEADERS), recorder=recorder)
    acquirer.fetch(VOTE_URL, population_scope=SCOPE, content_policy=HOUSE_ROLLCALL_VOTE)

    (request,) = recorder.requests
    assert request.headers["user-agent"] == USER_AGENT
    assert "congress-wtf" in USER_AGENT


# ── 304 ───────────────────────────────────────────────────────────────────────


def test_a_304_records_an_observation_against_the_prior_artifact(
    store: LocalArtifactStore,
) -> None:
    """Two polls: a 200 that stores, then a 304 that confirms.

    ONE artifact, TWO observations — rule 1's whole point, and the mechanism that
    makes "unchanged for six weeks" a recorded fact rather than six weeks of silence.
    """
    digest = digest_bytes(REAL_VOTE)
    responses = iter(
        [
            httpx.Response(200, content=REAL_VOTE, headers={**VOTE_HEADERS, "etag": GITHUB_ETAG}),
            httpx.Response(304, headers={"etag": GITHUB_ETAG}),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return next(responses)

    acquirer = _acquirer(store, handler)
    first = acquirer.fetch(GITHUB_URL, population_scope=SCOPE)
    second = acquirer.fetch(GITHUB_URL, population_scope=SCOPE)

    assert first.outcome is Outcome.STORED
    assert second.outcome is Outcome.UNCHANGED
    assert second.finding is None
    assert _findings(store) == [], "an unchanged document is not a failure"

    assert len(_artifact_files(store)) == 1, "a 304 must not create a second artifact"
    observations = _observations(store)
    assert len(observations) == 2
    assert {o["response"]["http_status"] for o in observations} == {200, 304}  # type: ignore[index]
    assert {o["artifact_digest"] for o in observations} == {digest}


def test_a_304_mints_no_content_reference(store: LocalArtifactStore) -> None:
    """Defect 4, stated exactly: a 304 must not produce an `eco://sha256/...`.

    The observation references the artifact that already existed — that is correct and
    is what makes the record useful. What must not happen is this FETCH reporting a
    minted ref, because it created nothing; and above all the digest must never be
    the sha256 of the 304's zero-byte body.
    """
    responses = iter(
        [
            httpx.Response(200, content=REAL_VOTE, headers={**VOTE_HEADERS, "etag": GITHUB_ETAG}),
            httpx.Response(304, headers={"etag": GITHUB_ETAG}),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return next(responses)

    acquirer = _acquirer(store, handler)
    acquirer.fetch(GITHUB_URL, population_scope=SCOPE)
    second = acquirer.fetch(GITHUB_URL, population_scope=SCOPE)

    assert second.minted_ref is None, "a 304 created no artifact, so it minted no ref"
    assert second.observation is not None
    assert second.observation.artifact_digest != EMPTY_SHA256
    _assert_nothing_stored_at_the_empty_digest(store)
    assert f"eco://sha256/{EMPTY_SHA256}" not in json.dumps(_observations(store))


def test_a_304_sends_the_validator_it_cached(store: LocalArtifactStore) -> None:
    """The conditional request is only conditional if the header actually went out."""
    recorder = Recorder()
    responses = iter(
        [
            httpx.Response(200, content=REAL_VOTE, headers={**VOTE_HEADERS, "etag": GITHUB_ETAG}),
            httpx.Response(304, headers={"etag": GITHUB_ETAG}),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return next(responses)

    acquirer = _acquirer(store, handler, recorder=recorder)
    acquirer.fetch(GITHUB_URL, population_scope=SCOPE)
    acquirer.fetch(GITHUB_URL, population_scope=SCOPE)

    first, second = recorder.requests
    assert "if-none-match" not in first.headers, "the first poll has nothing to send"
    assert second.headers["if-none-match"] == GITHUB_ETAG


def test_a_304_with_no_cached_validator_state_is_withheld(store: LocalArtifactStore) -> None:
    """A 304 we cannot interpret is a failure, not a quiet observation.

    There is no prior artifact for "not modified" to be unmodified from, so there is
    nothing honest to observe — and critically, no temptation to observe the
    zero-byte body.
    """
    acquirer = _acquirer(store, _responder(304))
    result = acquirer.fetch(GITHUB_URL, population_scope=SCOPE)

    assert result.outcome is Outcome.WITHHELD
    assert result.finding is not None
    assert result.finding.kind is FindingKind.MISSING_VALIDATOR_STATE
    assert result.finding.http_status == 304
    assert _observations(store) == []
    assert _artifact_files(store) == []
    _assert_nothing_stored_at_the_empty_digest(store)


# ── 403 and other statuses ────────────────────────────────────────────────────


def test_a_403_is_a_retryable_throttle_and_never_an_absence(
    store: LocalArtifactStore,
) -> None:
    """MEASURED: senate.gov 403s under concurrency, and a 6-worker scan read that as
    71 of 659 votes missing when all 71 existed.

    So a 403 is classified as THROTTLED, marked retryable, and the finding names the
    declared ceiling — the number whoever chose 6 did not read.

    The 403 response itself is synthetic (see PROVENANCE.md): reproducing the real
    one means deliberately hammering a government host, which is the behaviour this
    package exists to prevent.
    """
    url = "https://www.senate.gov/legislative/LIS/executive_calendar/xml"
    acquirer = _acquirer(store, _responder(403, b"<html>Forbidden</html>"))
    result = acquirer.fetch(url, population_scope="senate_nomination_buckets_all_nine")

    assert result.outcome is Outcome.WITHHELD
    assert result.finding is not None
    assert result.finding.kind is FindingKind.THROTTLED
    assert result.finding.http_status == 403

    (record,) = _findings(store)
    assert record["retryable"] is True, "403 under load means slow down, not not-found"
    assert "1 worker" in str(record["detail"]), "the finding must name the declared ceiling"
    assert "71 of 659" in str(record["detail"]), "and the measurement behind it"

    assert _observations(store) == []
    assert _artifact_files(store) == []


@pytest.mark.parametrize("status", [429, 503])
def test_rate_limit_statuses_are_also_throttles(store: LocalArtifactStore, status: int) -> None:
    acquirer = _acquirer(store, _responder(status, b"slow down"))
    result = acquirer.fetch(VOTE_URL, population_scope=SCOPE)
    assert result.finding is not None
    assert result.finding.kind is FindingKind.THROTTLED


@pytest.mark.parametrize("status", [404, 410, 500, 502])
def test_other_error_statuses_are_withheld_as_http_status(
    store: LocalArtifactStore, status: int
) -> None:
    """Including 404.

    A 404 is the one status where "no record exists" is tempting, and it is still
    withheld: this acquirer is not entitled to conclude a vote never happened from a
    web server's reply. Only a source's own authoritative index can say that, and
    reading it is a bronze-layer concern.
    """
    acquirer = _acquirer(store, _responder(status, b"<html>error</html>"))
    result = acquirer.fetch(VOTE_URL, population_scope=SCOPE)

    assert result.outcome is Outcome.WITHHELD
    assert result.finding is not None
    assert result.finding.kind is FindingKind.HTTP_STATUS
    assert result.finding.http_status == status
    assert _observations(store) == []


def test_a_transport_error_is_withheld_with_the_exception_named(
    store: LocalArtifactStore,
) -> None:
    """A connection that never completed. Synthetic by necessity — an injected
    exception is the only honest way to test an exception path.

    The exception TYPE is recorded because a read timeout and a TLS failure lead an
    operator to different actions.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    acquirer = _acquirer(store, handler)
    result = acquirer.fetch(VOTE_URL, population_scope=SCOPE)

    assert result.outcome is Outcome.WITHHELD
    assert result.finding is not None
    assert result.finding.kind is FindingKind.TRANSPORT_ERROR
    assert "ConnectError" in result.finding.detail
    assert result.finding.http_status is None

    (record,) = _findings(store)
    assert record["retryable"] is True
    assert _observations(store) == []


def test_a_zero_byte_200_is_withheld_and_addresses_nothing(
    store: LocalArtifactStore,
) -> None:
    """Defect 4's other half: HTTP 200 with an empty body.

    `eco://sha256/e3b0c442...` must not exist anywhere, and the store must hold no
    artifact at the digest of nothing.
    """
    acquirer = _acquirer(store, _responder(200, b"", {"content-length": "0"}))
    result = acquirer.fetch(VOTE_URL, population_scope=SCOPE)

    assert result.outcome is Outcome.WITHHELD
    assert result.finding is not None
    assert result.finding.kind is FindingKind.EMPTY_BODY
    assert result.finding.body_bytes == 0
    assert result.minted_ref is None

    assert _artifact_files(store) == []
    _assert_nothing_stored_at_the_empty_digest(store)
    assert EMPTY_SHA256 not in json.dumps(_findings(store))


# ── per-host politeness policy ────────────────────────────────────────────────


def test_policy_for_falls_back_up_the_domain() -> None:
    """`www.senate.gov` gets the measured `senate.gov` policy without a second row."""
    assert policy_for("https://senate.gov/x").min_interval_seconds == 2.0
    assert policy_for("https://www.senate.gov/x").min_interval_seconds == 2.0
    assert policy_for("https://www.senate.gov/x").conditional is ConditionalMode.IF_MODIFIED_SINCE


def test_policy_for_never_matches_a_bare_tld() -> None:
    """A policy keyed on `gov` must not silently cover every federal host.

    The fallback loop stops at two labels for exactly this reason; without the stop
    condition, one over-broad table key would govern hosts nobody measured.
    """
    unknown = policy_for("https://www.fec.gov/data/votes")
    assert unknown.min_interval_seconds == 1.0
    assert unknown.max_concurrency == 1
    assert "Unmeasured" in unknown.note


def test_an_unmeasured_host_gets_the_conservative_default() -> None:
    assert permitted_workers("https://example.invalid/x") == 1


def test_senate_gov_is_restricted_to_one_worker() -> None:
    """The declared ceiling, as a number a caller can read instead of inventing.

    This is the 6-worker/71-missing-votes measurement expressed as a value.
    """
    assert permitted_workers("https://www.senate.gov/x") == 1
    assert "71 of 659" in policy_for("https://www.senate.gov/x").note


def test_clerk_house_gov_sends_no_conditional_headers(store: LocalArtifactStore) -> None:
    """MEASURED 2026-10-08: it serves neither ETag nor Last-Modified.

    So the honest policy is to send nothing, rather than headers that cannot produce
    a 304. Asserted on the wire, after a successful poll that WOULD have cached
    validators had the response carried any.
    """
    recorder = Recorder()
    acquirer = _acquirer(
        store,
        _responder(200, REAL_VOTE, {**VOTE_HEADERS, "etag": GITHUB_ETAG}),
        recorder=recorder,
    )
    acquirer.fetch(VOTE_URL, population_scope=SCOPE, content_policy=HOUSE_ROLLCALL_VOTE)
    acquirer.fetch(VOTE_URL, population_scope=SCOPE, content_policy=HOUSE_ROLLCALL_VOTE)

    assert policy_for(VOTE_URL).conditional is ConditionalMode.NONE
    for request in recorder.requests:
        assert "if-none-match" not in request.headers
        assert "if-modified-since" not in request.headers


def test_if_modified_since_mode_sends_only_the_date_validator(
    store: LocalArtifactStore,
) -> None:
    """senate.gov serves an ETag it does not honour, so sending it is a wasted round
    trip that also makes "unchanged" unobservable. Only If-Modified-Since goes out."""
    recorder = Recorder()
    url = "https://www.senate.gov/legislative/LIS/executive_calendar/xml"
    acquirer = _acquirer(
        store,
        _responder(
            200,
            REAL_VOTE,
            {"etag": GITHUB_ETAG, "last-modified": "Wed, 07 Oct 2026 10:00:00 GMT"},
        ),
        recorder=recorder,
    )
    acquirer.fetch(url, population_scope=SCOPE)
    acquirer.fetch(url, population_scope=SCOPE)

    second = recorder.requests[1]
    assert second.headers["if-modified-since"] == "Wed, 07 Oct 2026 10:00:00 GMT"
    assert "if-none-match" not in second.headers, (
        "senate.gov serves an ETag and does not honour it; sending it is noise"
    )


def test_the_politeness_gate_spaces_requests_to_one_host() -> None:
    """The delay is asserted, not slept.

    A fake clock that advances only when the fake sleep is called, so the test both
    proves the wait happened and runs instantly.
    """
    clock = {"t": 100.0}

    def monotonic() -> float:
        return clock["t"]

    def sleep(seconds: float) -> None:
        clock["t"] += seconds

    gate = PolitenessGate(monotonic=monotonic, sleep=sleep)
    policy = HostPolicy(
        min_interval_seconds=2.0, max_concurrency=1, conditional=ConditionalMode.NONE
    )

    assert gate.wait("senate.gov", policy) == 0.0, "the first request waits for nothing"
    assert gate.wait("senate.gov", policy) == 2.0, "the second waits the full interval"
    assert clock["t"] == 102.0, "and the wait was actually taken"


def test_the_politeness_gate_tracks_hosts_independently() -> None:
    """One slow host must not throttle an unrelated one."""
    clock = {"t": 0.0}
    gate = PolitenessGate(
        monotonic=lambda: clock["t"], sleep=lambda s: clock.__setitem__("t", clock["t"] + s)
    )
    policy = HostPolicy(
        min_interval_seconds=5.0, max_concurrency=1, conditional=ConditionalMode.NONE
    )

    assert gate.wait("senate.gov", policy) == 0.0
    assert gate.wait("clerk.house.gov", policy) == 0.0
    assert gate.wait("senate.gov", policy) == 5.0


def test_a_host_policy_refuses_a_nonsensical_ceiling() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        HostPolicy(min_interval_seconds=1.0, max_concurrency=0, conditional=ConditionalMode.NONE)
    with pytest.raises(ValueError, match="must not be negative"):
        HostPolicy(min_interval_seconds=-1.0, max_concurrency=1, conditional=ConditionalMode.NONE)


def test_the_acquirer_waits_before_it_requests(store: LocalArtifactStore) -> None:
    """The gate is actually wired into `fetch`, not merely available.

    Two polls of one host, with a real (fake-clocked) gate, must take the host's
    declared interval between them.
    """
    clock = {"t": 0.0}
    gate = PolitenessGate(
        monotonic=lambda: clock["t"], sleep=lambda s: clock.__setitem__("t", clock["t"] + s)
    )
    acquirer = Acquirer(
        store,
        client=_client(_responder(200, REAL_VOTE, VOTE_HEADERS)),
        validators=ValidatorCache(store.root),
        gate=gate,
        now=lambda: FIXED_NOW,
    )
    acquirer.fetch(VOTE_URL, population_scope=SCOPE, content_policy=HOUSE_ROLLCALL_VOTE)
    acquirer.fetch(VOTE_URL, population_scope=SCOPE, content_policy=HOUSE_ROLLCALL_VOTE)

    assert clock["t"] == policy_for(VOTE_URL).min_interval_seconds == 1.0


# ── the result type carries the invariant ─────────────────────────────────────


def test_a_withheld_result_cannot_carry_an_observation() -> None:
    """ABSENCE MAY ONLY EVER WITHHOLD, NEVER GRANT, enforced by the constructor.

    A rule a future author can forget is a comment. A result that cannot physically
    hold both is a rule they cannot forget.
    """
    observation = Observation(
        artifact_digest="a" * 64,
        request_url=VOTE_URL,
        request_method="GET",
        retrieved_at=FIXED_NOW,
        http_status=200,
        population_scope=SCOPE,
        window=None,
    )
    with pytest.raises(ValueError, match="NEVER GRANT"):
        FetchResult(Outcome.WITHHELD, observation=observation, finding=_a_finding())


def test_a_withheld_result_cannot_carry_a_content_ref() -> None:
    with pytest.raises(ValueError, match="addresses nothing"):
        FetchResult(Outcome.WITHHELD, finding=_a_finding(), minted_ref=f"eco://sha256/{'a' * 64}")


def test_a_withheld_result_must_explain_itself() -> None:
    with pytest.raises(ValueError, match="must carry the Finding"):
        FetchResult(Outcome.WITHHELD)


def test_an_unchanged_result_cannot_report_a_minted_ref() -> None:
    """Defect 4 at the type level."""
    observation = Observation(
        artifact_digest="a" * 64,
        request_url=GITHUB_URL,
        request_method="GET",
        retrieved_at=FIXED_NOW,
        http_status=304,
        population_scope=SCOPE,
        window=None,
    )
    with pytest.raises(ValueError, match="must never produce an eco://"):
        FetchResult(Outcome.UNCHANGED, observation=observation, minted_ref="eco://sha256/x")


def test_a_stored_result_must_carry_its_ref() -> None:
    observation = Observation(
        artifact_digest="a" * 64,
        request_url=VOTE_URL,
        request_method="GET",
        retrieved_at=FIXED_NOW,
        http_status=200,
        population_scope=SCOPE,
        window=None,
    )
    with pytest.raises(ValueError, match="must carry the ref"):
        FetchResult(Outcome.STORED, observation=observation)


def test_a_successful_result_cannot_also_carry_a_finding() -> None:
    observation = Observation(
        artifact_digest="a" * 64,
        request_url=VOTE_URL,
        request_method="GET",
        retrieved_at=FIXED_NOW,
        http_status=200,
        population_scope=SCOPE,
        window=None,
    )
    with pytest.raises(ValueError, match="must not carry a Finding"):
        FetchResult(
            Outcome.STORED,
            observation=observation,
            finding=_a_finding(),
            minted_ref=f"eco://sha256/{'a' * 64}",
        )


def _a_finding() -> object:
    from congress_wtf.store import Finding

    return Finding(
        kind=FindingKind.HTTP_STATUS,
        request_url=VOTE_URL,
        request_method="GET",
        detected_at=FIXED_NOW,
        detail="synthetic",
        population_scope=SCOPE,
        window=None,
    )


# ── a sweep makes no completeness claim if any fetch was withheld ─────────────


def test_one_withheld_fetch_voids_the_whole_scans_completeness_claim(
    store: LocalArtifactStore,
) -> None:
    """The 6-worker senate scan as a function.

    588 successes did not entitle that scan to report the other 71 as missing. One
    withheld fetch and the sweep may make no completeness claim at all.
    """
    responses = iter(
        [
            httpx.Response(200, content=REAL_VOTE, headers=VOTE_HEADERS),
            httpx.Response(403, content=b"Forbidden"),
            httpx.Response(200, content=REAL_VOTE, headers=VOTE_HEADERS),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return next(responses)

    acquirer = _acquirer(store, handler)
    results = [
        acquirer.fetch(f"https://clerk.house.gov/evs/2025/roll{n:03d}.xml", population_scope=SCOPE)
        for n in (1, 2, 3)
    ]

    assert [r.outcome for r in results] == [Outcome.STORED, Outcome.WITHHELD, Outcome.STORED]
    assert scan_is_complete(results) is False
    assert len(withheld_findings(results)) == 1
    assert withheld_findings(results)[0].kind is FindingKind.THROTTLED


def test_a_clean_sweep_may_claim_completeness(store: LocalArtifactStore) -> None:
    """The guard has to be able to say yes, or it is not a guard."""
    acquirer = _acquirer(store, _responder(200, REAL_VOTE, VOTE_HEADERS))
    results = [acquirer.fetch(VOTE_URL, population_scope=SCOPE) for _ in range(3)]

    assert all(r.outcome is Outcome.STORED for r in results)
    assert scan_is_complete(results) is True
    assert withheld_findings(results) == []


def test_scan_is_complete_is_vacuously_true_for_no_fetches() -> None:
    """Stated deliberately rather than discovered: an EMPTY sweep is not incomplete,
    it made no attempt. The caller is responsible for knowing it asked for nothing —
    this function answers "did anything fail", not "did you poll enough URLs"."""
    assert scan_is_complete([]) is True


# ── content policy, directly ──────────────────────────────────────────────────


def test_the_permissive_policy_only_enforces_non_emptiness() -> None:
    """The default is deliberately NOT a real source policy, and this pins that.

    It exists so `fetch` has a safe default that still blocks the zero-byte case; a
    caller acquiring a real document is expected to pass a real policy.
    """
    assert PERMISSIVE.rejection(b"") is not None
    assert PERMISSIVE.rejection(ERROR_PAGE) is None, (
        "PERMISSIVE accepts the error page — which is why it is not a source policy"
    )


def test_the_house_rollcall_policy_separates_the_two_real_captures() -> None:
    assert HOUSE_ROLLCALL_VOTE.rejection(REAL_VOTE) is None
    reason = HOUSE_ROLLCALL_VOTE.rejection(ERROR_PAGE)
    assert reason is not None
    assert "roll700" not in reason, "the reason must describe the fault, not echo the URL"
