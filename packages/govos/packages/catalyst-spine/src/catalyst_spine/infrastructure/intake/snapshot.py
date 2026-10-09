"""Reading a retrieved snapshot from disk, and refusing one that does not verify.

THE SPINE NEVER FETCHES. ADR-0013 §5 makes the dependency single-directional —
`congress-wtf` acquires, the spine decides — and ADR-0012 §4 puts the boundary at the
silver→gold step. So this module's input is a DIRECTORY of already-retrieved bytes plus a
declaration of where they came from, and there is no HTTP client anywhere in the package.
That is also what keeps the test suite offline without mocking anything: there is nothing
to mock.

WHY A SEPARATE `intake-manifest.json` RATHER THAN `MANIFEST.json`
────────────────────────────────────────────────────────────────

`docs/grounding/authorities/MANIFEST.json` is the grounding run's own record and it does
not carry the two fields ADR-0008 §6 requires at intake: `population_scope` and `window`.
Rather than retrofit them onto a file that documents a different activity, intake reads its
own sidecar, and the sidecar's author is the party asserting the completeness claim. The two
files coexist; neither is derived from the other.

A sidecar is also the thing a second source adds. A new adapter needs a snapshot directory
and a sidecar; it does not need a change here.

WHAT IS VERIFIED, AND WHAT A FAILURE MEANS
──────────────────────────────────────────

ADR-0008's verification outcome requires "hash-verify-on-read with hard failure", and this
is that. The declared `content_sha256` is recomputed from the bytes on disk and a mismatch
raises. It is not a warning and it does not fall back to the computed value: a snapshot
whose bytes are not the bytes someone recorded has unknown provenance, and an evidence row
pointing at unknown provenance is worse than no evidence row.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from catalyst_spine.domain.enums import SourceKind
from catalyst_spine.domain.intake import IntakeError, SourceSnapshot

#: The sidecar every snapshot directory must carry.
MANIFEST_NAME = "intake-manifest.json"

#: Every key an entry must declare. NO DEFAULTS, for the reason ADR-0012 §1 gives about
#: layer names: "a missing layer is a definition-time hard error, never a default". An
#: omitted `retrieved_at` would otherwise become "now", and an omitted `population_scope`
#: would become "complete" — the two defaults this project exists to refuse.
REQUIRED_KEYS = (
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
)

#: `as_of` is required to be PRESENT and permitted to be `null`.
#:
#: That distinction is the whole of POSTGRES_PROJECTION.md §2's "an explicit JSON null
#: literal is not confused with ... an omitted object field", applied where it matters
#: most: `"as_of": null` says the author looked and the source publishes no currency date
#: (true of all four `congress-legislators` files), while an absent key says nobody
#: considered the question. The first is evidence about the source; the second is an
#: omission, and intake refuses it.
NULLABLE_KEYS = ("as_of",)


@dataclass(frozen=True, slots=True)
class LoadedSnapshot:
    """A verified snapshot: its provenance, and the bytes it was verified against."""

    snapshot: SourceSnapshot
    path: Path
    content: bytes


def digest(content: bytes) -> str:
    """The sha256 of the DECODED file as stored on disk, lowercase hex.

    ADR-0008's verification outcome §1 is specific about which bytes: "digest the decoded
    representation, not the wire bytes — a wire-byte digest is a function of
    `Accept-Encoding` and any CDN, so it is not stable." What is on disk after a download
    is the decoded representation, so this is the right digest by construction here.
    """
    return hashlib.sha256(content).hexdigest()


def load(directory: Path) -> dict[str, LoadedSnapshot]:
    """Every snapshot the sidecar declares, verified, keyed by `source_key`.

    Returns a mapping rather than a list because an adapter asks for the files it needs by
    key and must fail loudly on a snapshot directory that does not contain them — a partial
    read is how an adapter ends up proposing claims from two different pulls.
    """
    manifest_path = directory / MANIFEST_NAME
    if not manifest_path.is_file():
        raise IntakeError(
            f"no {MANIFEST_NAME} in {directory}. A snapshot without a manifest has no "
            f"retrieval date, no digest and no completeness statement, so nothing read "
            f"from it could carry provenance. ADR-0008 §6: a batch that cannot state its "
            f"completeness is rejected at intake, not accepted as complete."
        )
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise IntakeError(f"{manifest_path} is not valid JSON: {exc}") from exc

    if not isinstance(document, Mapping):
        raise IntakeError(f"{manifest_path} must be a JSON object with a `snapshots` array")
    entries = document.get("snapshots")
    if not isinstance(entries, list) or not entries:
        raise IntakeError(f"{manifest_path} declares no `snapshots`")

    loaded: dict[str, LoadedSnapshot] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise IntakeError(f"{manifest_path} snapshots[{index}] is not an object")
        snapshot, path, content = _entry(manifest_path, directory, index, entry)
        if snapshot.source_key in loaded:
            raise IntakeError(
                f"{manifest_path} declares source_key {snapshot.source_key!r} twice. A key "
                f"identifies one file; two would make an observation's snapshot ambiguous "
                f"and therefore its observation date a guess."
            )
        loaded[snapshot.source_key] = LoadedSnapshot(snapshot=snapshot, path=path, content=content)
    return loaded


def _entry(
    manifest_path: Path,
    directory: Path,
    index: int,
    entry: Mapping[str, Any],
) -> tuple[SourceSnapshot, Path, bytes]:
    """One manifest entry, validated and verified against the bytes it names."""
    where = f"{manifest_path} snapshots[{index}]"
    missing = [key for key in REQUIRED_KEYS if key not in entry]
    if missing:
        raise IntakeError(f"{where} is missing {missing}")
    absent_nullable = [key for key in NULLABLE_KEYS if key not in entry]
    if absent_nullable:
        raise IntakeError(
            f"{where} omits {absent_nullable}. These keys must be PRESENT and may be null: "
            f"`null` records that the source publishes no such value, while omitting the key "
            f"records only that nobody asked."
        )

    unknown = sorted(set(entry) - set(REQUIRED_KEYS) - set(NULLABLE_KEYS) - {"notes"})
    if unknown:
        raise IntakeError(
            f"{where} declares unknown keys {unknown}. The manifest vocabulary is closed so "
            f"a typo is an error rather than a silently ignored field; `notes` is the one "
            f"free-text key."
        )

    local_path = str(entry["local_path"])
    if Path(local_path).is_absolute() or ".." in Path(local_path).parts:
        raise IntakeError(
            f"{where} local_path {local_path!r} must be relative to the snapshot directory "
            f"and must not escape it"
        )
    path = directory / local_path
    if not path.is_file():
        raise IntakeError(f"{where} names {path}, which does not exist")

    content = path.read_bytes()
    declared = str(entry["content_sha256"])
    actual = digest(content)
    if actual != declared:
        raise IntakeError(
            f"{where}: {path} hashes to {actual}, but the manifest declares {declared}. "
            f"ADR-0008 requires hash-verify-on-read with HARD FAILURE: these are not the "
            f"bytes anyone recorded, so their provenance is unknown and no evidence row may "
            f"cite them. Re-retrieve, or correct the manifest if the new bytes are intended."
        )

    try:
        source_kind = SourceKind(str(entry["source_kind"]))
    except ValueError as exc:
        raise IntakeError(
            f"{where}: source_kind {entry['source_kind']!r} is not one of "
            f"{[k.value for k in SourceKind]}. The vocabulary is closed because it drives "
            f"acceptance policy (SPEC §5.4) — a statute and an agency web page are not "
            f"interchangeable evidence."
        ) from exc

    snapshot = SourceSnapshot(
        source_key=str(entry["source_key"]),
        publisher=str(entry["publisher"]),
        name=str(entry["name"]),
        url=str(entry["url"]),
        local_path=local_path,
        source_kind=source_kind,
        content_sha256=declared,
        retrieved_at=_timestamp(where, entry["retrieved_at"]),
        record_count=int(entry["record_count"]),
        population_scope=str(entry["population_scope"]),
        window=str(entry["window"]),
        as_of=_as_of(where, entry["as_of"]),
    )
    return snapshot, path, content


def _timestamp(where: str, value: Any) -> datetime:
    """An ISO-8601 instant WITH a zone. Naive is refused, not localised.

    Localising to the reader's zone would make an observation date depend on where the
    import ran, which is a date nobody recorded.
    """
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise IntakeError(f"{where}: retrieved_at {value!r} is not an ISO-8601 instant") from exc
    if parsed.tzinfo is None:
        raise IntakeError(
            f"{where}: retrieved_at {value!r} carries no time zone. The day derived from it "
            f"lands in `assertions.observed_on`, and at the boundary a naive instant is "
            f"ambiguous by a whole day."
        )
    return parsed


def _as_of(where: str, value: Any) -> date | None:
    """The SOURCE's own currency date, or None when it publishes none."""
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise IntakeError(f"{where}: as_of {value!r} is not an ISO-8601 date") from exc
