"""Storage-independent asset contracts; fetching and authorization belong to the host."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Annotated, Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

Identifier = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")]
Use = Literal["allowed", "denied", "unknown"]


class AssetModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class AssetRef(AssetModel):
    scope_id: Identifier
    asset_id: Identifier
    revision: int = Field(ge=1)


class PublishedRef(AssetModel):
    publisher_id: Identifier
    asset: AssetRef


class TextSpanLocator(AssetModel):
    """A half-open range in the UTF-8 decoded representation named by its asset ref."""

    kind: Literal["text_span"] = "text_span"
    start: int = Field(ge=0)
    end: int = Field(ge=1)
    unit: Literal["unicode_codepoint"] = "unicode_codepoint"
    representation: Literal["original_capture", "supplied_excerpt", "derived", "unknown"] | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("Text span must be nonempty and ordered")
        return self


class SourceTime(AssetModel):
    """Date precision is retained; unknown dates never borrow capture timestamps."""

    value: str | None = Field(default=None, max_length=64)
    precision: Literal["day", "instant", "unknown"] = "unknown"
    unknown_reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def valid_precision(self) -> Self:
        if self.precision == "unknown":
            if self.value is not None:
                raise ValueError("Unknown precision cannot assert a date")
        elif self.value is None:
            raise ValueError("Known date precision requires a value")
        elif self.precision == "day":
            date.fromisoformat(self.value)
            if len(self.value) != 10:
                raise ValueError("Day precision requires YYYY-MM-DD")
        else:
            parsed = datetime.fromisoformat(self.value)
            if parsed.tzinfo is None:
                raise ValueError("Instants require an explicit timezone")
        return self


class AssetOrigin(AssetModel):
    namespace: str = Field(default="unknown", min_length=1, max_length=160)
    native_key: str | None = Field(default=None, max_length=1000)
    native_revision: str | None = Field(default=None, max_length=500)
    locator: str | None = Field(default=None, max_length=4000)
    publisher: str | None = Field(default=None, max_length=300)
    published: SourceTime = Field(default_factory=SourceTime)
    information_as_of: SourceTime = Field(default_factory=SourceTime)


class AssetHandling(AssetModel):
    classification: Literal["private", "source_public", "unknown"] = "private"
    retain: Use = "unknown"
    model_process: Use = "unknown"
    export: Use = "unknown"
    redistribute: Use = "unknown"
    index_text: bool = False
    terms_reference: str | None = Field(default=None, max_length=2000)


class AssetParent(AssetModel):
    ref: AssetRef
    relation: Literal["derived_from", "excerpt_of", "republication_of"]


class AssetEnvelope(AssetModel):
    schema_version: Literal["1.0"] = "1.0"
    source_type: str = Field(min_length=3, max_length=160, pattern=r"^[a-z][a-z0-9_-]*[.:][a-zA-Z0-9_.:-]+$")
    representation: Literal["original_capture", "supplied_excerpt", "derived", "unknown"]
    media_type: str = Field(min_length=3, max_length=200)
    title: str = Field(min_length=1, max_length=300)
    filename: str | None = Field(default=None, max_length=300)
    payload_schema: str | None = Field(default=None, max_length=300)
    origin: AssetOrigin = Field(default_factory=AssetOrigin)
    retrieved_at: datetime | None = None
    parents: tuple[AssetParent, ...] = Field(default=(), max_length=200)
    published_parents: tuple[PublishedRef, ...] = Field(default=(), max_length=200, exclude_if=lambda value: not value)
    transform: str | None = Field(default=None, max_length=160)
    transform_version: str | None = Field(default=None, max_length=160)
    lineage_completeness: Literal["complete", "partial", "unknown"] = "unknown"
    handling: AssetHandling = Field(default_factory=AssetHandling)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def bounded_metadata(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) > 16384:
            raise ValueError("Asset metadata exceeds 16 KiB")
        return value

    @model_validator(mode="after")
    def valid_lineage(self) -> Self:
        if self.retrieved_at is not None and self.retrieved_at.tzinfo is None:
            raise ValueError("Retrieval time requires an explicit timezone")
        if self.representation == "derived" and not (self.transform and self.transform_version):
            raise ValueError("Derived assets require a named versioned transform")
        if (
            self.representation == "derived"
            and self.lineage_completeness == "complete"
            and not self.parents
            and not self.published_parents
        ):
            raise ValueError("Complete derivation must name exact retained parents")
        return self


class RegisterAsset(AssetModel):
    idempotency_key: str = Field(min_length=1, max_length=200)
    content: bytes = Field(min_length=1, max_length=5 * 1024 * 1024, repr=False)
    envelope: AssetEnvelope
    asset_id: Identifier | None = None
    expected_revision: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def update_identity(self) -> Self:
        if (self.asset_id is None) != (self.expected_revision == 0):
            raise ValueError("Updates require an asset identity and a positive expected revision")
        return self


class DataAssetRevision(AssetModel):
    ref: AssetRef
    envelope: AssetEnvelope
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    artifact_ref: str = Field(pattern=r"^[a-f0-9]{64}$")
    byte_length: int = Field(ge=1)
    capture_id: Identifier
    actor: str = Field(min_length=1, max_length=160)
    capture_method: str = Field(min_length=1, max_length=160)
    registered_at: datetime


class AssetQuery(AssetModel):
    scope_id: Identifier
    source_type: str | None = Field(default=None, max_length=160)
    after: Identifier | None = None
    limit: int = Field(default=50, ge=1, le=100)


class AssetPage(AssetModel):
    refs: tuple[AssetRef, ...]
    next_cursor: str | None = None


class AssetRegistry(Protocol):
    def register(self, command: RegisterAsset) -> AssetRef: ...
    def get(self, ref: AssetRef) -> DataAssetRevision: ...
    def read(self, ref: AssetRef) -> bytes: ...
    def list(self, query: AssetQuery) -> AssetPage: ...
