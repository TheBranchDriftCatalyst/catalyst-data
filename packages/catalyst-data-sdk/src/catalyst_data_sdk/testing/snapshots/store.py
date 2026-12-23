"""Local immutable provider captures for opt-in integration tests and offline replay."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4


def _check_metadata(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if re.sub(r"[^a-z0-9]", "", str(key).lower()) in {
                "authorization",
                "apikey",
                "clientsecret",
                "usersecret",
                "accesstoken",
                "refreshtoken",
                "idtoken",
                "password",
                "cookie",
                "setcookie",
                "headers",
            }:
                raise ValueError("Credential fields cannot enter provider snapshots")
            _check_metadata(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _check_metadata(child)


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
        supplied = Path(relative)
        candidate = (self.root / supplied).resolve()
        if supplied.is_absolute() or ".." in supplied.parts or not candidate.is_relative_to(self.root):
            raise ValueError("Path escapes snapshot root")
        return candidate

    def _provider(self, provider_id: str) -> Path:
        if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", provider_id):
            raise ValueError("Invalid provider snapshot name")
        return self.resolve_path(provider_id)

    def record(
        self,
        provider_id: str,
        request: dict[str, Any],
        responses: list[SnapshotResponse],
        verification: dict[str, Any],
    ) -> Path:
        if not responses or len(responses) > 100 or sum(len(r.content) for r in responses) > 40 * 1024 * 1024:
            raise ValueError("Provider snapshot is empty or exceeds capture bounds")
        # Request descriptions must be curated, never HTTP headers or credentials.
        _check_metadata(request)
        _check_metadata(verification)
        for response in responses:
            _check_metadata(response.metadata)
        now = datetime.now(UTC)
        folder = self._provider(provider_id) / (now.strftime("%Y%m%dT%H%M%S%f") + "-" + uuid4().hex[:12])
        folder.mkdir(parents=True, mode=0o700)
        os.chmod(self.root, 0o700)
        os.chmod(folder.parent, 0o700)
        entries = []
        for index, response in enumerate(responses):
            name = f"{index:03d}.bin"
            with (folder / name).open("xb") as handle:
                os.chmod(folder / name, 0o600)
                handle.write(response.content)
                handle.flush()
                os.fsync(handle.fileno())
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
        if len(data) > 2 * 1024 * 1024:
            raise ValueError("Snapshot manifest exceeds bounds")
        path = folder / "manifest.json"
        with path.open("xb") as handle:
            os.chmod(path, 0o600)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        return path

    def latest(self, provider_id: str) -> Path | None:
        parent = self._provider(provider_id)
        paths = list(parent.glob("*/manifest.json")) if parent.exists() else []

        def captured(path: Path) -> tuple[datetime, int]:
            resolved = path.resolve()
            if resolved.parent.parent != parent.resolve() or resolved.stat().st_size > 2 * 1024 * 1024:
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
            or path.stat().st_size > 2 * 1024 * 1024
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
        _check_metadata(manifest.get("request"))
        _check_metadata(manifest.get("verification"))
        responses = []
        total = 0
        entries = manifest["responses"]
        if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
            raise ValueError("Invalid snapshot response count")
        for index, entry in enumerate(entries):
            _check_metadata(entry.get("metadata"))
            if entry["file"] != f"{index:03d}.bin":
                raise ValueError("Invalid snapshot response path")
            source = (path.parent / entry["file"]).resolve()
            if not source.is_relative_to(path.parent) or source.stat().st_size > 40 * 1024 * 1024:
                raise ValueError("Invalid snapshot response size or path")
            content = source.read_bytes()
            total += len(content)
            if (
                total > 40 * 1024 * 1024
                or len(content) != entry["byte_length"]
                or hashlib.sha256(content).hexdigest() != entry["sha256"]
            ):
                raise ValueError("Snapshot content no longer matches its retained hash")
            responses.append(SnapshotResponse(content=content, metadata=entry["metadata"]))
        return manifest, responses
