"""The stone layer — content-addressed storage for raw HTTP responses.

ADR-0008 and ADR-0013 §2. One protocol, two implementations: the local filesystem
one is v0, the S3/MinIO one arrives at P1 and is a **copy, not a migration**,
because the key layout and the ref format are identical in both.

Three rules carry most of the value:

1. **The key is the content hash.** An unchanged re-fetch is a new *observation* of
   an existing artifact, not a second artifact. So dedup is free, storage grows with
   change rather than poll frequency, and "unchanged for six weeks" becomes a
   recorded fact rather than an absence.

2. **Digest the decoded representation, not the wire bytes.** A wire-byte digest is
   a function of `Accept-Encoding` and whatever CDN is in front, so it is not
   stable across fetches that returned identical content.

3. **Immutability is a property of the key layout**, never of a bucket setting.
   Upstream asserts "MinIO versioning preserves history" in two comments and never
   enables it; the only bucket creation is a bare `mc mb`.

And two rules about the LOGS, which is where the data actually accrues:

4. **The observation log is plain append-only JSONL, never compressed.** See
   `record_observation` for the measurement that forced this.

5. **A retrieval failure is a `Finding` in `findings/`, never an `Observation` in
   `observations/`.** ABSENCE MAY ONLY EVER WITHHOLD, NEVER GRANT: a reader must be
   able to tell "no record exists" from "we could not retrieve it", and the only way
   to guarantee that is to make them different records in different files.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Protocol, runtime_checkable

import zstandard

#: Below this, compression costs more than it saves.
COMPRESS_THRESHOLD_BYTES = 4096

#: The sha256 of zero bytes. A perfectly real digest, and never a real document.
#:
#: This constant exists because minting a ref over it is the exact defect it guards:
#: a 304, a connection reset mid-body, or an error page the caller forgot to check
#: all arrive as `b""` at some call site, and `artifact_ref(digest_bytes(b""))`
#: cheerfully returns `eco://sha256/e3b0c442...`. That ref content-addresses
#: *nothing*, and once it is in an evidence record a retrieval failure has become
#: indistinguishable from a real, empty document — which is defect class 5 above
#: with a one-line cause.
EMPTY_SHA256: Final = hashlib.sha256(b"").hexdigest()

#: Observation and finding logs are plain JSONL. The suffix is a constant because
#: three call sites glob for it (the CLI, the readers below, and the tests) and a
#: literal in each is how `.jsonl.gz` outlived the gzip it named.
LOG_SUFFIX: Final = ".jsonl"


def _require_digest(digest: str, *, what: str) -> str:
    """Validate a sha256 hex digest, refusing the digest of nothing.

    Shared by `cas_key` and `artifact_ref` so the empty-body guard cannot hold on
    one path and not the other.
    """
    if len(digest) != 64:
        raise ValueError(f"expected a 64-char sha256 hex digest, got {len(digest)}")
    if digest == EMPTY_SHA256:
        raise ValueError(
            f"refusing to {what} the sha256 of zero bytes ({EMPTY_SHA256[:16]}...). "
            "A zero-byte body is a non-response — a 304, a reset connection, or an "
            "error the caller did not check. Content-addressing it makes a retrieval "
            "failure indistinguishable from a real, empty document. Record a Finding."
        )
    return digest


def cas_key(digest: str, *, compressed: bool) -> str:
    """Content-addressed key: `cas/sha256/<h0h1>/<h2h3>/<hex>[.zst]`.

    The two two-character fan-out levels keep any one directory to a few thousand
    entries on a filesystem and keep S3 listings from degenerating.
    """
    _require_digest(digest, what="build a key for")
    suffix = ".zst" if compressed else ""
    return f"cas/sha256/{digest[0:2]}/{digest[2:4]}/{digest}{suffix}"


def artifact_ref(digest: str) -> str:
    """The logical reference the spine stores in `EvidenceRecord.artifact_ref`.

    Deliberately `eco://`, never `s3://` or a filesystem path: the ref must not
    encode where the bytes currently live, or every stored evidence record breaks
    when storage moves. ADR-0013 §5(b) also depends on this — the spine holds the
    ref and the digest but does not resolve them for ordinary operation.

    Refuses the digest of zero bytes. A content reference is a claim that bytes
    exist; there is no honest ref for a non-response.
    """
    _require_digest(digest, what="mint a content reference for")
    return f"eco://sha256/{digest}"


def digest_bytes(decoded: bytes) -> str:
    """sha256 of the DECODED representation. See rule 2 above."""
    return hashlib.sha256(decoded).hexdigest()


@dataclass(frozen=True, slots=True)
class Observation:
    """One fetch THAT RETURNED SOMETHING. The artifact is the bytes; this is the act
    of retrieving them.

    An unchanged response produces a new Observation against an existing artifact —
    which is the whole reason the two are separate records.

    An Observation is a positive record: it asserts that at `retrieved_at` the source
    served this content. A fetch that returned nothing usable is therefore NOT an
    Observation; it is a `Finding`. Recording a failure here would let a reader count
    observations and conclude the source was polled successfully.
    """

    #: `None` only for an observation that deliberately references no artifact. In
    #: practice every Observation written today names one: a 200 names the bytes it
    #: stored, and a 304 names the PRIOR artifact it confirmed unchanged — which is
    #: what turns "unchanged for six weeks" into a recorded fact.
    artifact_digest: str | None
    request_url: str
    request_method: str
    retrieved_at: datetime
    http_status: int

    #: ADR-0008 §6: an explicit (scope, window) pair, NEVER a boolean. A boolean
    #: licenses "missing implies departed" as the default operating mode, which
    #: SPEC §12.3 and §6.2 both forbid.
    population_scope: str
    window: str | None

    response_headers: dict[str, str] = field(default_factory=dict)
    request_params: dict[str, str] = field(default_factory=dict)
    content_encoding: str | None = None
    pagination_position: str | None = None
    api_version: str | None = None
    client_version: str | None = None

    def __post_init__(self) -> None:
        # Validate HERE rather than only in `to_json`, so a bad digest fails at the
        # point it is introduced and the traceback names the caller that invented it.
        if self.artifact_digest is not None:
            _require_digest(self.artifact_digest, what="record an observation against")

    def to_json(self) -> str:
        payload: dict[str, Any] = {
            "record_type": "observation",
            "artifact_digest": self.artifact_digest,
            # Not `artifact_ref(...)` unconditionally: a digest-less observation must
            # serialise an explicit null, not a ref over nothing.
            "artifact_ref": (
                artifact_ref(self.artifact_digest) if self.artifact_digest is not None else None
            ),
            "request": {
                "url": self.request_url,
                "method": self.request_method,
                "params": self.request_params,
            },
            "response": {
                "http_status": self.http_status,
                "headers": self.response_headers,
                "content_encoding": self.content_encoding,
            },
            "retrieved_at": self.retrieved_at.astimezone(UTC).isoformat(),
            "completeness": {
                "population_scope": self.population_scope,
                "window": self.window,
            },
            "pagination_position": self.pagination_position,
            "api_version": self.api_version,
            "client_version": self.client_version,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))


class FindingKind(StrEnum):
    """Why a retrieval WITHHELD rather than granted.

    Closed, like `Layer` and for the same reason: a free-text reason field becomes a
    hundred spellings of "failed" that nothing can aggregate.
    """

    #: The request never completed — DNS, TLS, connect, read timeout, reset.
    TRANSPORT_ERROR = "transport_error"
    #: A response arrived with a status that is not a document. 4xx, 5xx, stray 3xx.
    HTTP_STATUS = "http_status"
    #: Specifically rate-limited or access-denied under load: 429, 403, 503.
    #: Separate from HTTP_STATUS because this one says *slow down*, not *not found*,
    #: and conflating them is how a 6-worker scan reported 71 of 659 votes missing
    #: when all 71 existed.
    THROTTLED = "throttled"
    #: HTTP said yes and sent zero bytes.
    EMPTY_BODY = "empty_body"
    #: HTTP said yes and sent something that is not the document we asked for —
    #: the `<xml>Error sanitizing file ...</xml>` class.
    CONTENT_REJECTED = "content_rejected"
    #: A 304 we cannot interpret because we hold no prior validator state for the
    #: URL, so there is no artifact for the "unchanged" to be unchanged FROM.
    MISSING_VALIDATOR_STATE = "missing_validator_state"


#: Findings that mean "ask again later", as opposed to "this is what the source says".
#: A scheduler may retry these; it must not retry CONTENT_REJECTED in a tight loop.
RETRYABLE_FINDINGS: Final[frozenset[FindingKind]] = frozenset(
    {FindingKind.TRANSPORT_ERROR, FindingKind.THROTTLED}
)

#: How much of a rejected body to keep in the finding. Enough to recognise an error
#: page by eye; bounded so a 94KB HTML error document cannot bloat the log.
BODY_EXCERPT_CHARS: Final = 512


@dataclass(frozen=True, slots=True)
class Finding:
    """A retrieval that produced no usable document. The negative record.

    This type exists so that "we could not retrieve it" has somewhere to go OTHER
    than the observation log. The governing invariant is **ABSENCE MAY ONLY EVER
    WITHHOLD, NEVER GRANT**: every failure mode in `FindingKind` manifests downstream
    as *fewer records*, and fewer records read as absence — as a vote that did not
    happen, a nomination that was withdrawn, a member who departed.

    A Finding carries NO `artifact_digest` and NO `artifact_ref`, and not by
    omission: there is no content to address. The absence of those keys in the
    serialised record is the mechanical difference a reader keys on.
    """

    kind: FindingKind
    request_url: str
    request_method: str
    detected_at: datetime
    #: Human-readable, specific, and safe to log. Never a credential, never a
    #: full response body.
    detail: str

    #: The same explicit pair an Observation carries, because a finding is a
    #: statement about a scope too: "the all-nine-buckets scan is incomplete".
    population_scope: str
    window: str | None

    http_status: int | None = None
    response_headers: dict[str, str] = field(default_factory=dict)
    #: The first `BODY_EXCERPT_CHARS` characters of what actually arrived. This is
    #: what lets an operator see `Error sanitizing file "roll700.xml"` a week later
    #: instead of guessing why the fetch was rejected.
    body_excerpt: str | None = None
    body_bytes: int | None = None
    client_version: str | None = None

    def to_json(self) -> str:
        payload: dict[str, Any] = {
            "record_type": "finding",
            # The explicit verb. A consumer that understands only this one key still
            # cannot mistake the record for a successful poll.
            "effect": "withheld",
            "kind": self.kind.value,
            "retryable": self.kind in RETRYABLE_FINDINGS,
            "detail": self.detail,
            "request": {
                "url": self.request_url,
                "method": self.request_method,
            },
            "response": {
                "http_status": self.http_status,
                "headers": self.response_headers,
                "body_bytes": self.body_bytes,
                "body_excerpt": self.body_excerpt,
            },
            "detected_at": self.detected_at.astimezone(UTC).isoformat(),
            "completeness": {
                "population_scope": self.population_scope,
                "window": self.window,
            },
            "client_version": self.client_version,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))


@runtime_checkable
class ArtifactStore(Protocol):
    """Stone storage. The local and S3 implementations differ only in where bytes land."""

    def put(self, decoded: bytes) -> str:
        """Store bytes, returning the sha256 hex digest. Idempotent by construction."""
        ...

    def get(self, digest: str) -> bytes:
        """Retrieve and verify. Raises on a digest mismatch — never returns bad bytes."""
        ...

    def exists(self, digest: str) -> bool: ...

    def record_observation(self, observation: Observation) -> None:
        """Append an observation. Append-only: observations are never rewritten."""
        ...

    def record_finding(self, finding: Finding) -> None:
        """Append a finding to a log that is NOT the observation log."""
        ...


class LocalArtifactStore:
    """Filesystem implementation — v0, and the P0 fixture backend.

    Uses the PRODUCTION key layout so the S3 form is a copy rather than a migration,
    and so a committed fixture tree is addressable exactly like the real store.
    """

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def _path(self, digest: str, *, compressed: bool) -> Path:
        return self.root / cas_key(digest, compressed=compressed)

    def put(self, decoded: bytes) -> str:
        if not decoded:
            # The guard has to be here and not only in `artifact_ref`, because `put`
            # is what creates the file. An empty artifact at
            # `cas/sha256/e3/b0/e3b0c442...` would make `exists()` answer True
            # forever, so the fetch is never retried and the real document is never
            # acquired — the failure becomes permanent and silent.
            raise ValueError(
                "refusing to store a zero-byte artifact. A zero-byte body is a "
                "non-response, not a document; record a Finding instead."
            )
        digest = digest_bytes(decoded)
        compressed = len(decoded) >= COMPRESS_THRESHOLD_BYTES
        target = self._path(digest, compressed=compressed)
        if target.exists():
            # Identical content already stored. Not an error and not a new artifact —
            # the caller records a new Observation instead.
            return digest
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = zstandard.ZstdCompressor(level=10).compress(decoded) if compressed else decoded
        # Write-then-rename so a crash mid-write cannot leave a truncated object at a
        # key that claims to be its own content hash.
        #
        # The temp name carries the PID so two processes storing the same new bytes
        # at the same moment cannot stage into one another's partial file. Without it
        # both write to `<digest>.zst.partial` and whichever renames second publishes
        # a file the first one was still writing — the same class of concurrent-writer
        # bug as the observation log, at a lower rate and with worse consequences,
        # since the result would be bytes at a key that does not hash to them.
        tmp = target.with_suffix(f"{target.suffix}.{os.getpid()}.partial")
        tmp.write_bytes(payload)
        tmp.replace(target)
        return digest

    def get(self, digest: str) -> bytes:
        for compressed in (True, False):
            path = self._path(digest, compressed=compressed)
            if not path.exists():
                continue
            raw = path.read_bytes()
            decoded = zstandard.ZstdDecompressor().decompress(raw) if compressed else raw
            actual = digest_bytes(decoded)
            if actual != digest:
                # Hard failure, never a warning. A content-addressed store whose
                # bytes do not match their key has lost the only property it has.
                raise OSError(
                    f"stone corruption at {path}: key claims {digest}, content is {actual}"
                )
            return decoded
        raise FileNotFoundError(f"no stone artifact for digest {digest}")

    def exists(self, digest: str) -> bool:
        return any(self._path(digest, compressed=c).exists() for c in (True, False))

    # ── the logs ──────────────────────────────────────────────────────────────

    def observation_log_path(self, day: str) -> Path:
        """`observations/<YYYY-MM-DD>.jsonl`."""
        return self.root / "observations" / f"{day}{LOG_SUFFIX}"

    def finding_log_path(self, day: str) -> Path:
        """`findings/<YYYY-MM-DD>.jsonl` — a DIFFERENT directory, deliberately.

        Two files rather than one log with a `record_type` filter, because the
        filter is the thing that gets forgotten. A consumer that reads
        `observations/` and knows nothing about findings still cannot read a
        failure as a successful poll.
        """
        return self.root / "findings" / f"{day}{LOG_SUFFIX}"

    def record_observation(self, observation: Observation) -> None:
        """Append one observation line. One file per UTC day, never revised."""
        day = observation.retrieved_at.astimezone(UTC).strftime("%Y-%m-%d")
        _append_line(self.observation_log_path(day), observation.to_json())

    def record_finding(self, finding: Finding) -> None:
        """Append one finding line, to the finding log and never to the observations."""
        day = finding.detected_at.astimezone(UTC).strftime("%Y-%m-%d")
        _append_line(self.finding_log_path(day), finding.to_json())

    def log_days(self, *, findings: bool = False) -> list[str]:
        """The UTC days for which a log exists, ascending."""
        directory = self.root / ("findings" if findings else "observations")
        if not directory.is_dir():
            return []
        return sorted(p.name.removesuffix(LOG_SUFFIX) for p in directory.glob(f"*{LOG_SUFFIX}"))

    def read_log(self, day: str, *, findings: bool = False) -> Iterator[dict[str, Any]]:
        """Parse one day's log, raising on any line that is not a record.

        **Raises rather than skipping.** A silently-dropped malformed line is one
        fewer record, and one fewer record reads downstream as absence — the exact
        failure this module's rule 5 exists to prevent. If a line is torn, that is a
        durability incident and the read must say so, loudly, naming the line.
        """
        path = self.finding_log_path(day) if findings else self.observation_log_path(day)
        with path.open("r", encoding="utf-8") as fh:
            for number, line in enumerate(fh, start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise OSError(
                        f"malformed record at {path}:{number} — the append-only log is "
                        f"torn and this read is NOT a complete picture of the day: {exc}"
                    ) from exc
                if not isinstance(record, dict):
                    raise OSError(f"non-object record at {path}:{number}")
                yield record


def _append_line(path: Path, line: str) -> None:
    """Atomically append one line to a plain JSONL log.

    **PLAIN JSONL, NOT GZIP, AND THE MEASUREMENT IS THE WHOLE ARGUMENT.**

    This was `gzip.open(path, "at")`. MEASURED, 8 processes x 50 appends to one
    per-UTC-day log, spawn-start, four trials:

        gzip  : a full read raises `Error -3 while decompressing data: invalid
                block type` in 4/4 trials. 0 of 400 records recoverable by a full
                read; line-by-line salvage got 1, 13, 7 and 5 before aborting.
        jsonl : 400 of 400 recovered, 4/4 trials.

    WHY gzip cannot work here. Every `gzip.open(..., "at")` writes a fresh gzip
    MEMBER — its own 10-byte header, deflate stream and 8-byte trailer. Concurrent
    appenders interleave those members' bytes, and a torn member is not a lost line
    but an unreadable *stream*: the decompressor hits a header where it expected a
    deflate block and stops. One racing writer therefore destroys the whole day,
    including every record written before it.

    The compression also bought far less than its name suggests at this granularity:
    the same 400 records measured 121,547 bytes as interleaved gzip members against
    219,520 bytes of plain JSONL — a 1.8x ratio, not the ~8x a single gzip stream
    over homogeneous JSON would give, because per-member headers and un-shared
    dictionaries dominate when each line is its own member. 1.8x is not a rate worth
    one unreadable day, let alone the whole file.

    WHY THIS FILE IS THE ONE THAT MATTERS. Content addressing dedupes artifact
    bytes, so the observation log is the thing that actually accrues. MEASURED:
    `legislators-current.yaml` changed in 23 of 8,928 hourly slots over 372 days
    (0.258%), so hourly polling yields ~23 artifacts a year against ~8,760
    observations. The log is the primary asset.

    The price, measured rather than estimated: a realistic observation line — real
    URL, real digest, the filtered header set from `fetch.RECORDED_HEADERS` — is
    **673 bytes**. So one URL polled hourly costs **5.6 MiB/year** and ADR-0008's
    nine-URL hourly sweep costs **50.6 MiB/year**, uncompressed. (The audit that
    commissioned this fix put it at ~1.5 MiB/year, which would need ~180-byte
    records; the figure is low by about 3.7x. It does not change the conclusion —
    50 MiB/year is still the correct price for a log that can actually be read —
    but the honest number belongs here rather than the convenient one.)

    If the volume ever does become the binding constraint, the fix is to compress
    CLOSED days as whole single-stream files, never to compress the file still being
    appended to. A sealed day has one writer and no race.

    HOW THE APPEND IS ATOMIC. `O_APPEND` makes the seek-to-end and the write one
    indivisible operation for a regular file on a local filesystem, so N writers
    produce N whole lines in some order and never a torn one. The guarantee is
    per-`write(2)`, which is why this issues exactly ONE `os.write` for the complete
    line and refuses to loop on a short write: a second write would be a second
    append and could land after another process's line, splitting the record.

    KNOWN LIMIT, stated rather than discovered later: `O_APPEND` atomicity is a
    local-filesystem guarantee. On NFS the offset update is client-side and this
    property does not hold. If the stone root ever moves to a network mount, the
    observation log needs a different mechanism (one file per writer, or a lock) —
    not a comment claiming this one still works.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (line + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        written = os.write(fd, payload)
        if written != len(payload):
            # Deliberately not retried. A short write on a regular file means ENOSPC
            # or a signal, and the line on disk is already torn; appending the
            # remainder would append it AFTER whatever another writer put in between.
            # Raising is the only honest move — the caller must treat the record as
            # unwritten and the log as damaged.
            raise OSError(
                f"short append to {path}: wrote {written} of {len(payload)} bytes. The "
                "log now holds a torn line; this record was NOT durably recorded."
            )
        # fsync because this log IS the accruing asset (see the measurement above) and
        # it is cheap at ~9k appends a year. O_APPEND already protects against the
        # concurrent-writer corruption that motivated this function; fsync covers the
        # different and lesser risk of losing the last few lines to a machine crash.
        os.fsync(fd)
    finally:
        os.close(fd)
