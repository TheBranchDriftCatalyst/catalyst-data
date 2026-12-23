import hashlib
import json

import pytest
from catalyst_data_sdk.prompts import (
    FilePromptProvider,
    PromptRegistry,
    PromptTemplate,
)
from catalyst_data_sdk.testing.snapshots.prompts import snapshot_prompts
from catalyst_data_sdk.testing.snapshots.store import SnapshotStore


def template(body="Hello {{subject}}", version=1):
    return PromptTemplate(
        prompt_id="test.prompt",
        version=version,
        sha256=hashlib.sha256(body.encode()).hexdigest(),
        parameters=("subject",),
        body=body,
    )


def test_strict_render_and_no_recursive_interpolation():
    p = template()
    assert p.render(subject="{{subject}}") == "Hello {{subject}}"
    for values in ({}, {"subject": "x", "extra": "y"}, {"subject": 1}):
        with pytest.raises(ValueError):
            p.render(**values)


def test_versions_bundle_integrity_and_duplicate_rejection():
    v1, v2 = template(), template("New {{subject}}", 2)
    registry = PromptRegistry((v1, v2))
    retained = registry.bundle()
    assert PromptRegistry.from_bundle(retained).get("test.prompt", 1) == v1
    assert registry.get("test.prompt") == v2
    with pytest.raises(ValueError):
        PromptRegistry((v1, v1))
    with pytest.raises(ValueError):
        PromptRegistry.from_bundle(retained.replace("Hello", "Altered"))


@pytest.mark.parametrize("path", ["../outside.prompt.md", "/outside.prompt.md", "bad.txt", "link.prompt.md"])
def test_file_provider_rejects_escape_and_wrong_extensions(tmp_path, path):
    outside = tmp_path.parent / "outside.prompt.md"
    outside.write_text("Hello {{subject}}")
    (tmp_path / "link.prompt.md").symlink_to(outside)
    item = template().model_dump(mode="json")
    item.pop("body")
    item["path"] = path
    (tmp_path / "registry.json").write_text(json.dumps([item]))
    with pytest.raises(ValueError):
        FilePromptProvider(tmp_path)


def test_snapshot_roundtrip_and_tamper_detection(tmp_path):
    manifest = snapshot_prompts(PromptRegistry((template(),)), tmp_path)
    store = SnapshotStore(tmp_path, capture_origin="synthetic")
    metadata, values = store.read(manifest)
    assert metadata["capture_origin"] == "synthetic"
    assert values[0].content == b"Hello SYNTHETIC_subject"
    (manifest.parent / "000.bin").write_bytes(b"changed")
    with pytest.raises(ValueError):
        store.read(manifest)
