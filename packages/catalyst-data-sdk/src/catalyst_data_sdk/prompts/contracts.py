"""Immutable templates and prompt provider port."""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

_SLOT = re.compile(r"\{\{([a-z][a-z0-9_]*)\}\}")


class PromptTemplate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    prompt_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,80}$")
    version: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    parameters: tuple[str, ...] = ()
    body: str = Field(max_length=65536)

    @model_validator(mode="after")
    def integrity(self) -> PromptTemplate:
        if hashlib.sha256(self.body.encode()).hexdigest() != self.sha256:
            raise ValueError("Prompt content does not match its registered hash")
        if len(set(self.parameters)) != len(self.parameters) or set(_SLOT.findall(self.body)) != set(self.parameters):
            raise ValueError("Prompt parameter contract does not match template")
        return self

    def render(self, **parameters: str) -> str:
        if set(parameters) != set(self.parameters) or any(not isinstance(v, str) for v in parameters.values()):
            raise ValueError("Prompt parameters do not match registered contract")
        # Single pass: source-derived values cannot introduce new template instructions.
        return _SLOT.sub(lambda match: parameters[match[1]], self.body)


class PromptProvider(Protocol):
    def get(self, prompt_id: str, version: int | None = None) -> PromptTemplate: ...
    def catalog(self) -> tuple[PromptTemplate, ...]: ...
