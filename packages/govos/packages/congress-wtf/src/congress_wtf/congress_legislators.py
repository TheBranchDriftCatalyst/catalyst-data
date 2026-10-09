"""The `unitedstates/congress-legislators` source: acquire it, then PUBLISH a snapshot.

WHY THIS MODULE EXISTS AT ALL
─────────────────────────────

Before it, the spine ran entirely off a hand-made seed — three YAML files retrieved
`2026-10-05T20:48:57Z` by a process that existed nowhere in code and committed to git.
`fetch.py` had a measured `HostPolicy` for `raw.githubusercontent.com` and was called by
nothing. This module is the wire between them.

THE SEAM IS A PUBLISHED DIRECTORY, AND THAT IS THE DESIGN CONSTRAINT
────────────────────────────────────────────────────────────────────

ADR-0013 §5 as amended makes the boundary a PUBLISHED ARTIFACT: this package writes bytes
plus a versioned `intake-manifest.json`, and the spine PULLS that directory and
hash-verifies every declared digest before an evidence row may cite the bytes. The
import-linter `independence` contract makes the alternative unbuildable — `congress_wtf`
cannot import `catalyst_spine`, in either direction, forever.

So **the pipeline ENDS at a directory.** Nothing here calls the spine, nothing here knows
whether a spine exists, and `spine intake congress-legislators --snapshot <dir>` is a
separate act by a separate operator. The manifest shape is duplicated knowledge — the
reader is `catalyst_spine.infrastructure.intake.snapshot` and the writer is here, with no
shared type between them — and that duplication is the *price* of the contract, not an
oversight. `tests/test_congress_legislators.py` pins the shape so a drift is a test
failure rather than an intake rejection discovered by an operator.

WHAT IT REFUSES
───────────────

1. **A snapshot is published only if EVERY file was acquired.** `fetch.scan_is_complete`
   is the gate. Three files where one withheld is not "two thirds of a snapshot", it is no
   snapshot: the adapter needs all three keys, and a directory missing one would be a
   partial read — "how an adapter ends up proposing claims from two different pulls", in
   the spine's own words.

2. **A file whose record count is below its declared floor is not published.** A
   63KB committees file that suddenly parses to four committees is either a truncation or
   an upstream restructure, and both must stop the pipeline rather than hand the spine a
   file that reads as 45 abolished committees. The floor is per-source and measured.

3. **`as_of` is never invented.** See the AS_OF section below.

4. **Nothing is written to the snapshot directory until its digest verifies on read-back.**
   The directory is staged under a temporary name and `os.replace`d into place, so a
   crash mid-write cannot leave a half-published snapshot that the spine would then
   hash-verify against a manifest describing the other half.

AS_OF — WHAT THE FOUR DATE FIELDS ARE FOR
─────────────────────────────────────────

The committed seed records `"as_of": null` for all three files, with the rationale "the
repository publishes no as-of date". The consequence is that `observed_on` falls back to
OUR RETRIEVAL DATE — SPEC §5.1's error, which is precisely what four separate date fields
exist to prevent: a claim dated to when we looked rather than to what the source is
current as of.

The repository does publish a currency date; it publishes it in git. The GitHub REST API
exposes the most recent commit touching a path, UNAUTHENTICATED (`x-ratelimit-limit: 60`
per hour per IP; three paths once a day is 3 of 1,440 daily units). That commit's
committer date is the publisher's own timestamped statement that nothing in this file
changed after it.

Two things make it honest rather than a guess:

* **The lookup happens BEFORE the content fetch, deliberately.** If upstream commits
  between the two calls, `as_of` describes the OLDER commit while the bytes are newer —
  so the error direction is "as_of understates how current these bytes are", never
  "as_of claims they are fresher than they are". The reverse order has the reverse
  failure, which is the unsafe one.

* **A failed lookup leaves `as_of` null and says so.** If the API is rate-limited, down,
  or returns a shape this module does not recognise, the manifest entry carries
  `"as_of": null` and its `notes` carries the reason. `null` is the spine's documented
  value for "the author looked and the source publishes no such value" — and a
  rate-limited lookup is a *different* statement, which is why the reason is written down
  rather than left to be inferred from a null.

The known residual imprecision, stated rather than hidden: a commit that changes a file
and reverts it leaves the bytes identical with a newer commit date. Since the snapshot
directory is keyed on (digests, as_of), such a revert pair produces a NEW snapshot id with
the same bytes and a later `as_of`. That is correct behaviour and worth knowing about.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final

from congress_wtf.fetch import Acquirer, ContentPolicy, FetchResult, Outcome, scan_is_complete
from congress_wtf.store import ArtifactStore, Finding, digest_bytes

#: The source id the spine's adapter registry is keyed on. NOT used to reach the spine —
#: it is the directory name under the snapshot root and the argument an operator types.
SOURCE_ID: Final = "congress-legislators"

#: Branch `main` of the repository, raw. Measured 2026-10-09: strong ETag, honoured;
#: no Last-Modified; `cache-control: max-age=300`; a missing path is a real 404 with a
#: 14-byte `404: Not Found` body. See `fetch.HOST_POLICIES["raw.githubusercontent.com"]`.
RAW_BASE: Final = "https://raw.githubusercontent.com/unitedstates/congress-legislators/main"

#: The commits endpoint, one commit, filtered to a path. `per_page=1` is load-bearing:
#: without it this is a 30-commit history, ~100KB, of which 29 commits are noise.
COMMITS_URL: Final = (
    "https://api.github.com/repos/unitedstates/congress-legislators/commits?path={path}&per_page=1"
)

#: Copied verbatim from the committed seed manifest so a snapshot produced here is
#: comparable to it field by field. "public domain" is the repository's own statement.
PUBLISHER: Final = "unitedstates project (community-maintained, public domain)"

#: `SourceKind.PUBLIC_DATASET` on the spine side. The vocabulary is closed there because
#: it drives acceptance policy (SPEC §5.4) — a statute and a community dataset are not
#: interchangeable evidence — so this string must match one of its members exactly.
SOURCE_KIND: Final = "public_dataset"

#: The sidecar filename the spine's loader requires. Hard-coded on both sides with no
#: shared constant, for the reason the module docstring gives.
MANIFEST_NAME: Final = "intake-manifest.json"

#: The symlink an operator (or `spine intake`) points at. Repointed atomically.
CURRENT_LINK: Final = "current"

#: Every file is a snapshot of one branch at one instant, with no upstream window.
WINDOW: Final = (
    "a single snapshot of branch `main` taken at retrieved_at; the repository publishes "
    "no coverage window, so there is no interval this file claims to cover"
)


# ── the error body raw.githubusercontent.com actually serves ──────────────────
#
# MEASURED 2026-10-09, four ways (missing file, typo'd filename, missing repo, missing
# branch): HTTP **404**, `content-type: text/plain; charset=utf-8`, 14 bytes of
# `404: Not Found`. So unlike `clerk.house.gov` — which serves a well-formed,
# correctly-typed, HTTP-**200** error page for any nonexistent roll — this host's status
# code happens to be honest.
#
# The marker is in `reject_substrings` anyway, and that is the point of the discipline:
# the policy validates CONTENT. If a CDN edge, a proxy, or a future GitHub change ever
# serves that body with a 200, the content check rejects it and the status code never
# gets a vote.
NOT_FOUND_MARKER: Final = b"404: Not Found"


# ── record counting, done on the BYTES and not on a parse ─────────────────────
#
# WHY NOT `yaml.safe_load`. Two reasons, and the second is the real one.
#
# (a) `pyyaml` is not a dependency of this package. The container image installs only
#     what `pyproject.toml` declares, so adding a parse here means adding a runtime
#     dependency to the ingestion plane for a count.
#
# (b) ADR-0012 §1: stone accumulates NO assumptions. A parse is a schema assumption, and
#     a schema assumption belongs at bronze. `record_count` is a declaration about the
#     BYTES — "this file contains N top-level items" — and counting top-level sequence
#     markers is exactly that statement and no more. The spine's adapter does the parsing,
#     which is where a YAML error should surface.
#
# VERIFIED against the three committed seed files: 49 / 3,895 / 539 — byte-identical to
# the counts the hand-made seed manifest declares.

#: A top-level YAML sequence item: `- ` at column zero.
_TOP_LEVEL_ITEM: Final = re.compile(rb"^- ", re.MULTILINE)
#: A top-level YAML mapping key: `SSAF:` at column zero. The membership file is a mapping
#: of committee id -> roster, not a sequence.
#:
#: THE TRAILING `(?:[ \t].*)?` IS NOT COSMETIC, and the first version of this pattern did
#: not have it. Two of the 230 rosters are published INLINE AND EMPTY —
#: `SSCM39: []` and `SSJU27: []`, at lines 2691 and 5245 of the committed seed file — so a
#: `^KEY:$`-anchored pattern counted 228 and reported 179 subcommittee rosters where the
#: hand-written seed manifest says 230 and 181. Undercounting by two is exactly the error
#: class this package exists to prevent: a published empty roster means "the publisher
#: listed nobody", which ADR-0014 requires render as UNKNOWN, and the spine's own adapter
#: raises an `empty_roster` finding for these two keys by name. Dropping them from the
#: count would have turned two explicit statements into two absences.
_TOP_LEVEL_KEY: Final = re.compile(rb"^([A-Za-z0-9]+):(?:[ \t].*)?$", re.MULTILINE)
#: A roster row. `- name: ` at column zero, which in the membership file is one member.
_ROSTER_ROW: Final = re.compile(rb"^- name: ", re.MULTILINE)
#: An item nested one level under a top-level item: `  - ` at column two. In
#: `committees-current.yaml` this is a subcommittee, and VERIFIED there are 181 of them
#: (161 beginning `name:` and 20 beginning `thomas_id:`), which equals the 230 rosters in
#: the membership file minus its 49 parent-committee keys.
_NESTED_ITEM: Final = re.compile(rb"^  - ", re.MULTILINE)


def _count(pattern: re.Pattern[bytes], content: bytes) -> int:
    return sum(1 for _ in pattern.finditer(content))


def _count_committees(content: bytes) -> int:
    return _count(_TOP_LEVEL_ITEM, content)


def _count_membership_rows(content: bytes) -> int:
    return _count(_ROSTER_ROW, content)


def _count_legislators(content: bytes) -> int:
    return _count(_TOP_LEVEL_ITEM, content)


def _describe_committees(content: bytes) -> str:
    parents = _count_committees(content)
    subcommittees = _count(_NESTED_ITEM, content)
    return (
        f"all {parents} parent committees published in this file; the {subcommittees} "
        f"nested subcommittees are present in the bytes and are NOT read by the adapter"
    )


def _describe_membership(content: bytes) -> str:
    rosters = {key.group(1) for key in _TOP_LEVEL_KEY.finditer(content)}
    parent_keys = {key for key in rosters if len(key) == 4}
    rows = _count_membership_rows(content)
    parent_rows = _count_rows_under(content, parent_keys)
    return (
        f"all {len(rosters)} rosters published in this file; the adapter reads only the "
        f"{len(parent_keys)} four-character parent-committee keys ({parent_rows:,} of "
        f"{rows:,} rows) and leaves the {len(rosters) - len(parent_keys)} subcommittee "
        f"rosters unread"
    )


def _count_rows_under(content: bytes, keys: set[bytes]) -> int:
    """Roster rows belonging to one of `keys`.

    Reproduces the figure the hand-made seed manifest quotes ("1,340 of 3,895 rows") from
    the bytes rather than copying the number, so the sentence cannot go stale while the
    file changes under it.
    """
    rows = 0
    current: bytes | None = None
    for line in content.split(b"\n"):
        key = _TOP_LEVEL_KEY.match(line)
        if key is not None:
            current = key.group(1)
            continue
        if line.startswith(b"- name: ") and current is not None and current in keys:
            rows += 1
    return rows


def _describe_legislators(content: bytes) -> str:
    return (
        f"all {_count_legislators(content)} current members published in this file; "
        f"historical members are in the separate legislators-historical.yaml, which was "
        f"not retrieved"
    )


# ── the source declarations ───────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class SourceFile:
    """One file this source publishes, and everything needed to judge its bytes.

    `min_records` has NO DEFAULT for the same reason `population_scope` has none on an
    `Observation`: a defaulted floor is a completeness claim nobody made.
    """

    source_key: str
    local_path: str
    name: str
    content_policy: ContentPolicy
    #: The lowest record count that is still plausibly this file. Below it, publishing is
    #: refused — see refusal 2 in the module docstring.
    min_records: int
    #: What the bytes measured when the policy numbers were chosen. Recorded so a reader
    #: can see the margin instead of guessing at the floor's provenance.
    measured_bytes: int
    count_records: Callable[[bytes], int]
    describe_scope: Callable[[bytes], str]

    @property
    def url(self) -> str:
        return f"{RAW_BASE}/{self.local_path}"


#: The three files, in the order the manifest declares them — which is the order the
#: committed seed uses, so a diff between the two is readable.
#:
#: `min_bytes` floors are far above the 14-byte `404: Not Found` body and far below the
#: measured sizes. `require_substrings` is the load-bearing field in each: it is a
#: structural marker that a wrong-document response cannot accidentally contain.
SOURCES: Final[tuple[SourceFile, ...]] = (
    SourceFile(
        source_key="congress-committees-current",
        local_path="committees-current.yaml",
        name="unitedstates/congress-legislators - committees-current.yaml",
        content_policy=ContentPolicy(
            min_bytes=4096,
            require_substrings=(b"- type: ", b"\n  thomas_id: ", b"\n  name: "),
            reject_substrings=(NOT_FOUND_MARKER,),
        ),
        # MEASURED 49 standing committees. 40 is below any plausible real roster and far
        # above a stub; a drop past it is a restructure a human has to look at.
        min_records=40,
        measured_bytes=63_366,
        count_records=_count_committees,
        describe_scope=_describe_committees,
    ),
    SourceFile(
        source_key="congress-committee-membership-current",
        local_path="committee-membership-current.yaml",
        name="unitedstates/congress-legislators - committee-membership-current.yaml",
        content_policy=ContentPolicy(
            min_bytes=4096,
            require_substrings=(b"\n- name: ", b"\n  bioguide: ", b"\n  party: "),
            reject_substrings=(NOT_FOUND_MARKER,),
        ),
        # MEASURED 3,895 roster rows across 230 rosters.
        min_records=3_000,
        measured_bytes=292_419,
        count_records=_count_membership_rows,
        describe_scope=_describe_membership,
    ),
    SourceFile(
        source_key="congress-legislators-current",
        local_path="legislators-current.yaml",
        name="unitedstates/congress-legislators - legislators-current.yaml",
        content_policy=ContentPolicy(
            min_bytes=65_536,
            require_substrings=(b"- id:\n", b"\n    bioguide: ", b"\n  terms:\n"),
            reject_substrings=(NOT_FOUND_MARKER,),
        ),
        # MEASURED 539 current members: 535 voting seats plus delegates. 500 is below any
        # real sitting Congress and above any truncation.
        min_records=500,
        measured_bytes=1_081_187,
        count_records=_count_legislators,
        describe_scope=_describe_legislators,
    ),
)

#: A JSON array of commits. `"commit"` and `"committer"` are the two keys this module
#: actually reads, so requiring them is requiring the document to be what it is for.
#: GitHub's rate-limit refusal is a 403 and is caught by `FindingKind.THROTTLED` before
#: content validation ever runs; the marker is listed so that a 200-wrapped variant is
#: also rejected.
GITHUB_COMMITS: Final = ContentPolicy(
    min_bytes=16,
    require_substrings=(b'"commit"', b'"committer"', b'"sha"'),
    reject_substrings=(b"API rate limit exceeded", NOT_FOUND_MARKER),
)

#: The commit lookup's completeness pair. `per_page=1` means this is NOT the history.
COMMIT_SCOPE: Final = (
    "the single most recent commit touching this path on branch `main`; per_page=1, so "
    "this is deliberately NOT the commit history and no claim is made about earlier commits"
)
COMMIT_WINDOW: Final = "the most recent commit only"


# ── as_of ─────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class CommitDate:
    """The publisher's last edit to one path, or why we do not know it.

    `value is None` and a populated `note` is a legitimate, expected outcome. It is NOT
    an error state, and it is not the same statement as "the source publishes no date" —
    which is why the note travels with it into the manifest.
    """

    value: date | None
    note: str
    commit_sha: str | None = None


def last_commit_date(
    acquirer: Acquirer,
    store: ArtifactStore,
    *,
    path: str,
) -> CommitDate:
    """The committer date of the most recent commit touching `path`, via the GitHub API.

    Goes through `Acquirer`, not `httpx` directly, so the lookup is subject to the same
    politeness gate and lands in the same stone log as every other request: the API
    response is archived content-addressed, and the `as_of` in the manifest is therefore
    backed by bytes someone can re-read.

    **The 304 path reads the PRIOR artifact out of the store.** A conditional hit returns
    no body, so without this the second day's `as_of` would be unknown for a file that
    had not changed — the exact case where it is most knowable. `cached.artifact_digest`
    plus a content-addressed store is what makes "unchanged" usable rather than merely
    recorded.
    """
    url = COMMITS_URL.format(path=path)
    result = acquirer.fetch(
        url,
        population_scope=COMMIT_SCOPE,
        window=COMMIT_WINDOW,
        content_policy=GITHUB_COMMITS,
    )

    if result.outcome is Outcome.WITHHELD:
        assert result.finding is not None  # FetchResult.__post_init__ guarantees it
        return CommitDate(
            value=None,
            note=(
                f"as_of is null because the commit lookup WITHHELD "
                f"[{result.finding.kind.value}]: {result.finding.detail}. This is NOT the "
                f"same statement as 'the source publishes no currency date' — it means we "
                f"could not read the one it does publish. Recorded in the finding log."
            ),
        )

    assert result.observation is not None
    digest = result.observation.artifact_digest
    if digest is None:  # pragma: no cover - an observation here always names an artifact
        return CommitDate(value=None, note="as_of is null: the commit lookup named no artifact")

    try:
        payload = json.loads(store.get(digest))
    except (OSError, json.JSONDecodeError) as exc:
        return CommitDate(
            value=None,
            note=f"as_of is null: the archived commit response could not be read back: {exc}",
        )

    return _commit_date_from(payload, url=url, digest=digest)


def _commit_date_from(payload: Any, *, url: str, digest: str) -> CommitDate:
    """Pull the committer date out of a commits-list response, or refuse to guess.

    Every branch that cannot find the date returns `None` with a reason. None of them
    substitutes `now`, the retrieval date, or a parsed fragment — a wrong `as_of` is worse
    than a null one, because a null is visible as a gap and a wrong date is not.
    """
    if not isinstance(payload, list) or not payload:
        return CommitDate(
            value=None, note="as_of is null: the commits response was not a non-empty JSON array"
        )
    head = payload[0]
    if not isinstance(head, dict):
        return CommitDate(value=None, note="as_of is null: commits[0] was not an object")
    commit = head.get("commit")
    committer = commit.get("committer") if isinstance(commit, dict) else None
    raw = committer.get("date") if isinstance(committer, dict) else None
    if not isinstance(raw, str):
        return CommitDate(
            value=None,
            note="as_of is null: commits[0].commit.committer.date was absent or not a string",
        )
    try:
        instant = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return CommitDate(value=None, note=f"as_of is null: {raw!r} is not an ISO-8601 instant")
    if instant.tzinfo is None:
        # A naive instant would make the DATE depend on the reader's zone, which is
        # exactly the ambiguity the spine refuses `retrieved_at` for.
        return CommitDate(value=None, note=f"as_of is null: {raw!r} carries no time zone")

    sha = head.get("sha") if isinstance(head.get("sha"), str) else None
    return CommitDate(
        value=instant.astimezone(UTC).date(),
        commit_sha=sha,
        note=(
            f"as_of is the committer date of the most recent commit touching this path on "
            f"branch `main` (sha {sha}, {instant.astimezone(UTC).isoformat()}), read from "
            f"{url} and archived at eco://sha256/{digest}. It is the publisher's own "
            f"statement that nothing in this file changed after that instant; it is NOT an "
            f"editorial 'current as of' date, because the repository publishes none. The "
            f"lookup runs BEFORE the content fetch, so if upstream committed in between, "
            f"this UNDERSTATES how current the bytes are and never overstates it."
        ),
    )


# ── acquisition ───────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class AcquiredFile:
    """One file, acquired, with everything the manifest entry needs.

    Exists so the Dagster asset that fetches and the one that publishes exchange a value
    rather than a side effect — which is what lets the publish step be tested with no
    network and no Dagster.
    """

    source: SourceFile
    content_sha256: str
    retrieved_at: datetime
    record_count: int
    population_scope: str
    as_of: date | None
    as_of_note: str
    outcome: Outcome

    def to_payload(self) -> dict[str, Any]:
        """A JSON-able form, for crossing a Dagster asset boundary.

        The assets exchange THIS and not an `AcquiredFile`, because an `AcquiredFile`
        reaches a `SourceFile`, which holds `Callable` fields and a `ContentPolicy`. Those
        pickle today and would keep pickling right up until someone replaced a
        module-level counter with a lambda, at which point the failure would be a Dagster
        IO-manager error with no connection to the edit that caused it. A dict of scalars
        cannot acquire that problem.
        """
        return {
            "source_key": self.source.source_key,
            "content_sha256": self.content_sha256,
            "retrieved_at": self.retrieved_at.astimezone(UTC).isoformat(),
            "record_count": self.record_count,
            "population_scope": self.population_scope,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
            "as_of_note": self.as_of_note,
            "outcome": self.outcome.value,
        }

    @classmethod
    def from_payload(
        cls, payload: dict[str, Any], *, sources: Sequence[SourceFile]
    ) -> AcquiredFile:
        """Rebuild one from `to_payload`, resolving the declaration by key.

        Resolving by key rather than by position means an upstream asset whose payload
        predates a change to `SOURCES` fails loudly on the lookup instead of silently
        pairing one file's bytes with another file's policy.
        """
        key = str(payload["source_key"])
        matches = [s for s in sources if s.source_key == key]
        if not matches:
            raise AcquisitionError(
                f"the acquisition payload names source_key {key!r}, which is not in "
                f"SOURCES ({[s.source_key for s in sources]}). Refusing to guess which "
                f"declaration it belongs to."
            )
        raw_as_of = payload["as_of"]
        return cls(
            source=matches[0],
            content_sha256=str(payload["content_sha256"]),
            retrieved_at=datetime.fromisoformat(str(payload["retrieved_at"])),
            record_count=int(payload["record_count"]),
            population_scope=str(payload["population_scope"]),
            as_of=None if raw_as_of is None else date.fromisoformat(str(raw_as_of)),
            as_of_note=str(payload["as_of_note"]),
            outcome=Outcome(str(payload["outcome"])),
        )

    @property
    def dedup_key(self) -> str:
        """What makes two acquisitions of this file the same snapshot input.

        The digest AND the as_of. Not the retrieval time: re-confirming the same bytes
        must not mint a new snapshot, or an unchanging source would accrue one 1.4MB
        directory a day for a payload that did not change.
        """
        return f"{self.source.source_key}\t{self.content_sha256}\t{self.as_of or 'null'}"


class AcquisitionError(RuntimeError):
    """Raised when no snapshot may be published. Carries the findings that explain it."""

    def __init__(self, message: str, findings: Sequence[Finding] = ()) -> None:
        super().__init__(message)
        self.findings = tuple(findings)


def acquire(
    acquirer: Acquirer,
    store: ArtifactStore,
    *,
    sources: Sequence[SourceFile] = SOURCES,
    read_as_of: bool = True,
) -> tuple[tuple[AcquiredFile, ...], tuple[FetchResult, ...]]:
    """Fetch every file, resolving `as_of` first. Returns what was acquired, and the raw
    results so the caller can apply `scan_is_complete`.

    Does NOT raise on a withheld fetch — the finding is already in the finding log by the
    time this returns, and the caller decides what an incomplete scan means. `publish`
    refuses; a future caller might retry. Mixing the decision into the acquisition is how
    a retry policy ends up buried in a fetch loop.

    `read_as_of=False` exists for one purpose: `test_congress_legislators.py` exercises
    the publish path without a second MockTransport route per file. It is not a
    configuration knob and nothing in `definitions.py` passes it.
    """
    acquired: list[AcquiredFile] = []
    results: list[FetchResult] = []

    for source in sources:
        # BEFORE the content fetch. See the AS_OF section of the module docstring.
        commit = (
            last_commit_date(acquirer, store, path=source.local_path)
            if read_as_of
            else CommitDate(value=None, note="as_of is null: the commit lookup was not run")
        )

        result = acquirer.fetch(
            source.url,
            # The FETCH's completeness pair, which is a different statement from the
            # manifest's: this request claims to have retrieved the whole of one file and
            # claims nothing about any other file in the repository. The manifest's
            # `population_scope` — counts of committees, rosters, members — is computed
            # from the bytes and cannot be known before they arrive, so putting it here
            # would mean either a placeholder in the observation log or a second pass
            # rewriting it. An observation is never rewritten.
            population_scope=(
                f"the whole of {source.local_path} as published on branch `main`; this "
                f"fetch claims nothing about any other file in the repository"
            ),
            window=WINDOW,
            content_policy=source.content_policy,
        )
        results.append(result)
        if result.outcome is Outcome.WITHHELD:
            continue

        assert result.observation is not None
        digest = result.observation.artifact_digest
        assert digest is not None, "a non-withheld observation always names its artifact"
        content = store.get(digest)
        acquired.append(
            AcquiredFile(
                source=source,
                content_sha256=digest,
                retrieved_at=result.observation.retrieved_at,
                record_count=source.count_records(content),
                population_scope=source.describe_scope(content),
                as_of=commit.value,
                as_of_note=commit.note,
                outcome=result.outcome,
            )
        )

    return tuple(acquired), tuple(results)


# ── publication ───────────────────────────────────────────────────────────────


def snapshot_id(files: Sequence[AcquiredFile]) -> str:
    """A content address for the SET of files, 16 hex chars.

    Keyed on every `(source_key, content_sha256, as_of)` triple, sorted. Two consequences,
    both intended:

      * an unchanged poll resolves to the SAME directory, so the daily schedule does not
        accrue a 1.4MB copy per day of a file that changes 0.258% of the time;
      * a changed `as_of` over identical bytes DOES mint a new directory, because the
        manifest it would write is a different declaration.
    """
    if not files:
        raise ValueError("a snapshot id over zero files addresses nothing")
    joined = "\n".join(sorted(f.dedup_key for f in files))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class PublishedSnapshot:
    """Where the snapshot landed, and whether this run created it."""

    directory: Path
    snapshot_id: str
    #: False when an identical snapshot was already on disk. The dedup evidence.
    created: bool
    current: Path
    manifest_path: Path


def manifest_document(files: Sequence[AcquiredFile]) -> dict[str, Any]:
    """The `intake-manifest.json` body, in exactly the shape `spine intake` consumes.

    THE KEY SET IS CLOSED ON THE READING SIDE. `catalyst_spine.infrastructure.intake
    .snapshot._entry` rejects any entry key outside its REQUIRED_KEYS + NULLABLE_KEYS +
    `{"notes"}`, "so a typo is an error rather than a silently ignored field". Adding a
    field here without adding it there is therefore a hard intake failure, not a
    degradation — which is the right failure, and is why the shape is pinned by a test.

    `as_of` is always PRESENT and may be `null`: the spine refuses an OMITTED `as_of`
    specifically so that "the author looked and there is no such date" cannot be confused
    with "nobody asked".
    """
    return {
        "notes": (
            f"Written by congress_wtf.congress_legislators for source {SOURCE_ID}. The "
            f"bytes are content-addressed in the stone store and every digest below was "
            f"recomputed from the file on disk after it was written. ADR-0013 §5: this is "
            f"a PUBLISHED ARTIFACT — congress-wtf wrote it, the spine pulls it and "
            f"hash-verifies it, and neither package imports the other."
        ),
        "snapshots": [_manifest_entry(f) for f in files],
    }


def _manifest_entry(acquired: AcquiredFile) -> dict[str, Any]:
    return {
        "source_key": acquired.source.source_key,
        "publisher": PUBLISHER,
        "name": acquired.source.name,
        "url": acquired.source.url,
        "local_path": acquired.source.local_path,
        "source_kind": SOURCE_KIND,
        "content_sha256": acquired.content_sha256,
        "retrieved_at": acquired.retrieved_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "as_of": acquired.as_of.isoformat() if acquired.as_of is not None else None,
        "record_count": acquired.record_count,
        "population_scope": acquired.population_scope,
        "window": WINDOW,
        "notes": acquired.as_of_note,
    }


def publish(
    root: Path | str,
    files: Sequence[AcquiredFile],
    store: ArtifactStore,
    *,
    results: Sequence[FetchResult] = (),
    expected: Sequence[SourceFile] = SOURCES,
) -> PublishedSnapshot:
    """Write the snapshot directory and repoint `current`, or refuse and explain why.

    Refuses, in this order, before touching the filesystem:

      1. any withheld fetch in `results` — `scan_is_complete` is the gate;
      2. any expected `source_key` missing from `files`;
      3. any file whose record count is below its declared floor.

    Each refusal raises `AcquisitionError`. Nothing is written on any of them, so the
    PREVIOUSLY published snapshot stays intact and `current` keeps pointing at it: the
    spine goes on consuming the last snapshot that verified rather than a fresh partial
    one. A stale-but-complete snapshot is a knowable state; a partial one is not.
    """
    if results and not scan_is_complete(results):
        withheld = [r.finding for r in results if r.finding is not None]
        raise AcquisitionError(
            f"{len(withheld)} of {len(results)} fetch(es) withheld, so NO snapshot is "
            f"published. A directory missing one of the three files is not a partial "
            f"snapshot, it is a partial READ, and the adapter needs all three keys. The "
            f"previously published snapshot (if any) is untouched: "
            + "; ".join(f"[{f.kind.value}] {f.request_url} — {f.detail}" for f in withheld),
            findings=withheld,
        )

    acquired_keys = {f.source.source_key for f in files}
    missing = [s.source_key for s in expected if s.source_key not in acquired_keys]
    if missing:
        raise AcquisitionError(
            f"the snapshot would omit {missing}, which the adapter requires by name. "
            f"Publishing nothing rather than a directory that reads as 'these keys do not "
            f"exist upstream'."
        )

    short = [
        f"{f.source.source_key}: {f.record_count} records, below the declared floor of "
        f"{f.source.min_records} (measured {f.source.measured_bytes:,} bytes at "
        f"declaration time)"
        for f in files
        if f.record_count < f.source.min_records
    ]
    if short:
        raise AcquisitionError(
            "refusing to publish a snapshot whose record counts are implausible — a "
            "truncation or an upstream restructure, and both must stop the pipeline "
            "rather than hand the spine a file that reads as mass absence: " + "; ".join(short)
        )

    identifier = snapshot_id(files)
    base = Path(root) / SOURCE_ID
    directory = base / identifier
    manifest_path = directory / MANIFEST_NAME
    current = base / CURRENT_LINK

    if manifest_path.is_file():
        # DEDUP. Identical digests and identical as_of values resolve to this same
        # directory, so there is nothing to write. `retrieved_at` inside it therefore
        # records the FIRST retrieval that produced these exact bytes — which is the
        # correct provenance for the bytes. Every later confirmation is a line in the
        # observation log, which is where "unchanged since" belongs.
        _point_current_at(current, identifier)
        return PublishedSnapshot(
            directory=directory,
            snapshot_id=identifier,
            created=False,
            current=current,
            manifest_path=manifest_path,
        )

    base.mkdir(parents=True, exist_ok=True)
    # Staged under a pid-qualified name and moved in one `os.replace`, so a crash mid-write
    # cannot leave a directory whose manifest describes files that are not all there yet.
    staging = base / f".staging-{os.getpid()}-{identifier}"
    if staging.exists():  # pragma: no cover - a prior crash in this same pid
        _remove_tree(staging)
    staging.mkdir(parents=True)

    try:
        for acquired in files:
            content = store.get(acquired.content_sha256)
            target = staging / acquired.source.local_path
            target.write_bytes(content)
            # VERIFY ON WRITE-BACK, from the file and not from the buffer. The spine
            # hash-verifies with HARD FAILURE on read, and discovering a bad write there
            # means an operator debugging a digest mismatch against a manifest this code
            # already had the information to refuse.
            written = digest_bytes(target.read_bytes())
            if written != acquired.content_sha256:
                raise AcquisitionError(
                    f"{target} hashes to {written} but the stone store addressed it as "
                    f"{acquired.content_sha256}. Refusing to publish bytes whose provenance "
                    f"is now unknown."
                )
        (staging / MANIFEST_NAME).write_text(
            json.dumps(manifest_document(files), indent=2, sort_keys=False) + "\n",
            encoding="utf-8",
        )
        os.replace(staging, directory)
    except BaseException:
        _remove_tree(staging)
        raise

    _point_current_at(current, identifier)
    return PublishedSnapshot(
        directory=directory,
        snapshot_id=identifier,
        created=True,
        current=current,
        manifest_path=manifest_path,
    )


def _point_current_at(current: Path, identifier: str) -> None:
    """Repoint `current` atomically, or leave a plain file naming the target.

    `os.replace` over a symlink is atomic, so a reader either sees the old snapshot or
    the new one and never a missing link. The fallback matters: a Windows checkout and
    some container filesystems refuse `symlink`, and a pipeline that crashed on the
    bookkeeping link after publishing a verified snapshot would be reporting failure for
    work that succeeded.
    """
    staging = current.with_name(f"{current.name}.{os.getpid()}.partial")
    staging.unlink(missing_ok=True)
    try:
        staging.symlink_to(identifier, target_is_directory=True)
    except (OSError, NotImplementedError):
        staging.write_text(identifier + "\n", encoding="utf-8")
    os.replace(staging, current)


def _remove_tree(path: Path) -> None:
    """Delete a staging directory. One level deep is all `publish` ever creates."""
    if not path.exists():
        return
    for child in sorted(path.iterdir(), reverse=True):
        if child.is_dir():
            _remove_tree(child)
        else:
            child.unlink()
    path.rmdir()


__all__ = [
    "COMMITS_URL",
    "CURRENT_LINK",
    "GITHUB_COMMITS",
    "MANIFEST_NAME",
    "NOT_FOUND_MARKER",
    "PUBLISHER",
    "RAW_BASE",
    "SOURCES",
    "SOURCE_ID",
    "SOURCE_KIND",
    "WINDOW",
    "AcquiredFile",
    "AcquisitionError",
    "CommitDate",
    "PublishedSnapshot",
    "SourceFile",
    "acquire",
    "last_commit_date",
    "manifest_document",
    "publish",
    "snapshot_id",
]
