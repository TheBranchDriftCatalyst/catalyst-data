"""Federated discovery contracts. Storage, acquisition and authorization remain host-owned."""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import Field, JsonValue

from catalyst_data_sdk import AssetModel, Identifier
from catalyst_data_sdk import PublishedRef as PublishedRef
from catalyst_data_sdk.catalog.sources import SourcePublication


class CheckReceipt(AssetModel):
    check: str
    subject_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["passed", "warning", "failed", "incomplete"]
    passed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)
    warnings: int = Field(default=0, ge=0)
    tested_at: str | None = None
    details: dict[str, JsonValue] = Field(default_factory=dict)
    differences: tuple[dict[str, JsonValue], ...] = ()
    difference_count: int = Field(default=0, ge=0)


class CatalogEntry(AssetModel):
    ref: PublishedRef
    kind: Literal["asset", "snapshot"] = "asset"
    source_type: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    byte_length: int = Field(ge=1)
    parents: tuple[PublishedRef, ...] = ()
    restricted_parent_count: int = Field(default=0, ge=0)
    availability: Literal["available", "restricted", "unavailable"]
    checks: tuple[CheckReceipt, ...] = ()


class CatalogScope(AssetModel):
    scope_id: Identifier
    checkpoint: int = Field(ge=0)


class CatalogDescription(AssetModel):
    version: Literal["1"] = "1"
    publisher_id: Identifier
    scopes: tuple[CatalogScope, ...]
    sources: tuple[SourcePublication, ...] = ()


class CatalogPage(AssetModel):
    entries: tuple[CatalogEntry, ...]
    next_cursor: str | None = None


class CatalogChange(AssetModel):
    event_id: str
    entry: CatalogEntry


class ChangePage(AssetModel):
    changes: tuple[CatalogChange, ...]
    next_cursor: int = Field(ge=0)


class CatalogProvider(Protocol):
    def describe(self) -> CatalogDescription: ...
    def listing(self, scope: str, after: str | None = None) -> CatalogPage: ...
    def changes(self, scope: str, after: int) -> ChangePage: ...
    def resolve(self, ref: PublishedRef) -> CatalogEntry: ...
    def read(self, ref: PublishedRef) -> bytes: ...
