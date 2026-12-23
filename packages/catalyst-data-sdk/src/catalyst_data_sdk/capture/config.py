"""Project-owned configuration for snapshot test artifacts and their readers."""

from __future__ import annotations

import tomllib
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

DEFAULT_TABLE_PATH: tuple[str, ...] = ("tool", "catalyst-data", "snapshots")
"""TOML table hosts read snapshot settings from unless they retarget it."""

DEFAULT_ROOT = "snapshots"
"""Project-relative snapshot root used when the configured table omits ``root``."""


class SnapshotConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    root: Path

    @field_validator("root")
    @classmethod
    def absolute_root(cls, value: Path) -> Path:
        return value.expanduser().resolve()

    @classmethod
    def from_project(
        cls,
        project_file: Path,
        *,
        override: str | None = None,
        table_path: Sequence[str] = DEFAULT_TABLE_PATH,
        default_root: str = DEFAULT_ROOT,
    ) -> SnapshotConfig:
        """Read the configured TOML table; relative roots resolve against the project file.

        ``table_path`` names the nested table to read, defaulting to
        ``[tool.catalyst-data.snapshots]`` so an existing host needs no change. A
        host that keeps these settings under a different key passes its own
        sequence. Environment overrides stay the host's job: callers resolve
        them and pass the result as ``override``; this module reads no
        environment variables.
        """
        document: object = tomllib.loads(project_file.read_text())
        for key in table_path:
            if not isinstance(document, dict):
                document = {}
                break
            document = document.get(key, {})
        block = document if isinstance(document, dict) else {}
        configured = cls.model_validate(
            block | {"root": project_file.parent / Path(override or block.get("root", default_root)).expanduser()}
        )
        return configured
