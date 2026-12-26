"""Portable acquisition contracts; authorization and durable execution are host-owned."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import ClassVar, Literal, Protocol, Self

from pydantic import Field, JsonValue, field_validator, model_validator

from catalyst_data_sdk import AssetEnvelope, AssetModel, SourceTime

Coverage = Literal["complete", "partial", "failed", "unsupported"]


class PublicSubject(AssetModel):
    namespace: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=200)


class SourceBounds(AssetModel):
    max_requests: int = Field(default=3, ge=1, le=20)
    max_items: int = Field(default=10, ge=1, le=100)
    max_response_bytes: int = Field(default=2 * 1024 * 1024, ge=1, le=5 * 1024 * 1024)
    max_total_bytes: int = Field(default=5 * 1024 * 1024, ge=1, le=20 * 1024 * 1024)
    timeout_seconds: int = Field(default=20, ge=1, le=60)


class SourceReservation(AssetModel):
    tool_calls: int = Field(default=1, ge=0, le=20)
    model_calls: int = Field(default=0, ge=0, le=5)
    output_tokens: int = Field(default=0, ge=0, le=20000)
    max_cost_usd: str = "0"

    @field_validator("max_cost_usd")
    @classmethod
    def valid_cost(cls, value: str) -> str:
        try:
            amount = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("Invalid reserved cost") from exc
        if not amount.is_finite() or not Decimal("0") <= amount <= Decimal("100"):
            raise ValueError("Invalid reserved cost")
        return format(amount, "f")


class SourceUsage(AssetModel):
    requests: int = Field(default=0, ge=0, le=20)
    tool_calls: int = Field(default=0, ge=0, le=20)
    model_calls: int = Field(default=0, ge=0, le=5)
    output_tokens: int = Field(default=0, ge=0, le=20000)
    cost_usd: str | None = None

    @field_validator("cost_usd")
    @classmethod
    def valid_cost(cls, value: str | None) -> str | None:
        return None if value is None else SourceReservation.valid_cost(value)


class SourceCapabilities(AssetModel):
    provider_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,47}$")
    configured: bool
    discover: bool
    acquire: bool
    source_types: tuple[str, ...] = Field(default=(), max_length=100)
    unavailable_code: str | None = Field(default=None, max_length=100)
    synthetic: bool = False


class DiscoveryRequest(AssetModel):
    parameter_limit_bytes: ClassVar[int] = 8192
    profile_id: str = Field(min_length=1, max_length=100)
    subjects: tuple[PublicSubject, ...] = Field(default=(), max_length=20)
    question: str | None = Field(default=None, max_length=1000)
    date_from: date | None = None
    date_through: date | None = None
    provider_cursor: str | None = Field(default=None, max_length=2000)
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    bounds: SourceBounds = Field(default_factory=SourceBounds)

    @field_validator("parameters")
    @classmethod
    def bounded_parameters(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if len(json.dumps(value, allow_nan=False).encode()) > cls.parameter_limit_bytes:
            raise ValueError(f"Source parameters exceed {cls.parameter_limit_bytes} bytes")
        return value

    @model_validator(mode="after")
    def valid_window(self) -> Self:
        if self.date_from and self.date_through and self.date_from > self.date_through:
            raise ValueError("Source date window is reversed")
        return self


class ProviderCandidate(AssetModel):
    native_key: str = Field(min_length=1, max_length=1000)
    native_revision: str | None = Field(default=None, max_length=300)
    source_type: str = Field(min_length=3, max_length=160)
    title: str = Field(min_length=1, max_length=300)
    locator: str = Field(min_length=1, max_length=4000)
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    published: SourceTime = Field(default_factory=SourceTime)
    information_as_of: SourceTime = Field(default_factory=SourceTime)
    response_indexes: tuple[int, ...] = Field(default=(), max_length=20)

    @field_validator("parameters")
    @classmethod
    def bounded_parameters(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        return DiscoveryRequest.bounded_parameters(value)


class RetainedResponse(AssetModel):
    content: bytes = Field(min_length=1, max_length=5 * 1024 * 1024, repr=False)
    envelope: AssetEnvelope


class DiscoveryBatch(AssetModel):
    candidates: tuple[ProviderCandidate, ...] = Field(default=(), max_length=100)
    responses: tuple[RetainedResponse, ...] = Field(default=(), max_length=20)
    coverage: Coverage
    next_cursor: str | None = Field(default=None, max_length=2000)
    limitations: tuple[str, ...] = Field(default=(), max_length=30)
    usage: SourceUsage = Field(default_factory=SourceUsage)

    @field_validator("limitations")
    @classmethod
    def bounded_codes(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        import re

        if any(not re.fullmatch(r"[a-z][a-z0-9_.:-]{0,99}", value) for value in values):
            raise ValueError("Source limitations must be bounded diagnostic codes")
        return values

    @model_validator(mode="after")
    def valid_coverage(self) -> Self:
        if self.coverage == "complete" and self.next_cursor is not None:
            raise ValueError("Incomplete pagination cannot claim complete coverage")
        if self.candidates and not self.responses:
            raise ValueError("Discovery candidates require retained response bytes")
        for candidate in self.candidates:
            if not candidate.response_indexes or any(
                index < 0 or index >= len(self.responses) for index in candidate.response_indexes
            ):
                raise ValueError("Candidate must identify its retained discovery responses")
        return self


class AcquisitionRequest(AssetModel):
    profile_id: str = Field(min_length=1, max_length=100)
    candidate: ProviderCandidate
    bounds: SourceBounds = Field(default_factory=SourceBounds)


class AcquiredPayload(AssetModel):
    response: RetainedResponse
    coverage: Coverage = "complete"
    limitations: tuple[str, ...] = Field(default=(), max_length=30)
    usage: SourceUsage = Field(default_factory=SourceUsage)

    @field_validator("limitations")
    @classmethod
    def bounded_codes(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return DiscoveryBatch.bounded_codes(values)


class SourceObserver(Protocol):
    def before_request(self, kind: Literal["http", "model", "local"]) -> str: ...
    def retain_response(self, token: str, response: RetainedResponse) -> None: ...


class ResearchSourceProvider(Protocol):
    def capabilities(self) -> SourceCapabilities: ...
    def discover(
        self, request: DiscoveryRequest, *, limits: SourceReservation, observer: SourceObserver
    ) -> DiscoveryBatch: ...
    def acquire(
        self, request: AcquisitionRequest, *, limits: SourceReservation, observer: SourceObserver
    ) -> AcquiredPayload: ...


class SourceProfile(AssetModel):
    profile_id: str = Field(min_length=1, max_length=100)
    provider_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,47}$")
    enabled: bool = False
    approved_subjects: tuple[PublicSubject, ...] = Field(default=(), max_length=100)
    allow_public_questions: bool = False
    allowed_parameter_keys: tuple[str, ...] = Field(default=(), max_length=30)
    bounds: SourceBounds = Field(default_factory=SourceBounds)
    reservation: SourceReservation = Field(default_factory=SourceReservation)
