"""Opt-in source descriptions: publication names are independent of private bindings."""

import json
from hashlib import sha256

from pydantic import Field

from catalyst_data_sdk import AssetModel, Identifier
from catalyst_data_sdk.sources.models import CatalystDataSource


class SourcePublication(AssetModel):
    public_id: Identifier
    provider_id: Identifier
    pipeline_id: str
    definition_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    operations: tuple[str, ...]


def describe_source(source: CatalystDataSource, *, public_id: str) -> SourcePublication:
    """Project only technical capability; omit subjects, locators and binding policy."""
    capabilities = source.provider.capabilities()
    operations = tuple(name for name in ("discover", "acquire") if getattr(capabilities, name))
    technical = {
        "public_id": public_id,
        "provider_id": capabilities.provider_id,
        "pipeline_id": source.pipeline_id,
        "operations": operations,
    }
    digest = sha256(json.dumps(technical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return SourcePublication(
        public_id=public_id,
        provider_id=capabilities.provider_id,
        pipeline_id=source.pipeline_id,
        definition_digest=digest,
        operations=operations,
    )
