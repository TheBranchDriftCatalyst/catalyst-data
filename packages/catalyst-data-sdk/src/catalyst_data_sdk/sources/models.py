from __future__ import annotations

from dataclasses import dataclass

from catalyst_data_sdk import AssetModel
from catalyst_data_sdk.providers.contracts import (
    PublicSubject,
    ResearchSourceProvider,
    SourceBounds,
    SourceProfile,
)


class SourcePolicy(AssetModel):
    enabled: bool = False
    approved_subjects: tuple[PublicSubject, ...] = ()
    allow_public_questions: bool = False
    bounds: SourceBounds | None = None


@dataclass(frozen=True)
class CatalystDataSource:
    provider: ResearchSourceProvider
    profile: SourceProfile
    pipeline_id: str = "document-extraction"

    def __post_init__(self) -> None:
        if self.provider.capabilities().provider_id != self.profile.provider_id:
            raise ValueError("Source provider identity mismatch")

    @property
    def source_id(self) -> str:
        return self.profile.profile_id
