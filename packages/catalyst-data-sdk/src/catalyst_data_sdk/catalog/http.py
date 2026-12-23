"""Optional HTTP transport; requests never register assets or acquire provider data."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any, TypeVar
from urllib.parse import quote, urlsplit

from pydantic import BaseModel

from catalyst_data_sdk.catalog.contracts import (
    CatalogDescription,
    CatalogEntry,
    CatalogPage,
    ChangePage,
    PublishedRef,
)

if TYPE_CHECKING:
    import httpx

T = TypeVar("T", bound=BaseModel)

_HTTPX_REQUIRED = (
    "catalyst_data_sdk.catalog.http requires the optional 'httpx' dependency. "
    "Install it with: pip install 'catalyst-data-sdk[http]' "
    "(or pass an already-constructed client as HttpCatalog(..., client=...))."
)


def _httpx_module() -> Any:
    """Import httpx on demand so the SDK stays importable without the 'http' extra."""
    try:
        import httpx
    except ModuleNotFoundError as error:  # pragma: no cover - exercised without the extra
        raise ImportError(_HTTPX_REQUIRED) from error
    return httpx


class CatalogUnavailable(ValueError):
    pass


class HttpCatalog:
    def __init__(self, url: str, publisher_id: str, token: str, client: httpx.Client | None = None):
        parsed = urlsplit(url)
        if (
            parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or (
                parsed.scheme != "https"
                and not (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"})
            )
        ):
            raise ValueError("Catalog transport requires HTTPS or local loopback HTTP")
        self.url = url.rstrip("/")
        self.publisher_id = publisher_id
        self._token = token
        self._owned = client is None
        self.client = client or _httpx_module().Client(timeout=15, trust_env=False, follow_redirects=False)

    def close(self) -> None:
        if self._owned:
            self.client.close()

    def _fetch(self, path: str, params: dict[str, Any] | None = None, limit: int = 2 * 1024 * 1024) -> bytes:
        try:
            with self.client.stream(
                "GET",
                self.url + path,
                params=params,
                headers={"Authorization": "Bearer " + self._token},
            ) as response:
                response.raise_for_status()
                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > limit:
                        raise ValueError("Response exceeds bounds")
                return bytes(content)
        except Exception:
            pass
        raise CatalogUnavailable("Catalog request unavailable, unauthorized, or outside bounds")

    def _model(self, model: type[T], path: str, params: dict[str, Any] | None = None) -> T:
        content = self._fetch(path, params)
        try:
            return model.model_validate_json(content)
        except ValueError:
            pass
        raise CatalogUnavailable("Invalid catalog response contract")

    def _entry(self, entry: CatalogEntry) -> CatalogEntry:
        if entry.ref.publisher_id != self.publisher_id:
            raise CatalogUnavailable("Unexpected publisher identity")
        return entry

    def describe(self) -> CatalogDescription:
        result = self._model(CatalogDescription, "")
        if result.publisher_id != self.publisher_id:
            raise CatalogUnavailable("Unexpected publisher identity")
        return result

    def listing(self, scope: str, after: str | None = None) -> CatalogPage:
        result = self._model(
            CatalogPage,
            "/scopes/" + quote(scope, safe="") + "/assets",
            {"after": after} if after else None,
        )
        for entry in result.entries:
            self._entry(entry)
            if entry.ref.asset.scope_id != scope:
                raise CatalogUnavailable("Unexpected scope")
        return result

    def changes(self, scope: str, after: int) -> ChangePage:
        result = self._model(ChangePage, "/scopes/" + quote(scope, safe="") + "/changes", {"after": after})
        if result.next_cursor < after:
            raise CatalogUnavailable("Catalog cursor moved backwards")
        for change in result.changes:
            self._entry(change.entry)
            if change.entry.ref.asset.scope_id != scope:
                raise CatalogUnavailable("Unexpected scope")
        return result

    def _path(self, ref: PublishedRef) -> str:
        if ref.publisher_id != self.publisher_id:
            raise CatalogUnavailable("Foreign publisher")
        return "/scopes/" + quote(ref.asset.scope_id, safe="") + "/assets/" + quote(ref.asset.asset_id, safe="")

    def resolve(self, ref: PublishedRef) -> CatalogEntry:
        entry = self._entry(self._model(CatalogEntry, self._path(ref), {"revision": ref.asset.revision}))
        if entry.ref != ref:
            raise CatalogUnavailable("Exact revision mismatch")
        return entry

    def read(self, ref: PublishedRef) -> bytes:
        entry = self.resolve(ref)
        if entry.availability != "available":
            raise CatalogUnavailable("Exact revision is not available for export")
        content = self._fetch(self._path(ref) + "/content", {"revision": ref.asset.revision}, limit=40 * 1024 * 1024)
        if len(content) != entry.byte_length or hashlib.sha256(content).hexdigest() != entry.sha256:
            raise CatalogUnavailable("Retained content failed integrity verification")
        return content
