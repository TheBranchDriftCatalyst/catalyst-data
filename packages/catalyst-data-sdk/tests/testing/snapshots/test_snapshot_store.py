"""Snapshot-store invariants using explicitly synthetic bytes under tmp_path only."""

from __future__ import annotations

import hashlib
import json
import stat
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse, SnapshotStore


@pytest.fixture
def snapshots(tmp_path):
    return SnapshotStore(tmp_path / "synthetic-snapshot-test", capture_origin="synthetic")


def record(store, provider="synthetic.provider", **kwargs):
    return store.record(
        provider,
        kwargs.get("request", {"synthetic": True, "subject": "fictional"}),
        kwargs.get(
            "responses",
            [SnapshotResponse(b"Synthetic original \x00\xff bytes.", {"synthetic": True, "status": 200})],
        ),
        kwargs.get("verification", {"synthetic": True, "result": "fixture_only"}),
    )


def rewrite(path, mutate):
    manifest = json.loads(path.read_bytes())
    mutate(manifest)
    path.write_text(json.dumps(manifest))


def test_exact_bytes_hash_metadata_and_generation_immutability(snapshots):
    first = record(snapshots)
    first_bytes = first.read_bytes()
    expected = (first.parent / "000.bin").read_bytes()
    manifest, response = snapshots.read(first)
    assert response[0].content == expected
    assert manifest["responses"][0]["sha256"] == hashlib.sha256(expected).hexdigest()
    assert manifest["responses"][0]["byte_length"] == len(expected)
    assert response[0].metadata == {"synthetic": True, "status": 200}
    second = record(snapshots, responses=[SnapshotResponse(b"Synthetic changed bytes.", {"synthetic": True})])
    assert first.parent != second.parent
    assert first.read_bytes() == first_bytes and (first.parent / "000.bin").read_bytes() == expected
    assert snapshots.read(first)[1][0].content != snapshots.read(second)[1][0].content
    assert snapshots.latest("absent.provider") is None


def test_latest_orders_capture_instants_within_same_second(snapshots, monkeypatch):
    import catalyst_data_sdk.testing.snapshots.store as module

    captures = iter(
        [
            datetime(2026, 11, 25, 12, 0, 0, 100, tzinfo=UTC),
            datetime(2026, 11, 25, 12, 0, 0, 200, tzinfo=UTC),
        ]
    )

    class Clock(datetime):
        @staticmethod
        def now(_):
            return next(captures)

    identifiers = iter(["f" * 32, "0" * 32])
    monkeypatch.setattr(module, "datetime", Clock)
    monkeypatch.setattr(module, "uuid4", lambda: SimpleNamespace(hex=next(identifiers)))
    first, second = record(snapshots), record(snapshots)
    assert first != second and snapshots.latest("synthetic.provider") == second


@pytest.mark.parametrize("provider", ["../foreign", "/absolute", "bad/name", "a.. /x", "", "UPPER"])
def test_provider_path_names_are_confined(snapshots, provider):
    with pytest.raises(ValueError):
        record(snapshots, provider)
    with pytest.raises(ValueError):
        snapshots.latest(provider)


def test_manifest_provider_and_response_paths_cannot_escape(snapshots, tmp_path):
    path = record(snapshots)
    outside = tmp_path / "manifest.json"
    outside.write_bytes(path.read_bytes())
    with pytest.raises(ValueError):
        snapshots.read(outside)
    rewrite(path, lambda value: value.update(provider_id="other.provider"))
    with pytest.raises(ValueError, match="identity mismatch"):
        snapshots.read(path)
    rewrite(path, lambda value: value.update(provider_id="synthetic.provider"))
    rewrite(path, lambda value: value["responses"][0].update(file="../000.bin"))
    with pytest.raises(ValueError, match="response path"):
        snapshots.read(path)
    rewrite(path, lambda value: value["responses"][0].update(file="000.bin"))
    source = path.parent / "000.bin"
    outside_bytes = tmp_path / "external.bin"
    outside_bytes.write_bytes(source.read_bytes())
    source.unlink()
    source.symlink_to(outside_bytes)
    with pytest.raises(ValueError, match="size or path"):
        snapshots.read(path)


