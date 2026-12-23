"""Deterministic transformation stages. Observers decide how to retain execution results."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class StageValue:
    content: bytes = field(repr=False)
    media_type: str
    coverage: str = "complete"

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


@dataclass(frozen=True)
class TransformationStage:
    stage_id: str
    version: str
    inputs: tuple[str, ...]
    transform: Callable[[tuple[StageValue, ...]], StageValue] = field(repr=False)


@dataclass(frozen=True)
class StageResult:
    stage_id: str
    version: str
    input_ids: tuple[str, ...]
    input_sha256: tuple[str, ...]
    output: StageValue


@dataclass(frozen=True)
class TransformationPipeline:
    pipeline_id: str
    version: str
    stages: tuple[TransformationStage, ...]

    def __post_init__(self) -> None:
        seen = {"capture"}
        for stage in self.stages:
            if not stage.stage_id or not stage.version or stage.stage_id in seen:
                raise ValueError("Invalid or duplicate transformation stage")
            if not stage.inputs or any(key not in seen for key in stage.inputs):
                raise ValueError("Stage inputs must refer to capture or earlier stages")
            seen.add(stage.stage_id)

    def run(
        self, capture: StageValue, *, observe: Callable[[StageResult], None] | None = None
    ) -> tuple[StageResult, ...]:
        values = {"capture": capture}
        results = []
        for stage in self.stages:
            inputs = tuple(values[key] for key in stage.inputs)
            result = StageResult(
                stage.stage_id,
                stage.version,
                stage.inputs,
                tuple(value.sha256 for value in inputs),
                stage.transform(inputs),
            )
            values[stage.stage_id] = result.output
            if observe:
                observe(result)
            results.append(result)
        return tuple(results)
