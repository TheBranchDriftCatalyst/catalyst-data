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
    """Append-only, one gzipped JSONL file per UTC day. Two fetches of the SAME bytes
    produce one artifact and TWO observations — rule 1's whole point."""
    digest = store.put(LARGE)
    store.put(LARGE)
    store.record_observation(_observation(digest))
    store.record_observation(_observation(digest, http_status=304))

    day = Path(store.root) / "observations" / "2026-10-05.jsonl.gz"
    with gzip.open(day, "rt", encoding="utf-8") as fh:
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
    files = sorted(p.name for p in (Path(store.root) / "observations").glob("*.jsonl.gz"))
    assert files == ["2026-10-05.jsonl.gz"]