@pytest.mark.parametrize("mode", ["same_length_tamper", "truncate", "bad_hash", "wrong_length"])
def test_corrupt_and_truncated_bytes_fail_integrity(snapshots, mode):
    path = record(snapshots)
    source = path.parent / "000.bin"
    if mode == "same_length_tamper":
        source.write_bytes(b"X" + source.read_bytes()[1:])
    elif mode == "truncate":
        source.write_bytes(source.read_bytes()[:-1])
    elif mode == "bad_hash":
        rewrite(path, lambda value: value["responses"][0].update(sha256="0" * 64))
    else:
        rewrite(path, lambda value: value["responses"][0].update(byte_length=0))
    with pytest.raises(ValueError, match="retained hash"):
        snapshots.read(path)


@pytest.mark.parametrize(
    "field",
    [
        "Authorization",
        "api-key",
        "user_secret",
        "clientSecret",
        "userSecret",
        "accessToken",
        "refresh_token",
        "password",
        "Set-Cookie",
        "headers",
    ],
)
@pytest.mark.parametrize("location", ["request", "verification", "response_metadata"])
def test_nested_credential_fields_rejected_before_capture(snapshots, field, location):
    nested = {"synthetic": [{"nested": {field: "SYNTHETIC_SECRET_DO_NOT_RETAIN"}}]}
    kwargs = (
        {location: nested}
        if location != "response_metadata"
        else {"responses": [SnapshotResponse(b"Synthetic bytes", nested)]}
    )
    with pytest.raises(ValueError, match="Credential fields"):
        record(snapshots, **kwargs)
    assert snapshots.latest("synthetic.provider") is None


def test_response_and_manifest_bounds(snapshots):
    with pytest.raises(ValueError, match="capture bounds"):
        record(snapshots, responses=[])
    with pytest.raises(ValueError, match="capture bounds"):
        record(snapshots, responses=[SnapshotResponse(b"x", {})] * 101)
    with pytest.raises(ValueError, match="capture bounds"):
        record(snapshots, responses=[SnapshotResponse(b"x" * (40 * 1024 * 1024 + 1), {})])
    path = record(snapshots)
    rewrite(path, lambda value: value.update(responses=[]))
    with pytest.raises(ValueError, match="response count"):
        snapshots.read(path)
    path = record(snapshots)
    rewrite(path, lambda value: value.update(responses=value["responses"] * 101))
    with pytest.raises(ValueError, match="response count"):
        snapshots.read(path)
    path = record(snapshots)
    with (path.parent / "000.bin").open("wb") as handle:
        handle.truncate(40 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="size or path"):
        snapshots.read(path)
    path = record(snapshots)
    with path.open("wb") as handle:
        handle.truncate(2 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="exceeds bounds"):
        snapshots.read(path)


def test_captures_use_private_directory_and_file_permissions(snapshots):
    path = record(snapshots)
    for folder in [snapshots.root, path.parent.parent, path.parent]:
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    for file in [path, path.parent / "000.bin"]:
        assert stat.S_IMODE(file.stat().st_mode) == 0o600


def test_latest_remains_compatible_with_legacy_generation_names(snapshots):
    first, second = record(snapshots), record(snapshots)
    old_first = first.parent.parent / "20261125T120000-000000000001"
    old_second = second.parent.parent / "20261125T120000-ffffffffffff"
    first.parent.rename(old_first)
    second.parent.rename(old_second)
    first, second = old_first / "manifest.json", old_second / "manifest.json"
    rewrite(first, lambda value: value.update(captured_at="2026-11-25T12:00:00.900000+00:00"))
    rewrite(second, lambda value: value.update(captured_at="2026-11-25T12:00:00.100000+00:00"))
    assert snapshots.latest("synthetic.provider") == first
    assert snapshots.read(first)[1][0].content.startswith(b"Synthetic")


@pytest.mark.parametrize("location", ["request", "verification", "metadata"])
def test_replay_rechecks_credential_fields_in_tampered_metadata(snapshots, location):
    path = record(snapshots)

    def mutate(manifest):
        target = manifest["responses"][0] if location == "metadata" else manifest
        target[location] = {"nested": [{"clientSecret": "SYNTHETIC_SECRET_DO_NOT_RETAIN"}]}

    rewrite(path, mutate)
    with pytest.raises(ValueError, match="Credential fields"):
        snapshots.read(path)
