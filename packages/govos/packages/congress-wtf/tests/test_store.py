"""The stone layer's three rules, each of which upstream broke — ADR-0008, ADR-0013 §2.

1. **The key is the content hash.** An unchanged re-fetch is a new *observation* of an
   existing artifact, not a second artifact. Dedup is therefore free and storage grows
   with change rather than with poll frequency.
2. **Digest the decoded representation.** A wire-byte digest is a function of
   `Accept-Encoding` and whatever CDN is in front, so it is not stable across fetches
   that returned identical content.
3. **Immutability is a property of the KEY LAYOUT**, never of a bucket setting.
   Upstream asserts "MinIO versioning preserves history" in two comments and never
   enables it; the only bucket creation is a bare `mc mb`.

The corruption test is the one that earns its place. A content-addressed store whose
bytes do not match their key has lost the only property it has, so `get` must raise
rather than warn — and the only way to know it does is to corrupt a file on disk and
look. ADR-0013 §3 rejected two upstream IO-manager behaviours for silently preferring
a plausible answer over an error; this asserts stone does not join them.

Everything here is filesystem-only and needs no network and no database, so none of it
is marked `integration`.
"""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import zstandard

from congress_wtf.store import (
    COMPRESS_THRESHOLD_BYTES,
    EMPTY_SHA256,
    ArtifactStore,
    Finding,
    FindingKind,
    LocalArtifactStore,
    Observation,
    artifact_ref,
    cas_key,
    digest_bytes,
)

