"""Local immutable provider captures for opt-in integration tests and offline replay.

Split: credential scrubbing moved to ``capture/scrub.py``, path hardening to
``capture/paths.py``, the four capture limits to ``capture/bounds.py`` and the
seal-on-create write to ``capture/atomic.py``. What is left here is the store
itself -- layout, manifest shape and hash verification.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from catalyst_data_sdk.capture.atomic import write_sealed
from catalyst_data_sdk.capture.bounds import (
    MAX_CAPTURE_BYTES,
    MAX_MANIFEST_BYTES,
    MAX_RESPONSE_BYTES,
    MAX_RESPONSES,
)
from catalyst_data_sdk.capture.paths import provider_dir, resolve_within
from catalyst_data_sdk.capture.scrub import check_metadata


@dataclass(frozen=True)
class SnapshotResponse:
    content: bytes = field(repr=False)
    metadata: dict[str, Any] = field(repr=False)


class SnapshotStore:
    def __init__(
        self,
        root: Path,
        *,
        capture_origin: Literal["live_provider", "synthetic"],
        authority: str = "captured_observation_not_verified_claim",
    ):
        self.root = root.expanduser().resolve()
        if capture_origin not in {"live_provider", "synthetic"}:
            raise ValueError("Unsupported snapshot capture origin")
        self.capture_origin = capture_origin
        self.authority = authority

    def resolve_path(self, relative: str) -> Path:
        return resolve_within(self.root, relative)

    def _provider(self, provider_id: str) -> Path:
        return provider_dir(self.root, provider_id)

    def record(
        self,
        provider_id: str,
        request: dict[str, Any],
        responses: list[SnapshotResponse],
        verification: dict[str, Any],
    ) -> Path:
        if (
            not responses
            or len(responses) > MAX_RESPONSES
            or sum(len(r.content) for r in responses) > MAX_CAPTURE_BYTES
        ):
            raise ValueError("Provider snapshot is empty or exceeds capture bounds")
        # Request descriptions must be curated, never HTTP headers or credentials.
        check_metadata(request)
        check_metadata(verification)
        for response in responses:
            check_metadata(response.metadata)
        now = datetime.now(UTC)
        folder = self._provider(provider_id) / (now.strftime("%Y%m%dT%H%M%S%f") + "-" + uuid4().hex[:12])
        folder.mkdir(parents=True, mode=0o700)
        os.chmod(self.root, 0o700)
        os.chmod(folder.parent, 0o700)
        entries = []
        for index, response in enumerate(responses):
            name = f"{index:03d}.bin"
            write_sealed(folder / name, response.content)
            entries.append(
                {
                    "file": name,
                    "sha256": hashlib.sha256(response.content).hexdigest(),
                    "byte_length": len(response.content),
                    "metadata": response.metadata,
                }
            )
        manifest = {
            "schema_version": 1,
            "provider_id": provider_id,
            "captured_at": now.isoformat(),
            "capture_origin": self.capture_origin,
            "request": request,
            "responses": entries,
            "verification": verification,
            "authority": self.authority,
        }
        data = json.dumps(manifest, sort_keys=True, indent=2, allow_nan=False).encode()
        if len(data) > MAX_MANIFEST_BYTES:
            raise ValueError("Snapshot manifest exceeds bounds")
        path = folder / "manifest.json"
        write_sealed(path, data)
        return path

    def latest(self, provider_id: str) -> Path | None:
        parent = self._provider(provider_id)
        paths = list(parent.glob("*/manifest.json")) if parent.exists() else []

        def captured(path: Path) -> tuple[datetime, int]:
            resolved = path.resolve()
            if resolved.parent.parent != parent.resolve() or resolved.stat().st_size > MAX_MANIFEST_BYTES:
                raise ValueError("Invalid snapshot manifest path or size")
            manifest = json.loads(resolved.read_bytes())
            instant = datetime.fromisoformat(manifest["captured_at"])
            if instant.tzinfo is None:
                raise ValueError("Snapshot capture time lacks timezone")
            return instant, resolved.stat().st_mtime_ns

        return max(paths, key=captured) if paths else None

    def read(self, path: Path) -> tuple[dict[str, Any], list[SnapshotResponse]]:
        path = path.resolve()
        if (
            not path.is_relative_to(self.root.resolve())
            or path.name != "manifest.json"
            or path.stat().st_size > MAX_MANIFEST_BYTES
        ):
            raise ValueError("Snapshot path is outside local capture storage or exceeds bounds")
        manifest = json.loads(path.read_bytes())
        if manifest.get("schema_version") != 1 or manifest.get("capture_origin") not in {
            "live_provider",
            "synthetic",
        }:
            raise ValueError("Unsupported provider snapshot provenance")
        if path.parent.parent != self._provider(manifest["provider_id"]).resolve():
            raise ValueError("Snapshot provider identity mismatch")
        check_metadata(manifest.get("request"))
        check_metadata(manifest.get("verification"))
        responses = []
        total = 0
        entries = manifest["responses"]
        if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_RESPONSES:
            raise ValueError("Invalid snapshot response count")
        for index, entry in enumerate(entries):
            check_metadata(entry.get("metadata"))
            if entry["file"] != f"{index:03d}.bin":
                raise ValueError("Invalid snapshot response path")
            source = (path.parent / entry["file"]).resolve()
            if not source.is_relative_to(path.parent) or source.stat().st_size > MAX_RESPONSE_BYTES:
                raise ValueError("Invalid snapshot response size or path")
            content = source.read_bytes()
            total += len(content)
            if (
                total > MAX_CAPTURE_BYTES
                or len(content) != entry["byte_length"]
                or hashlib.sha256(content).hexdigest() != entry["sha256"]
            ):
                raise ValueError("Snapshot content no longer matches its retained hash")
            responses.append(SnapshotResponse(content=content, metadata=entry["metadata"]))
        return manifest, responses
