"""Versioned in-memory template registry."""

from __future__ import annotations

import json

from catalyst_data_sdk.prompts.contracts import PromptTemplate


class PromptRegistry:
    def __init__(self, templates: tuple[PromptTemplate, ...]):
        self._templates = {(p.prompt_id, p.version): p for p in templates}
        if not templates or len(self._templates) != len(templates):
            raise ValueError("Empty or duplicate prompt registry")

    def catalog(self) -> tuple[PromptTemplate, ...]:
        return tuple(self._templates[k] for k in sorted(self._templates))

    def get(self, prompt_id: str, version: int | None = None) -> PromptTemplate:
        versions = [v for p, v in self._templates if p == prompt_id]
        if not versions:
            raise KeyError(prompt_id)
        return self._templates[prompt_id, max(versions) if version is None else version]

    def bundle(self) -> str:
        return json.dumps(
            [p.model_dump(mode="json") for p in self.catalog()],
            sort_keys=True,
            separators=(",", ":"),
        )

    @classmethod
    def from_bundle(cls, bundle: str) -> PromptRegistry:
        if len(bundle.encode()) > 1024 * 1024:
            raise ValueError("Prompt bundle exceeds bound")
        values = json.loads(bundle)
        if not isinstance(values, list) or len(values) > 200:
            raise ValueError("Invalid prompt bundle")
        return cls(tuple(PromptTemplate.model_validate_json(json.dumps(v)) for v in values))