SMALL = b'{"small":true}'  # below the compression threshold
# Deliberately low-entropy so zstd genuinely shrinks it — a payload that compresses to
# MORE than its input would still be stored .zst and the test would still pass, but it
# would stop demonstrating what the threshold is for.
# Sized against COMPRESS_THRESHOLD_BYTES rather than a literal, so raising the threshold
# again cannot silently take this fixture below it and turn the compression tests into
# assertions about the uncompressed path. `test_the_large_fixture_really_is_over_the_threshold`
# is the guard; this is what keeps the guard from needing a manual edit each time.
# 12 bytes per repetition, THRESHOLD/8 repetitions → ~1.5x the threshold, whatever the
# threshold becomes. The multiplier was previously the literal `600`, which contradicted
# the paragraph above claiming the fixture was sized against the constant — true only
# because the guard test below would have caught the next threshold raise after the fact.
LARGE = b'{"nominations":[' + b'{"n":"PN1"},' * (COMPRESS_THRESHOLD_BYTES // 8) + b"]}"


@pytest.fixture
def store(tmp_path: Path) -> LocalArtifactStore:
    return LocalArtifactStore(tmp_path / "stone")


def test_the_large_fixture_really_is_over_the_threshold() -> None:
    """Keep the fixtures honest, so the compressed/uncompressed split is real."""
    assert len(SMALL) < COMPRESS_THRESHOLD_BYTES
    assert len(LARGE) >= COMPRESS_THRESHOLD_BYTES


# ── cas_key layout ────────────────────────────────────────────────────────────


def test_cas_key_layout_is_two_level_fanout() -> None:
    digest = "a" * 64
    assert cas_key(digest, compressed=False) == f"cas/sha256/aa/aa/{digest}"


def test_cas_key_fanout_uses_the_first_four_hex_characters_in_order() -> None:
    """Pin the exact slices. `[0:2]` and `[2:4]`, not `[0:2]` twice.

    Written out with distinct characters because an all-'a' digest makes the two
    identical and would let a transposed slice pass.
    """
    digest = "0123456789abcdef" * 4
    assert cas_key(digest, compressed=False) == f"cas/sha256/01/23/{digest}"


def test_cas_key_adds_zst_only_when_compressed() -> None:
    digest = "b" * 64
    assert cas_key(digest, compressed=True) == f"cas/sha256/bb/bb/{digest}.zst"
    assert not cas_key(digest, compressed=False).endswith(".zst")


@pytest.mark.parametrize("bad", ["", "abc", "a" * 63, "a" * 65])
def test_cas_key_refuses_anything_that_is_not_a_sha256_hex_digest(bad: str) -> None:
    with pytest.raises(ValueError, match="64-char sha256"):
        cas_key(bad, compressed=False)


def test_small_payload_is_stored_uncompressed_at_the_expected_path(
    store: LocalArtifactStore,
) -> None:
    digest = store.put(SMALL)
    path = Path(store.root) / cas_key(digest, compressed=False)
    assert path.is_file()
    assert path.read_bytes() == SMALL


def test_large_payload_is_stored_zst_compressed(store: LocalArtifactStore) -> None:
    digest = store.put(LARGE)
    path = Path(store.root) / cas_key(digest, compressed=True)
    assert path.is_file()
    assert path.read_bytes() != LARGE, "a .zst key must not hold plaintext"
    assert zstandard.ZstdDecompressor().decompress(path.read_bytes()) == LARGE


def test_no_partial_file_is_left_behind(store: LocalArtifactStore) -> None:
    """Nothing temporary survives a SUCCESSFUL put.

    Only half the property, and not the interesting half — a run that never creates a
    `.partial` file passes this too. See the crash test below for the other half;
    neither is sufficient alone.
    """
    store.put(LARGE)
    assert list(Path(store.root).rglob("*.partial")) == []


def test_a_crash_before_the_rename_leaves_nothing_at_the_content_key(
    store: LocalArtifactStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """put() must stage to a temp path and RENAME, never write in place.

    FOUND BY MUTATION: replacing the write-then-rename with a plain
    `target.write_bytes(payload)` broke no test. `test_no_partial_file_is_left_behind`
    passes either way, because no `.partial` survives a run that never made one — it
    was asserting a non-behaviour, which is the most expensive kind of green.

    The property is only observable by interrupting the write, so that is what this
    does. What must never happen is bytes sitting at a key that CLAIMS to be their own
    content hash without being it: `exists()` would answer True so the fetch is never
    retried, `get()` would raise `stone corruption` whenever anyone finally read it,
    and the HTTP response that produced it is long gone — stone is the provenance
    anchor, and it has no second copy to recover from.
    """

    def _crash(self: Path, target: object) -> None:
        raise RuntimeError("crash between write and rename")

    monkeypatch.setattr(Path, "replace", _crash)

    with pytest.raises(RuntimeError, match="crash between write and rename"):
        store.put(LARGE)

    final = Path(store.root) / cas_key(digest_bytes(LARGE), compressed=True)
    assert not final.exists(), (
        "the payload went straight to its content-addressed key, so an interrupted "
        "write would leave bytes there that do not hash to it"
    )
    assert list(Path(store.root).rglob("*.partial")), (
        "nothing was staged at a temporary path, so there was no rename and the "
        "publish was never atomic"
    )


def test_the_compression_threshold_is_inclusive_at_its_boundary(
    store: LocalArtifactStore,
) -> None:
    """`>=`, not `>`, pinned at the exact boundary.

    FOUND BY MUTATION: flipping the comparison to `>` broke no test. The two fixtures
    sit 14 bytes and ~2.4KB either side of a 1024-byte threshold and nothing probed
    the boundary itself, so a one-character change silently moved which payloads get
    compressed.

    Why that is not cosmetic: the compression flag decides the KEY — `.zst` or not —
    so a payload stored under the wrong flag lands at a different path for the same
    digest. `get()` still finds it (it tries both forms) and `exists()` still answers
    True, so the damage is invisible locally and shows up as two keys for one artifact
    once the same bytes are re-fetched by a build on the other side of the change.
    That is ADR-0012 §3's silently-wrong-prefix failure with a one-byte cause.

    Pinned RELATIVE to the constant rather than to 1024: "below this, compression
    costs more than it saves" is a tuning knob and moving it is allowed. Making the
    comparison exclusive is not.
    """
    at_boundary = b"x" * COMPRESS_THRESHOLD_BYTES
    just_below = b"y" * (COMPRESS_THRESHOLD_BYTES - 1)

    assert (Path(store.root) / cas_key(store.put(at_boundary), compressed=True)).is_file(), (
        "a payload of exactly COMPRESS_THRESHOLD_BYTES must be compressed — the "
        "threshold is the first compressed size, not the last uncompressed one"
    )
    assert (Path(store.root) / cas_key(store.put(just_below), compressed=False)).is_file()


# ── put() is idempotent ───────────────────────────────────────────────────────


def test_put_is_idempotent_for_identical_bytes(store: LocalArtifactStore) -> None:
    """Rule 1. The same digest, and exactly ONE file — not two, not a duplicate.

    This is what makes "unchanged for six weeks" a recorded fact rather than an
    absence, and it is why an unchanged re-fetch costs an observation line instead of
    a second copy of the body.
    """
    first = store.put(LARGE)
    second = store.put(LARGE)

    assert first == second
    files = [p for p in Path(store.root).rglob("*") if p.is_file()]
    assert len(files) == 1, f"expected one artifact, got {[str(p) for p in files]}"


def test_put_does_not_rewrite_an_existing_object(store: LocalArtifactStore) -> None:
    """A second put must be a no-op on disk, not a rewrite with the same content.

    Checked by mtime because "same bytes" would pass either way, and the point of
    content addressing is that the write is SKIPPED — immutability by key layout
    (rule 3), not by rewriting identical bytes and hoping.
    """
    digest = store.put(LARGE)
    path = Path(store.root) / cas_key(digest, compressed=True)
    before = path.stat().st_mtime_ns

    store.put(LARGE)
    assert path.stat().st_mtime_ns == before


def test_different_bytes_produce_different_artifacts(store: LocalArtifactStore) -> None:
    assert store.put(SMALL) != store.put(LARGE)
    files = [p for p in Path(store.root).rglob("*") if p.is_file()]
    assert len(files) == 2


def test_digest_is_of_the_decoded_representation(store: LocalArtifactStore) -> None:
    """Rule 2, stated as the equality that matters: the stored key is the digest of the
    plaintext, NOT of the zstd frame actually on disk."""
    digest = store.put(LARGE)
    assert digest == digest_bytes(LARGE)

    on_disk = (Path(store.root) / cas_key(digest, compressed=True)).read_bytes()
    assert digest != digest_bytes(on_disk)


# ── get() round-trips and verifies ────────────────────────────────────────────


@pytest.mark.parametrize("payload", [SMALL, LARGE], ids=["uncompressed", "compressed"])
def test_get_round_trips(store: LocalArtifactStore, payload: bytes) -> None:
    assert store.get(store.put(payload)) == payload


def test_exists_reports_both_storage_forms(store: LocalArtifactStore) -> None:
    small_digest = store.put(SMALL)
    large_digest = store.put(LARGE)
    assert store.exists(small_digest)
    assert store.exists(large_digest)
    assert not store.exists("f" * 64)


def test_get_raises_for_an_unknown_digest(store: LocalArtifactStore) -> None:
    with pytest.raises(FileNotFoundError):
        store.get("c" * 64)


def test_get_raises_on_a_digest_mismatch_uncompressed(store: LocalArtifactStore) -> None:
    """CORRUPT THE FILE ON DISK and prove get() refuses to return the bytes.

    Hard failure, never a warning and never the bytes. A content-addressed store whose
    content does not match its key has lost the only property it has, so returning the
    bad bytes with a log line would be strictly worse than raising: the caller would
    treat unverified data as evidence.
    """
    digest = store.put(SMALL)
    path = Path(store.root) / cas_key(digest, compressed=False)
    path.write_bytes(b'{"small":FALSE}')  # same length class, different content

    with pytest.raises(OSError, match="stone corruption") as exc:
        store.get(digest)

    message = str(exc.value)
    assert digest in message, "the error must name the key that was violated"
    assert str(path) in message, "and where the bad object is"


def test_get_raises_on_a_digest_mismatch_compressed(store: LocalArtifactStore) -> None:
    """The same guarantee behind the compression path, which is a separate code branch.

    Re-compressed with VALID zstd framing of the wrong plaintext, so this exercises the
    digest check rather than a decompression error — a corrupt frame would raise from
    zstandard and never reach the comparison, which would leave the branch untested.
    """
    digest = store.put(LARGE)
    path = Path(store.root) / cas_key(digest, compressed=True)
    path.write_bytes(zstandard.ZstdCompressor(level=10).compress(LARGE + b"tampered"))

    with pytest.raises(OSError, match="stone corruption"):
        store.get(digest)


# ── artifact_ref is a LOCATOR, not a location ─────────────────────────────────


def test_artifact_ref_is_the_eco_scheme() -> None:
    digest = "d" * 64
    assert artifact_ref(digest) == f"eco://sha256/{digest}"


def test_artifact_ref_is_never_a_path_or_an_s3_url(tmp_path: Path) -> None:
    """ADR-0012 §2 and ADR-0013 §5(b) both depend on this.

    The ref must not encode WHERE the bytes currently live, or every stored
    EvidenceRecord breaks when storage moves from the local filesystem to MinIO. It is
    also what keeps the spine from depending on the object store: it holds the ref and
    the digest and does not resolve them for ordinary operation.
    """
    store = LocalArtifactStore(tmp_path / "stone")
    ref = artifact_ref(store.put(LARGE))

    assert ref.startswith("eco://sha256/")
    assert not ref.startswith("s3://")
    assert not ref.startswith("file://")
    assert "/tmp" not in ref
    assert str(tmp_path) not in ref, "the ref leaked a filesystem location"
    assert "cas/" not in ref, "the ref leaked the key layout"


# ── observations ──────────────────────────────────────────────────────────────


def _observation(digest: str, **overrides: object) -> Observation:
    kwargs: dict[str, object] = {
        "artifact_digest": digest,
        "request_url": "https://www.senate.gov/legislative/LIS/executive_calendar/xml",
        "request_method": "GET",
        "retrieved_at": datetime(2026, 10, 5, 12, 30, tzinfo=UTC),
        "http_status": 200,
        "population_scope": "senate_nomination_buckets_all_nine",
        "window": None,
    }
    kwargs.update(overrides)
    return Observation(**kwargs)  # type: ignore[arg-type]


def test_observation_to_json_carries_the_scope_window_pair() -> None:
    """ADR-0008 §6: an EXPLICIT (scope, window) pair, NEVER a boolean.

    A boolean licenses "missing implies departed" as the default operating mode, which
    SPEC §12.3 and §6.2 both forbid. The pair has to survive serialisation together,
    because a scope without its window is not a completeness claim.
    """
    payload = json.loads(_observation("e" * 64, window="2026-10-01/2026-10-05").to_json())

    completeness = payload["completeness"]
    assert completeness["population_scope"] == "senate_nomination_buckets_all_nine"
    assert completeness["window"] == "2026-10-01/2026-10-05"

    flat = json.dumps(payload)
    assert '"complete"' not in flat, "completeness must not degrade to a boolean"


def test_observation_to_json_keeps_an_explicit_null_window() -> None:
    """`None` must serialise as a present null, not vanish.

    An absent key is indistinguishable from an unset field, and "there is no window"
    is a different claim from "nobody recorded a window".
    """
    payload = json.loads(_observation("e" * 64, window=None).to_json())
    assert "window" in payload["completeness"]
    assert payload["completeness"]["window"] is None


def test_observation_to_json_carries_the_ref_and_the_request_detail() -> None:
    """ADR-0013 §2's required fields: full URL with parameters, timestamp, status."""
    payload = json.loads(
        _observation(
            "e" * 64,
            request_params={"congress": "119", "format": "json"},
            http_status=304,
            api_version="v3",
            client_version="0.1.0",
            pagination_position="offset=250",
        ).to_json()
    )

    assert payload["artifact_digest"] == "e" * 64
    assert payload["artifact_ref"] == artifact_ref("e" * 64)
    assert payload["request"]["params"] == {"congress": "119", "format": "json"}
    assert payload["response"]["http_status"] == 304
    assert payload["api_version"] == "v3"
    assert payload["client_version"] == "0.1.0"
    assert payload["pagination_position"] == "offset=250"
    assert payload["retrieved_at"] == "2026-10-05T12:30:00+00:00"


def _object_key_orders(node: object) -> list[list[str]]:
    """Every JSON object's key order in a parse tree, outermost first.

    Needed because `sort_keys=True` is RECURSIVE and so the check has to be. Parsed
    with `object_pairs_hook` returning a tagged tuple so an object is unambiguously
    distinguishable from a JSON array.
    """
    if isinstance(node, tuple) and len(node) == 2 and node[0] == "_obj":
        pairs: list[tuple[str, object]] = node[1]
        orders = [[key for key, _ in pairs]]
        for _, value in pairs:
            orders.extend(_object_key_orders(value))
        return orders
    return []


def test_observation_to_json_is_deterministic() -> None:
    """Sorted keys and no whitespace, asserted on the ENCODED TEXT.

    WRITTEN WRONG FIRST. This compared `to_json()` against `to_json()` on two
    identically-constructed observations — which is true of any pure function and
    cannot distinguish `sort_keys=True` from `sort_keys=False`, or
    `separators=(",", ":")` from json's padded defaults. Verified by mutation: BOTH
    of those changes passed, and they passed every other test in this file too,
    because every other test parses the JSON back and key order and whitespace are
    invisible to a parser. (SESSION_STATUS.md gotcha 1: the assertion was comparing a
    value against a transformation of itself.)

    Why the two properties matter, separately:

    - **Sorted keys.** The payload dict's insertion order is
      `artifact_digest, artifact_ref, request, response, retrieved_at, completeness,
      …`, which is not its sorted order — so `sort_keys=False` changes the bytes
      while changing nothing a reader would notice.
    - **No whitespace.** Two encodings of one observation are two LINES in an
      append-only gzipped JSONL log, so downstream dedup and diffing see change
      where there was none — and "unchanged for six weeks", the recorded fact rule 1
      exists to produce (ADR-0008), becomes six weeks of spurious churn.
    """
    text = _observation("e" * 64).to_json()

    assert text == _observation("e" * 64).to_json()

    for order in _object_key_orders(json.loads(text, object_pairs_hook=lambda ps: ("_obj", ps))):
        assert order == sorted(order), f"unsorted object keys in the encoding: {order}"

    assert '", "' not in text and '": "' not in text, (
        "json's default separators padded the encoding. The same observation would "
        "then serialise to different bytes depending on which call site wrote it, and "
        "the append-only log stops being diffable."
    )


def test_record_observation_appends_one_line_per_fetch(store: LocalArtifactStore) -> None:
    """Append-only, one PLAIN JSONL file per UTC day. Two fetches of the SAME bytes
    produce one artifact and TWO observations — rule 1's whole point.

    Read with a plain `open`, not `gzip.open`: the log was gzipped and is not any
    more, for the measured reason in `store._append_line`. The assertions below are
    unchanged from the gzip version — only the way the bytes are read.
    """
    digest = store.put(LARGE)
    store.put(LARGE)
    store.record_observation(_observation(digest))
    store.record_observation(_observation(digest, http_status=304))

    day = Path(store.root) / "observations" / "2026-10-05.jsonl"
    with day.open("r", encoding="utf-8") as fh:
        lines = [json.loads(line) for line in fh if line.strip()]

    assert len(lines) == 2
    assert {line["response"]["http_status"] for line in lines} == {200, 304}
    assert {line["artifact_digest"] for line in lines} == {digest}

    artifacts = [p for p in (Path(store.root) / "cas").rglob("*") if p.is_file()]
    assert len(artifacts) == 1, "two observations of identical bytes are one artifact"


def test_record_observation_partitions_by_utc_day(store: LocalArtifactStore) -> None:
    """The day comes from the UTC instant, not the local one.

    A non-UTC timezone must not land an observation in the neighbouring day's file —
    which is what makes a daily partition reproducible on a laptop in any timezone.
    """
    from datetime import timedelta, timezone

    # 23:30 on the 5th in UTC+10 is 13:30 on the 5th UTC — and a naive local .date()
    # would say the 6th for the +10 reading of the following instant.
    store.record_observation(
        _observation(
            "e" * 64,
            retrieved_at=datetime(2026, 10, 6, 7, 30, tzinfo=timezone(timedelta(hours=10))),
        )
    )
    files = sorted(p.name for p in (Path(store.root) / "observations").glob("*.jsonl"))
    assert files == ["2026-10-05.jsonl"]


# ── the observation log is durable under concurrency ──────────────────────────
#
# THIS IS THE SECTION THAT REPLACES A MEASURED DATA-LOSS BUG, so it is worth saying
# plainly what was measured. The log was one gzipped JSONL file per UTC day appended
# with `gzip.open(path, "at")`. Under 8 processes x 50 appends:
#
#   gzip  : a full read raised `Error -3 while decompressing data: invalid block
#           type` in 4 of 4 trials. 0 of 400 records recoverable by a full read;
#           line-by-line salvage got 1, 13, 7 and 5 records before aborting.
#   jsonl : 400 of 400 recovered, 4 of 4 trials, byte-identical log size each run.
#
# Every `gzip.open(..., "at")` appends a new gzip MEMBER with its own header and
# trailer. Interleaved members do not lose a line, they destroy the STREAM — the
# decompressor meets a header where a deflate block should be and stops, taking every
# record written before it. `O_APPEND` plus one `write(2)` per line cannot interleave.

_APPEND_WORKER = Path(__file__).parent / "_append_worker.py"
_WORKERS = 8
_APPENDS_EACH = 50
_EXPECTED_RECORDS = _WORKERS * _APPENDS_EACH


def _run_concurrent_appenders(root: Path) -> None:
    """Launch `_WORKERS` real subprocesses that all append to one day's log at once."""
    import subprocess
    import sys

    processes = [
        subprocess.Popen(
            [
                sys.executable,
                str(_APPEND_WORKER),
                str(root),
                str(worker),
                str(_APPENDS_EACH),
                str(_WORKERS),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for worker in range(_WORKERS)
    ]
    for worker, process in enumerate(processes):
        _, stderr = process.communicate(timeout=180)
        assert process.returncode == 0, (
            f"appender {worker} failed with {process.returncode}: "
            f"{stderr.decode('utf-8', errors='replace')}"
        )


def test_the_observation_log_survives_eight_concurrent_appenders(tmp_path: Path) -> None:
    """400 appends from 8 OS processes, and all 400 DISTINCT records read back.

    The load that reproduces the gzip corruption, run against the implementation
    that replaced it. Mutation-verified: swapping `_append_line`'s body back to
    `gzip.open(path, "at")` makes this fail with
    `Error -3 while decompressing data: invalid block type` surfacing as a torn-line
    OSError from `read_log`.

    Why DISTINCT and not just a line count: an implementation that duplicated one
    line 400 times would satisfy a count. `population_scope` is unique per record in
    `_append_worker.py`, so this asserts every individual write survived.
    """
    root = tmp_path / "stone"
    _run_concurrent_appenders(root)

    store = LocalArtifactStore(root)
    assert store.log_days() == ["2026-10-05"], "all records must contend for ONE file"

    records = list(store.read_log("2026-10-05"))
    assert len(records) == _EXPECTED_RECORDS, (
        f"wrote {_EXPECTED_RECORDS} observations, recovered {len(records)}. Any "
        "shortfall is permanent data loss in the package's primary accruing asset."
    )

    scopes = {record["completeness"]["population_scope"] for record in records}
    assert len(scopes) == _EXPECTED_RECORDS, (
        f"{len(scopes)} distinct records out of {_EXPECTED_RECORDS} — lines survived "
        "but individual writes did not"
    )
    assert scopes == {
        f"worker_{worker}_seq_{sequence}"
        for worker in range(_WORKERS)
        for sequence in range(_APPENDS_EACH)
    }


def test_the_observation_log_is_not_compressed(store: LocalArtifactStore) -> None:
    """The log must be plain bytes, asserted on the MAGIC NUMBER.

    Paired with the concurrency test above and not redundant with it. That one proves
    the current implementation is durable; this one makes re-introducing compression
    fail immediately rather than at the next concurrent write — including the version
    that keeps the `.jsonl` name, which is exactly how a durability regression would
    arrive looking innocent.
    """
    store.record_observation(_observation("e" * 64))
    path = store.observation_log_path("2026-10-05")
    raw = path.read_bytes()

    assert not raw.startswith(b"\x1f\x8b"), "gzip magic number: the log is compressed again"
    assert not raw.startswith(b"\x28\xb5\x2f\xfd"), "zstd magic number: the log is compressed"
    assert raw.endswith(b"\n"), "a JSONL record must be newline-terminated"
    assert json.loads(raw.decode("utf-8"))["record_type"] == "observation"


def test_a_gzip_member_header_never_appears_in_the_log(store: LocalArtifactStore) -> None:
    """Belt to the magic-number test's braces, and it names the actual mechanism.

    `gzip` is imported by this module only for this assertion, so the import is a
    reminder of what was removed rather than a leftover.
    """
    for status in (200, 304):
        store.record_observation(_observation("e" * 64, http_status=status))
    raw = store.observation_log_path("2026-10-05").read_bytes()

    member_header = gzip.compress(b"x")[:3]  # \x1f\x8b\x08 — the deflate member header
    assert member_header not in raw


def test_read_log_raises_on_a_torn_line(store: LocalArtifactStore) -> None:
    """A malformed record aborts the read loudly instead of being skipped.

    The whole point of the plain-JSONL change is that a record is never silently
    lost. A reader that quietly skipped a torn line would reinstate the failure at
    one line's granularity instead of one day's — still "fewer records", which still
    reads downstream as absence.
    """
    store.record_observation(_observation("e" * 64))
    path = store.observation_log_path("2026-10-05")
    with path.open("a", encoding="utf-8") as fh:
        fh.write('{"record_type":"observation","artifact_dig\n')

    with pytest.raises(OSError, match="torn") as exc:
        list(store.read_log("2026-10-05"))
    assert ":2" in str(exc.value), "the error must name the line number"


def test_log_days_reports_observation_and_finding_days_separately(
    store: LocalArtifactStore,
) -> None:
    store.record_observation(_observation("e" * 64))
    store.record_finding(_finding(detected_at=datetime(2026, 10, 7, 1, 0, tzinfo=UTC)))

    assert store.log_days() == ["2026-10-05"]
    assert store.log_days(findings=True) == ["2026-10-07"]


# ── rule 4: never mint a content reference for a non-response ─────────────────


def test_put_refuses_a_zero_byte_artifact(store: LocalArtifactStore) -> None:
    """A zero-byte body is a non-response, not an empty document.

    If it were stored, `cas/sha256/e3/b0/e3b0c442...` would exist and `exists()` would
    answer True forever — so the fetch is never retried and the real document is
    never acquired. The failure becomes permanent AND silent.
    """
    with pytest.raises(ValueError, match="zero-byte"):
        store.put(b"")
    assert [p for p in Path(store.root).rglob("*") if p.is_file()] == []


def test_artifact_ref_refuses_the_digest_of_nothing() -> None:
    """`eco://sha256/e3b0c442...` content-addresses nothing, so it must not exist.

    Asserted against the sha256 of `b""` computed here rather than against the
    constant, so a typo in `EMPTY_SHA256` cannot make this test agree with it.
    """
    import hashlib

    empty = hashlib.sha256(b"").hexdigest()
    assert empty == EMPTY_SHA256

    with pytest.raises(ValueError, match="zero bytes"):
        artifact_ref(empty)


def test_cas_key_refuses_the_digest_of_nothing() -> None:
    """The same guard on the other addressing function, because one is not enough:
    a caller that bypassed `put` could still build the key by hand."""
    with pytest.raises(ValueError, match="zero bytes"):
        cas_key(EMPTY_SHA256, compressed=False)


def test_an_observation_refuses_the_digest_of_nothing() -> None:
    """Validated at CONSTRUCTION, not at serialisation.

    The traceback then names the caller that invented the digest, instead of a
    `to_json` call a thousand lines away at log-write time.
    """
    with pytest.raises(ValueError, match="zero bytes"):
        _observation(EMPTY_SHA256)


def test_an_observation_may_carry_no_digest_and_serialises_explicit_nulls() -> None:
    """The honest representation of "this observation references no artifact".

    Both keys present and both null. An absent `artifact_ref` key is
    indistinguishable from an unset field, and a ref over `b""` would be a lie —
    so the only remaining option is an explicit null.
    """
    payload = json.loads(_observation(None, http_status=204).to_json())

    assert payload["artifact_digest"] is None
    assert "artifact_ref" in payload
    assert payload["artifact_ref"] is None
    assert "eco://" not in json.dumps(payload)


# ── rule 5: a failure is a Finding, in a different file ──────────────────────


def _finding(**overrides: object) -> Finding:
    kwargs: dict[str, object] = {
        "kind": FindingKind.CONTENT_REJECTED,
        "request_url": "https://clerk.house.gov/evs/2025/roll700.xml",
        "request_method": "GET",
        "detected_at": datetime(2026, 10, 5, 12, 30, tzinfo=UTC),
        "detail": 'HTTP 200 but the body contains "Error sanitizing file"',
        "population_scope": "house_rollcall_votes_2025",
        "window": None,
    }
    kwargs.update(overrides)
    return Finding(**kwargs)  # type: ignore[arg-type]


def test_a_finding_carries_no_artifact_digest_and_no_artifact_ref() -> None:
    """The mechanical difference a reader keys on.

    A Finding has no content to address, so the keys are absent entirely — not null,
    absent. A consumer scanning for `artifact_ref` finds nothing to resolve, and a
    consumer counting artifacts cannot count a failure as one.
    """
    payload = json.loads(_finding().to_json())

    assert "artifact_digest" not in payload
    assert "artifact_ref" not in payload
    assert "eco://" not in json.dumps(payload)

    assert payload["record_type"] == "finding"
    assert payload["effect"] == "withheld"
    assert payload["kind"] == "content_rejected"


def test_a_finding_records_what_actually_arrived() -> None:
    """The body excerpt is how an operator recognises an error page a week later."""
    payload = json.loads(
        _finding(
            http_status=200,
            body_bytes=65,
            body_excerpt='<xml>Error sanitizing file "roll700.xml". Please try again.</xml>',
        ).to_json()
    )

    assert payload["response"]["http_status"] == 200
    assert payload["response"]["body_bytes"] == 65
    assert "Error sanitizing file" in payload["response"]["body_excerpt"]
    assert payload["detected_at"] == "2026-10-05T12:30:00+00:00"


def test_a_finding_carries_the_same_explicit_scope_window_pair() -> None:
    """ADR-0008 §6 applies to the negative record too.

    "The all-nine-buckets scan is incomplete" is a statement about a scope, and a
    finding without one cannot say which population it failed to cover.
    """
    payload = json.loads(_finding(window="2026-10-01/2026-10-05").to_json())

    assert payload["completeness"]["population_scope"] == "house_rollcall_votes_2025"
    assert payload["completeness"]["window"] == "2026-10-01/2026-10-05"
    assert '"complete"' not in json.dumps(payload), "completeness must not be a boolean"


@pytest.mark.parametrize(
    ("kind", "retryable"),
    [
        (FindingKind.TRANSPORT_ERROR, True),
        (FindingKind.THROTTLED, True),
        (FindingKind.CONTENT_REJECTED, False),
        (FindingKind.HTTP_STATUS, False),
        (FindingKind.EMPTY_BODY, False),
        (FindingKind.MISSING_VALIDATOR_STATE, False),
    ],
)
def test_a_finding_declares_whether_it_is_worth_retrying(
    kind: FindingKind, retryable: bool
) -> None:
    """ "Slow down" and "this is what the source says" are different instructions.

    Conflating them is how a 403 under concurrency got read as 71 missing votes: a
    throttle is retryable, a rejected body is not, and a scheduler needs to be told
    which without parsing prose.
    """
    assert json.loads(_finding(kind=kind).to_json())["retryable"] is retryable


def test_a_finding_never_lands_in_the_observation_log(store: LocalArtifactStore) -> None:
    """TWO DIRECTORIES, and this is the test that makes "distinguishable in the data"
    concrete.

    A consumer that reads `observations/` and has never heard of findings still
    cannot read a retrieval failure as a successful poll — because the failure is not
    in the file it reads. That is stronger than a `record_type` field, which is a
    filter someone has to remember to apply.
    """
    digest = store.put(LARGE)
    store.record_observation(_observation(digest))
    store.record_finding(_finding())

    observations = list(store.read_log("2026-10-05"))
    assert len(observations) == 1
    assert observations[0]["record_type"] == "observation"

    findings = list(store.read_log("2026-10-05", findings=True))
    assert len(findings) == 1
    assert findings[0]["record_type"] == "finding"

    assert store.observation_log_path("2026-10-05") != store.finding_log_path("2026-10-05")
    assert store.observation_log_path("2026-10-05").parent.name == "observations"
    assert store.finding_log_path("2026-10-05").parent.name == "findings"


def test_findings_are_partitioned_by_utc_day_like_observations(
    store: LocalArtifactStore,
) -> None:
    from datetime import timedelta, timezone

    store.record_finding(
        _finding(detected_at=datetime(2026, 10, 6, 7, 30, tzinfo=timezone(timedelta(hours=10))))
    )
    assert store.log_days(findings=True) == ["2026-10-05"]


def test_local_store_satisfies_the_artifact_store_protocol(store: LocalArtifactStore) -> None:
    """`record_finding` is part of the protocol, not a local extra.

    The S3 implementation arrives at P1 as a copy; if the finding log were not in the
    protocol it would be the thing the copy quietly dropped, and the failure path
    would stop being recorded at exactly the point real traffic starts.
    """
    assert isinstance(store, ArtifactStore)
