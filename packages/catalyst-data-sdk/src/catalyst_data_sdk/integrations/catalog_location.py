"""Opt-in code location: CATAlYST_CATALOG_CLIENTS_FILE points to private consumer config."""

import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, SecretStr

from catalyst_data_sdk.catalog.http import HttpCatalog
from catalyst_data_sdk.integrations.federated_catalog import federated_definitions


class Publisher(BaseModel):
    model_config = ConfigDict(extra="forbid")
    publisher_id: str
    url: str
    token: SecretStr


class Clients(BaseModel):
    model_config = ConfigDict(extra="forbid")
    publishers: tuple[Publisher, ...]


def configured_clients() -> dict[str, HttpCatalog]:
    path = Path(os.environ["CATALYST_CATALOG_CLIENTS_FILE"]).expanduser()
    if path.stat().st_mode & 0o077 or path.stat().st_size > 65536:
        raise ValueError("Catalog consumer configuration must be private and bounded")
    config = Clients.model_validate_json(path.read_bytes())
    if len({p.publisher_id for p in config.publishers}) != len(config.publishers):
        raise ValueError("Duplicate publisher identity")
    return {p.publisher_id: HttpCatalog(p.url, p.publisher_id, p.token.get_secret_value()) for p in config.publishers}


defs = federated_definitions(configured_clients())
