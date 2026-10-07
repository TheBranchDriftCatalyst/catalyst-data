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
"""

from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import zstandard

#: Below this, compression costs more than it saves.
COMPRESS_THRESHOLD_BYTES = 4096


def cas_key(digest: str, *, compressed: bool) -> str:
    """Content-addressed key: `cas/sha256/<h0h1>/<h2h3>/<hex>[.zst]`.

    The two two-character fan-out levels keep any one directory to a few thousand
    entries on a filesystem and keep S3 listings from degenerating.
    """
    if len(digest) != 64:
        raise ValueError(f"expected a 64-char sha256 hex digest, got {len(digest)}")
    suffix = ".zst" if compressed else ""
    return f"cas/sha256/{digest[0:2]}/{digest[2:4]}/{digest}{suffix}"


def artifact_ref(digest: str) -> str:
    """The logical reference the spine stores in `EvidenceRecord.artifact_ref`.

    Deliberately `eco://`, never `s3://` or a filesystem path: the ref must not
    encode where the bytes currently live, or every stored evidence record breaks
    when storage moves. ADR-0013 §5(b) also depends on this — the spine holds the
    ref and the digest but does not resolve them for ordinary operation.
    """
    return f"eco://sha256/{digest}"


def digest_bytes(decoded: bytes) -> str:
    """sha256 of the DECODED representation. See rule 2 above."""
    return hashlib.sha256(decoded).hexdigest()


@dataclass(frozen=True, slots=True)
class Observation:
    """One fetch. The artifact is the bytes; this is the act of retrieving them.

    An unchanged response produces a new Observation against an existing artifact —
    which is the whole reason the two are separate records.
    """

    artifact_digest: str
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

    def to_json(self) -> str:
        payload: dict[str, Any] = {
            "artifact_digest": self.artifact_digest,
            "artifact_ref": artifact_ref(self.artifact_digest),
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
        tmp = target.with_suffix(target.suffix + ".partial")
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

    def record_observation(self, observation: Observation) -> None:
        # One gzipped JSONL file per UTC day. Append-only; an observation is a fact
        # about a moment and is never revised.
        day = observation.retrieved_at.astimezone(UTC).strftime("%Y-%m-%d")
        path = self.root / "observations" / f"{day}.jsonl.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "at", encoding="utf-8") as fh:
            fh.write(observation.to_json() + "\n")
