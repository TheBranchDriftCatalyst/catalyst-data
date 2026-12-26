from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from pydantic import Field

from catalyst_data_sdk import AssetModel
from catalyst_data_sdk.providers.contracts import (
    AcquiredPayload,
    AcquisitionRequest,
    DiscoveryBatch,
    DiscoveryRequest,
    SourceBounds,
    SourceCapabilities,
    SourceObserver,
    SourceProfile,
    SourceReservation,
)

if TYPE_CHECKING:
    from catalyst_data_sdk.sources.models import CatalystDataSource, SourcePolicy


class ProviderDefinition(AssetModel):
    """Technical defaults, not authorization. Declared once beside the implementation."""

    provider_id: str
    version: str = "1"
    default_source_id: str
    parameter_keys: tuple[str, ...] = ()
    accepts_subjects: bool = False
    accepts_questions: bool = False
    bounds: SourceBounds = Field(default_factory=SourceBounds)
    pipeline_id: str = "document-extraction"


class DataProvider(ABC):
    @property
    @abstractmethod
    def definition(self) -> ProviderDefinition: ...

    @abstractmethod
    def capabilities(self) -> SourceCapabilities: ...

    def reservation_for(self) -> SourceReservation:
        return SourceReservation()

    def discover(
        self, request: DiscoveryRequest, *, limits: SourceReservation, observer: SourceObserver
    ) -> DiscoveryBatch:
        return DiscoveryBatch(coverage="unsupported", limitations=("discovery_unsupported",))

    def acquire(
        self, request: AcquisitionRequest, *, limits: SourceReservation, observer: SourceObserver
    ) -> AcquiredPayload:
        raise ValueError("Acquisition is unsupported by this provider")

    def bind(self, policy: SourcePolicy, *, source_id: str | None = None) -> CatalystDataSource:
        from catalyst_data_sdk.sources.models import CatalystDataSource

        definition = self.definition
        if self.capabilities().provider_id != definition.provider_id:
            raise ValueError("Provider definition identity mismatch")
        bounds = policy.bounds or definition.bounds
        if any(value > getattr(definition.bounds, key) for key, value in bounds.model_dump().items()):
            raise ValueError("Source policy exceeds provider limits")
        profile = SourceProfile(
            profile_id=source_id or definition.default_source_id,
            provider_id=definition.provider_id,
            enabled=policy.enabled and self.capabilities().configured,
            approved_subjects=policy.approved_subjects if definition.accepts_subjects else (),
            allow_public_questions=policy.allow_public_questions and definition.accepts_questions,
            allowed_parameter_keys=definition.parameter_keys,
            bounds=bounds,
            reservation=self.reservation_for(),
        )
        return CatalystDataSource(self, profile, definition.pipeline_id)
