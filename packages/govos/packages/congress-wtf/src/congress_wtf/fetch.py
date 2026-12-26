"""The acquirer — the only thing in this package that touches the network.

It exists to make four failures impossible rather than unlikely. All four were
measured against live sources, and all four fail in the same direction: **fewer
records, which downstream reads as absence.**

1. **A 200 is not evidence.** MEASURED 2026-10-08:
   `https://clerk.house.gov/evs/2025/roll700.xml` returns **HTTP 200**,
   `content-type: application/xml; charset=UTF-8`, 65 bytes of
   `<xml>Error sanitizing file "roll700.xml". Please try again.</xml>`.
   `roll999.xml` returns the identical body, so this is the generic response for any
   roll that does not exist — not a transient. An acquirer that trusts the status
   code stores an error page as a successful observation of a vote.

   Note what does NOT catch it: the status is 200, the content type is `application/xml`,
   and the body is **well-formed XML**. Only a check for the document's required root
   element (`<rollcall-vote`) rejects it. That is why `ContentPolicy` has
   `require_substrings` and why well-formedness alone is not offered as a policy.

2. **Concurrency manufactures absence.** MEASURED: `senate.gov` 403s under load; a
   6-worker scan reported 71 of 659 votes missing when all 71 existed. So politeness
   is a per-host POLICY with a declared worker ceiling, not a constant someone picks
   at the call site.

3. **A failure must raise a finding, never record a quiet observation.** Every exit
   from `fetch` writes exactly one record: an `Observation` (we have bytes, or we
   confirmed the prior bytes unchanged) or a `Finding` (we do not). There is no path
   that writes neither and no path that writes both.

4. **Never mint a content reference for a non-response.** A 304, a zero-byte body
   and an error page all produce no `eco://sha256/...`. The store enforces the
   zero-byte half structurally (`put` and `artifact_ref` refuse the sha256 of
   nothing); this module enforces the rest by validating BEFORE it stores.

THE GOVERNING INVARIANT, which the type system carries rather than a comment:
**ABSENCE MAY ONLY EVER WITHHOLD, NEVER GRANT.** A `FetchResult` is one of three
outcomes, and `WITHHELD` is structurally incapable of carrying an observation or a
ref — see `FetchResult.__post_init__`. `scan_is_complete` is the same rule for a
multi-URL sweep: one withheld fetch and the sweep makes no completeness claim.

NO NETWORK IN TESTS. The transport is injected (`httpx.Client(transport=...)`), so
`tests/test_fetch.py` drives every path above with `httpx.MockTransport` over
committed fixtures — including the real 65-byte error page and a real 304.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final

import httpx

from congress_wtf import __version__
from congress_wtf.store import (
    BODY_EXCERPT_CHARS,
    ArtifactStore,
    Finding,
    FindingKind,
    Observation,
    artifact_ref,
)

#: Identifies this client to every source. A source operator who wants to complain
#: about our traffic should be able to tell who we are from their access log; an
#: anonymous scraper is the one that gets blanket-banned.
USER_AGENT: Final = f"gov-os-congress-wtf/{__version__}"

#: Response headers kept on an observation, lower-cased.
#:
#: A FILTER, not a convenience. MEASURED: `clerk.house.gov` sends
#: `content-security-policy` AND `x-content-security-policy`, ~1.6KB each, on every
#: response. Recording all headers would put ~3.4KB of CSP in every observation
#: line — at ~8,760 observations a year that is ~30 MB/year of someone else's CSP in
#: the file this package's durability argument is about.
RECORDED_HEADERS: Final[tuple[str, ...]] = (
    "content-type",
    "content-length",
    "content-encoding",
    "etag",
    "last-modified",
    "date",
)


# ── per-host politeness ───────────────────────────────────────────────────────


class ConditionalMode(StrEnum):
    """Which validators to send. Per host, because hosts differ in what they honour."""

    NONE = "none"
    IF_MODIFIED_SINCE = "if-modified-since"
    IF_NONE_MATCH = "if-none-match"
    BOTH = "both"


@dataclass(frozen=True, slots=True)
class HostPolicy:
    """How to treat one host. Every field is a decision someone has to defend."""

    #: Minimum seconds between two requests to this host, enforced by `PolitenessGate`.
    min_interval_seconds: float
    #: The declared worker ceiling. Read it instead of choosing a number — see the
    #: 6-worker/71-missing measurement in the module docstring.
    max_concurrency: int
    conditional: ConditionalMode
    timeout_seconds: float = 30.0
    #: Why these numbers. Carried in the type so it survives a copy-paste.
    note: str = ""

    def __post_init__(self) -> None:
        if self.max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        if self.min_interval_seconds < 0:
            raise ValueError("min_interval_seconds must not be negative")


#: Conservative until measured. One worker and one second: the cost of being wrong
#: about an unmeasured host is a block, and the cost of being slow is a slow poll.
DEFAULT_HOST_POLICY: Final = HostPolicy(
    min_interval_seconds=1.0,
    max_concurrency=1,
    conditional=ConditionalMode.BOTH,
    note="Unmeasured host. Conservative by default; measure before raising.",
)

HOST_POLICIES: Final[Mapping[str, HostPolicy]] = {
    "senate.gov": HostPolicy(
        min_interval_seconds=2.0,
        max_concurrency=1,
        # ETag is served and NOT honoured — a conditional GET with If-None-Match
        # returns 200 with the full body, so sending it wastes a round trip and, worse,
        # makes "unchanged" unobservable. If-Modified-Since is the one that works.
        conditional=ConditionalMode.IF_MODIFIED_SINCE,
        note=(
            "MEASURED: 403s under concurrency. A 6-worker scan reported 71 of 659 "
            "votes missing when all 71 existed. One worker, 2s apart."
        ),
    ),
    "clerk.house.gov": HostPolicy(
        min_interval_seconds=1.0,
        max_concurrency=1,
        # MEASURED 2026-10-08 on roll023.xml: the response carries NEITHER `etag` NOR
        # `last-modified`, and `cache-control: max-age=0, no-cache, no-store`. There is
        # nothing to send, so NONE is the honest setting rather than sending headers
        # that cannot produce a 304. Consequence worth stating: every poll of this host
        # re-downloads ~94KB and re-digests it. Dedup still makes it ONE artifact (the
        # digest is unchanged), so the cost is bandwidth, not storage.
        conditional=ConditionalMode.NONE,
        note=(
            "MEASURED 2026-10-08: serves no ETag and no Last-Modified, and "
            "cache-control: no-store. Conditional requests are impossible here."
        ),
    ),
    "raw.githubusercontent.com": HostPolicy(
        min_interval_seconds=0.5,
        max_concurrency=2,
        # IF_NONE_MATCH, not BOTH, and the correction is a measurement.
        #
        # RE-MEASURED 2026-10-09 against
        # `main/committees-current.yaml`, four requests:
        #
        #   unconditional                -> 200, 63,366 bytes,
        #                                   etag: "f5b85eff5b21c463...",
        #                                   cache-control: max-age=300,
        #                                   NO `last-modified` header AT ALL
        #   if-none-match: <that etag>   -> 304, size_download=0, x-cache: HIT
        #   if-none-match: <wrong etag>  -> 200, full 63,366-byte body
        #   if-modified-since: <a date>  -> 200, full 63,366-byte body
        #
        # So the ETag is served and HONOURED, and `last-modified` is never served —
        # which means `If-Modified-Since` has no validator to be built from and was
        # ignored when sent anyway. BOTH was therefore not wrong in effect (the
        # acquirer only sends validators it holds, and it would never hold a
        # `last_modified` for this host) but it was wrong as a RECORD: it read as
        # "this host honours two mechanisms" when it honours exactly one.
        #
        # `max-age=300` is also recorded on purpose: a 300-second CDN TTL puts a floor
        # under the usable poll interval. Combined with the change rate — 23 of 8,928
        # hourly slots over 372 days, 0.258% — it is the measurement behind the DAILY
        # schedule in `definitions.py` rather than an hourly one.
        conditional=ConditionalMode.IF_NONE_MATCH,
        note=(
            "MEASURED 2026-10-08, re-measured 2026-10-09: serves a strong ETag and "
            "honours If-None-Match (a real 304 with a zero-byte body is committed as a "
            "fixture). Serves NO Last-Modified, and ignores If-Modified-Since. "
            "cache-control: max-age=300. A missing path is a genuine 404 with a "
            "14-byte `404: Not Found` body — NOT clerk.house.gov's 200-with-an-error-page."
        ),
    ),
    "api.github.com": HostPolicy(
        min_interval_seconds=1.0,
        max_concurrency=1,
        # MEASURED 2026-10-09 on
        # `/repos/unitedstates/congress-legislators/commits?path=...&per_page=1`:
        # serves a WEAK etag (`W/"bbb12110..."`) and honours it with a 304 and a
        # zero-byte body. No `last-modified`.
        #
        # THE 304 STILL COSTS A RATE-LIMIT UNIT. Measured: `x-ratelimit-remaining`
        # fell 58 -> 57 across the conditional request that returned 304. So the
        # conditional saves ~4KB of body and nothing else, and the unauthenticated
        # budget (`x-ratelimit-limit: 60` per hour per IP) is the real constraint. At
        # three paths once a day that is 3 of 1,440 daily units — which is why this
        # host can be polled with no token at all.
        conditional=ConditionalMode.IF_NONE_MATCH,
        timeout_seconds=20.0,
        note=(
            "MEASURED 2026-10-09: weak ETag, honoured (304, zero-byte body), but a 304 "
            "still consumes one of the 60 unauthenticated requests/hour/IP. No "
            "Last-Modified. Used ONLY to read the last commit date for a path, which is "
            "the only trustworthy `as_of` this source publishes."
        ),
    ),
}


def policy_for(url: str) -> HostPolicy:
    """The policy for a URL's host, falling back up the domain then to the default.

    `www.senate.gov` resolves to the `senate.gov` entry by stripping leading labels,
    so a policy measured for a domain covers its subdomains without nine near-identical
    table rows drifting out of sync.
    """
    host = (httpx.URL(url).host or "").lower()
    labels = host.split(".")
    # Stop before a bare TLD: a policy keyed on "gov" would quietly cover every
    # federal host, which is exactly the over-broad match this loop must not make.
    while len(labels) >= 2:
        candidate = ".".join(labels)
        if candidate in HOST_POLICIES:
            return HOST_POLICIES[candidate]
        labels = labels[1:]
    return DEFAULT_HOST_POLICY


def permitted_workers(url: str) -> int:
    """The declared worker ceiling for a URL's host.

    A function rather than a comment because the failure it prevents was someone
    choosing 6 for senate.gov and reading the resulting 403s as missing votes.
    """
    return policy_for(url).max_concurrency


class PolitenessGate:
    """Enforces `min_interval_seconds` per host, in process.

    The clock and sleep are injected so tests can assert the delay was taken without
    actually waiting — a politeness test that sleeps for real is a politeness test
    nobody keeps.
    """

    def __init__(
        self,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._monotonic = monotonic
        self._sleep = sleep
        self._last_request_at: dict[str, float] = {}

    def wait(self, host: str, policy: HostPolicy) -> float:
        """Block until this host may be called again. Returns the seconds waited."""
        waited = 0.0
        last = self._last_request_at.get(host)
        now = self._monotonic()
        if last is not None:
            earliest = last + policy.min_interval_seconds
            if now < earliest:
                waited = earliest - now
                self._sleep(waited)
                now = self._monotonic()
        self._last_request_at[host] = now
        return waited


# ── content validation ────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class ContentPolicy:
    """What a VALID body for a source looks like, checked on the bytes themselves.

    Nothing here consults the status code, because the status code is not evidence.
    """

    #: A document smaller than this is not one. The 65-byte error page is below every
    #: real roll-call document by three orders of magnitude.
    min_bytes: int = 1
    #: Every one of these must be present. This is the check that actually catches a
    #: well-formed, correctly-typed, HTTP-200 error page: it does not contain the
    #: document's root element.
    require_substrings: tuple[bytes, ...] = ()
    #: Any of these present rejects the body. Belt to `require_substrings`' braces,
    #: and it names the known error text so the finding's `detail` is specific.
    reject_substrings: tuple[bytes, ...] = ()

    def rejection(self, body: bytes) -> str | None:
        """`None` if the body is acceptable, else why not — specific enough to act on."""
        if len(body) < self.min_bytes:
            return f"body is {len(body)} bytes, below the {self.min_bytes}-byte minimum"
        for needle in self.reject_substrings:
            if needle in body:
                return f"body contains the rejected marker {needle!r}"
        for needle in self.require_substrings:
            if needle not in body:
                return (
                    f"body does not contain the required marker {needle!r} — it is not "
                    "the requested document, whatever the status code said"
                )
        return None


#: Accepts anything non-empty. The default, and deliberately NOT the policy any real
#: source should use: it only enforces rule 4's zero-byte half.
PERMISSIVE: Final = ContentPolicy(min_bytes=1)

#: House roll-call vote XML, from `clerk.house.gov/evs/<year>/roll<nnn>.xml`.
#:
#: `min_bytes` is 1024 because the real documents measured 94,390 and 96,432 bytes
#: while the error page is 65. `require_substrings` is the load-bearing field.
HOUSE_ROLLCALL_VOTE: Final = ContentPolicy(
    min_bytes=1024,
    require_substrings=(b"<rollcall-vote",),
    reject_substrings=(b"Error sanitizing file",),
)


# ── validator cache ───────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class CachedValidators:
    """What we know from the last successful fetch of one URL.

    `artifact_digest` is the field that makes a 304 meaningful: without it, "not
    modified" has no artifact to be unmodified FROM, and the only honest response is
    a finding.
    """

    artifact_digest: str
    etag: str | None = None
    last_modified: str | None = None
    observed_at: str | None = None


class ValidatorCache:
    """Per-URL ETag / Last-Modified / prior-digest state, under the stone root.

    MUTABLE on purpose, and therefore NOT in `observations/` or `findings/`: this is
    a cache of how to ask the next question, not a record of anything that happened.
    Deleting the whole directory costs one unconditional re-fetch per URL and loses
    no history.
    """

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root) / "validators"

    def _path(self, url: str) -> Path:
        # Hashed because a URL contains `/`, `?`, `&` and `:`, and because query
        # parameters make the raw string longer than a filename may be.
        return self.root / f"{hashlib.sha256(url.encode('utf-8')).hexdigest()}.json"

    def get(self, url: str) -> CachedValidators | None:
        path = self._path(url)
        if not path.is_file():
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
        return CachedValidators(
            artifact_digest=record["artifact_digest"],
            etag=record.get("etag"),
            last_modified=record.get("last_modified"),
            observed_at=record.get("observed_at"),
        )

    def put(self, url: str, validators: CachedValidators) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._path(url)
        payload = json.dumps(
            {
                "url": url,
                "artifact_digest": validators.artifact_digest,
                "etag": validators.etag,
                "last_modified": validators.last_modified,
                "observed_at": validators.observed_at,
            },
            sort_keys=True,
        )
        # Write-then-rename: a crash here must not leave a half-written cache entry
        # that would be read back as a malformed JSON crash on the next poll.
        tmp = path.with_suffix(".json.partial")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(path)


# ── the result type ───────────────────────────────────────────────────────────


class Outcome(StrEnum):
    """What a fetch did. Three values, and the third is not an error code."""

    #: New bytes arrived, passed validation, and were stored. A ref was minted.
    STORED = "stored"
    #: The source confirmed the prior artifact unchanged (304). An observation was
    #: recorded against the EXISTING artifact. No new artifact, no new ref.
    UNCHANGED = "unchanged"
    #: Nothing usable arrived. A finding was recorded. No observation, no ref.
    WITHHELD = "withheld"


@dataclass(frozen=True, slots=True)
class FetchResult:
    """The outcome of one fetch, with the governing invariant enforced structurally.

    `__post_init__` is the whole point of this class. "A retrieval failure must raise
    a finding, never record a quiet observation" is a rule a future author can forget;
    a `WITHHELD` result that cannot physically hold an observation or a ref is a rule
    they cannot forget.
    """

    outcome: Outcome
    observation: Observation | None = None
    finding: Finding | None = None
    #: The ref this fetch MINTED — set only for STORED. `UNCHANGED` leaves it None
    #: even though the confirmed artifact has a perfectly good ref, because this field
    #: answers "did this fetch create an artifact?" and the answer is no.
    minted_ref: str | None = None

    def __post_init__(self) -> None:
        if self.outcome is Outcome.WITHHELD:
            if self.finding is None:
                raise ValueError("a WITHHELD result must carry the Finding that explains it")
            if self.observation is not None:
                raise ValueError(
                    "a WITHHELD result must not carry an Observation. ABSENCE MAY ONLY "
                    "EVER WITHHOLD, NEVER GRANT: an observation is a positive record "
                    "that the source served this content, and it did not."
                )
            if self.minted_ref is not None:
                raise ValueError(
                    "a WITHHELD result must not carry a content ref. There are no bytes "
                    "to address, so any ref here addresses nothing."
                )
            return

        if self.finding is not None:
            raise ValueError(f"a {self.outcome.value} result must not carry a Finding")
        if self.observation is None:
            raise ValueError(f"a {self.outcome.value} result must carry its Observation")
        if self.outcome is Outcome.STORED and self.minted_ref is None:
            raise ValueError("a STORED result must carry the ref it minted")
        if self.outcome is Outcome.UNCHANGED and self.minted_ref is not None:
            raise ValueError(
                "an UNCHANGED result minted no artifact, so it must not report a "
                "minted ref — a 304 must never produce an eco://sha256/... of its own"
            )

    @property
    def withheld(self) -> bool:
        return self.outcome is Outcome.WITHHELD


def scan_is_complete(results: Iterable[FetchResult]) -> bool:
    """Whether a multi-URL sweep may make a completeness claim at all.

    ONE withheld fetch and the answer is False, regardless of how many succeeded.
    This is the 6-worker senate scan expressed as a function: that scan's 588
    successes did not entitle it to report the other 71 as missing.
    """
    return not any(result.withheld for result in results)


def withheld_findings(results: Iterable[FetchResult]) -> list[Finding]:
    """Every finding from a sweep — what to report instead of a short record set."""
    return [r.finding for r in results if r.finding is not None]


# ── the acquirer ──────────────────────────────────────────────────────────────


class Acquirer:
    """Fetch a URL into the stone layer, or record why it could not be.

    The `httpx.Client` is injected rather than constructed here, which is what keeps
    the tests off the network: they pass a client built on `httpx.MockTransport`.
    """

    def __init__(
        self,
        store: ArtifactStore,
        *,
        client: httpx.Client,
        validators: ValidatorCache,
        gate: PolitenessGate | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._client = client
        self._validators = validators
        self._gate = gate if gate is not None else PolitenessGate()
        self._now = now

    def fetch(
        self,
        url: str,
        *,
        population_scope: str,
        window: str | None = None,
        content_policy: ContentPolicy = PERMISSIVE,
        method: str = "GET",
        params: Mapping[str, str] | None = None,
    ) -> FetchResult:
        """One conditional fetch. Writes exactly one record and returns which.

        `population_scope` has no default, for the reason ADR-0008 §6 gives: the
        completeness claim is an explicit (scope, window) pair and a defaulted scope
        is a claim nobody made.
        """
        policy = policy_for(url)
        host = (httpx.URL(url).host or "").lower()
        self._gate.wait(host, policy)

        cached = self._validators.get(url)
        headers = _conditional_headers(policy.conditional, cached)
        headers["user-agent"] = USER_AGENT
        request_params = dict(params or {})

        try:
            response = self._client.request(
                method,
                url,
                headers=headers,
                params=request_params or None,
                timeout=policy.timeout_seconds,
            )
        except httpx.HTTPError as exc:
            # Includes connect failures, read timeouts, and too-many-redirects. The
            # exception type is recorded because "timeout" and "TLS failure" lead to
            # different operator actions.
            return self._withhold(
                FindingKind.TRANSPORT_ERROR,
                url=url,
                method=method,
                detail=f"{type(exc).__name__}: {exc}",
                population_scope=population_scope,
                window=window,
            )

        recorded_headers = {
            name: response.headers[name] for name in RECORDED_HEADERS if name in response.headers
        }

        # ── 304: the source confirmed the prior bytes. ────────────────────────
        if response.status_code == 304:
            if cached is None:
                # Pathological but not impossible: a cache wipe between the request
                # and the response, or a proxy answering 304 to an unconditional GET.
                # There is no artifact for "unchanged" to reference, so there is
                # nothing honest to observe. Crucially we do NOT put(b"") — which the
                # store would refuse anyway — and we do not mint a ref.
                return self._withhold(
                    FindingKind.MISSING_VALIDATOR_STATE,
                    url=url,
                    method=method,
                    detail=(
                        "304 Not Modified with no cached validator state for this URL, "
                        "so there is no prior artifact the response confirms"
                    ),
                    population_scope=population_scope,
                    window=window,
                    http_status=304,
                    response_headers=recorded_headers,
                )
            observation = Observation(
                # The PRIOR artifact's digest. This is the record that turns
                # "unchanged for six weeks" into a fact instead of six weeks of
                # silence — and it costs one log line, not a second copy of the body.
                artifact_digest=cached.artifact_digest,
                request_url=url,
                request_method=method,
                retrieved_at=self._now(),
                http_status=304,
                population_scope=population_scope,
                window=window,
                response_headers=recorded_headers,
                request_params=request_params,
                client_version=__version__,
            )
            self._store.record_observation(observation)
            # minted_ref stays None: a 304 creates no artifact. The observation
            # references the existing one; this fetch minted nothing.
            return FetchResult(Outcome.UNCHANGED, observation=observation)

        # ── throttling and access denial: "slow down", not "not found". ───────
        if response.status_code in (403, 429, 503):
            return self._withhold(
                FindingKind.THROTTLED,
                url=url,
                method=method,
                detail=(
                    f"HTTP {response.status_code}. Treated as throttling, NOT as "
                    f"absence: the declared ceiling for {host} is "
                    f"{policy.max_concurrency} worker(s) every "
                    f"{policy.min_interval_seconds}s. {policy.note}"
                ),
                population_scope=population_scope,
                window=window,
                http_status=response.status_code,
                response_headers=recorded_headers,
            )

        # ── any other non-200: not a document. ────────────────────────────────
        if response.status_code != 200:
            return self._withhold(
                FindingKind.HTTP_STATUS,
                url=url,
                method=method,
                detail=f"HTTP {response.status_code} is not a document response",
                population_scope=population_scope,
                window=window,
                http_status=response.status_code,
                response_headers=recorded_headers,
            )

        # `.content` is the DECODED representation — httpx has already undone
        # `content-encoding`. That is what store rule 2 requires: the digest must not
        # be a function of Accept-Encoding or of whichever CDN answered.
        body = response.content

        if not body:
            return self._withhold(
                FindingKind.EMPTY_BODY,
                url=url,
                method=method,
                detail="HTTP 200 with a zero-byte body",
                population_scope=population_scope,
                window=window,
                http_status=200,
                response_headers=recorded_headers,
                body_bytes=0,
            )

        # VALIDATE BEFORE STORING. The order is the fix: validating after `put` would
        # content-address the error page first and then complain about it, leaving an
        # artifact on disk that `exists()` reports forever.
        reason = content_policy.rejection(body)
        if reason is not None:
            return self._withhold(
                FindingKind.CONTENT_REJECTED,
                url=url,
                method=method,
                detail=f"HTTP 200 but the body is not the requested document: {reason}",
                population_scope=population_scope,
                window=window,
                http_status=200,
                response_headers=recorded_headers,
                body=body,
            )

        digest = self._store.put(body)
        retrieved_at = self._now()
        observation = Observation(
            artifact_digest=digest,
            request_url=url,
            request_method=method,
            retrieved_at=retrieved_at,
            http_status=200,
            population_scope=population_scope,
            window=window,
            response_headers=recorded_headers,
            request_params=request_params,
            # What the WIRE used, recorded alongside a digest of the DECODED bytes, so
            # a reader can see the two are deliberately different.
            content_encoding=response.headers.get("content-encoding"),
            client_version=__version__,
        )
        self._store.record_observation(observation)
        self._validators.put(
            url,
            CachedValidators(
                artifact_digest=digest,
                etag=response.headers.get("etag"),
                last_modified=response.headers.get("last-modified"),
                observed_at=retrieved_at.astimezone(UTC).isoformat(),
            ),
        )
        return FetchResult(Outcome.STORED, observation=observation, minted_ref=artifact_ref(digest))

    def _withhold(
        self,
        kind: FindingKind,
        *,
        url: str,
        method: str,
        detail: str,
        population_scope: str,
        window: str | None,
        http_status: int | None = None,
        response_headers: dict[str, str] | None = None,
        body: bytes | None = None,
        body_bytes: int | None = None,
    ) -> FetchResult:
        """Record a finding and return the only result shape that may accompany one.

        Every failure path funnels through here so that "a failure writes a finding"
        is one call site rather than six places to forget it.
        """
        excerpt: str | None = None
        if body is not None:
            body_bytes = len(body)
            excerpt = body[: BODY_EXCERPT_CHARS * 4].decode("utf-8", errors="replace")[
                :BODY_EXCERPT_CHARS
            ]
        finding = Finding(
            kind=kind,
            request_url=url,
            request_method=method,
            detected_at=self._now(),
            detail=detail,
            population_scope=population_scope,
            window=window,
            http_status=http_status,
            response_headers=response_headers or {},
            body_excerpt=excerpt,
            body_bytes=body_bytes,
            client_version=__version__,
        )
        self._store.record_finding(finding)
        return FetchResult(Outcome.WITHHELD, finding=finding)


def _conditional_headers(mode: ConditionalMode, cached: CachedValidators | None) -> dict[str, str]:
    """Build the conditional-request headers this host honours, if we have them."""
    headers: dict[str, str] = {}
    if cached is None or mode is ConditionalMode.NONE:
        return headers
    wants_etag = mode in (ConditionalMode.IF_NONE_MATCH, ConditionalMode.BOTH)
    wants_date = mode in (ConditionalMode.IF_MODIFIED_SINCE, ConditionalMode.BOTH)
    if wants_etag and cached.etag:
        headers["if-none-match"] = cached.etag
    if wants_date and cached.last_modified:
        headers["if-modified-since"] = cached.last_modified
    return headers


def build_client(*, follow_redirects: bool = True) -> httpx.Client:
    """The production client. Tests build their own over `httpx.MockTransport`.

    Redirects are followed because `www.senate.gov` 302s to its canonical path
    (MEASURED 2026-10-08 on the executive-calendar URL); an unfollowed 302 would land
    in `FindingKind.HTTP_STATUS` and read as an outage.
    """
    return httpx.Client(
        follow_redirects=follow_redirects,
        headers={"user-agent": USER_AGENT},
    )


__all__ = [
    "BODY_EXCERPT_CHARS",
    "DEFAULT_HOST_POLICY",
    "HOST_POLICIES",
    "HOUSE_ROLLCALL_VOTE",
    "PERMISSIVE",
    "RECORDED_HEADERS",
    "USER_AGENT",
    "Acquirer",
    "CachedValidators",
    "ConditionalMode",
    "ContentPolicy",
    "FetchResult",
    "HostPolicy",
    "Outcome",
    "PolitenessGate",
    "ValidatorCache",
    "build_client",
    "permitted_workers",
    "policy_for",
    "scan_is_complete",
    "withheld_findings",
]
