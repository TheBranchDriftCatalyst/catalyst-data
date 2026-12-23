"""Synthetic-only explorer checks; no host settings, services or database needed."""

import json
import stat
from html.parser import HTMLParser
from urllib.parse import unquote

import pytest
from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse, SnapshotStore
from catalyst_data_sdk.testing.snapshots.viewer.review import build_snapshot_review


class Links(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.links = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.extend(value for key, value in attrs if key == "href")


def test_explorer_discovers_arbitrary_providers_preserves_bytes_and_escapes_content(tmp_path):
    store = SnapshotStore(tmp_path / "snapshots", capture_origin="synthetic")
    content = b'{"amount":0.100000000000000001,"label":"<script>alert(1)</script>","empty":[]}'
    path = store.record("acme.sensor", {"synthetic": True}, [SnapshotResponse(content, {})], {})
    original = path.read_bytes()
    review = build_snapshot_review(store, providers=("missing.provider",))
    document = review.path.read_text()
    assert review.manifests == (path,)
    assert "acme.sensor" in document and "No capture recorded" in document
    assert "synthetic capture" in document and "live_provider capture" not in document
    assert "<script>" not in document and "&lt;script&gt;" in document
    assert "default-src 'none'" in document
    assert path.read_bytes() == original and (path.parent / "000.bin").read_bytes() == content
    assert stat.S_IMODE(review.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(review.path.parent.stat().st_mode) == 0o700
    for link in Links(document).links:
        if not link.startswith("#"):
            assert (review.path.parent / unquote(link)).is_file()
    preview = next(review.path.parent.glob("*.txt")).read_text()
    assert "0.100000000000000001" in preview
    assert json.loads(preview) == json.loads(content)
    store.record("acme.sensor", {}, [SnapshotResponse(b"Synthetic second observation", {})], {})
    assert len(build_snapshot_review(store).manifests) == 2


def test_corrupt_capture_cannot_publish_a_verified_explorer(tmp_path):
    store = SnapshotStore(tmp_path, capture_origin="synthetic")
    path = store.record("acme.sensor", {}, [SnapshotResponse(b"Synthetic original", {})], {})
    (path.parent / "000.bin").write_bytes(b"Tampered")
    with pytest.raises(ValueError, match="hash"):
        build_snapshot_review(store)
    assert not (tmp_path / "review/index.html").exists()


def test_provider_symlink_cannot_escape_the_sdk_root(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "snapshots"
    root.mkdir()
    (root / "acme.sensor").symlink_to(outside, target_is_directory=True)
    store = SnapshotStore(root, capture_origin="synthetic")
    with pytest.raises(ValueError, match="escapes"):
        store.record("acme.sensor", {}, [SnapshotResponse(b"Synthetic", {})], {})
    assert not list(outside.iterdir())
