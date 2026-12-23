from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from types import MappingProxyType

from catalyst_data_sdk.providers.contracts import (
    DiscoveryRequest,
    ResearchSourceProvider,
    SourceCapabilities,
    SourceProfile,
)
from catalyst_data_sdk.sources.models import CatalystDataSource


class SourceUnavailable(ValueError):
    """Bounded configuration failure, never a remote response body."""


class DataSourceRegistry:
    def __init__(
        self,
        sources: Iterable[CatalystDataSource] = (),
        *,
        providers: Iterable[ResearchSourceProvider] = (),
    ):
        self.providers: dict[str, ResearchSourceProvider] = {}
        self.sources: dict[str, CatalystDataSource] = {}
        for provider in providers:
            self._register_provider(provider)
        for source in sources:
            self._register_provider(source.provider)
            if source.source_id in self.sources:
                raise ValueError("Source ID collides with an existing source")
            self.sources[source.source_id] = source

    def register_source(self, source: CatalystDataSource) -> None:
        """Add a host-authorized binding; identical replay is idempotent."""
        existing = self.sources.get(source.source_id)
        if existing is not None:
            if existing == source:
                return
            raise ValueError("Source ID collides with an existing source")
        self._register_provider(source.provider)
        self.sources[source.source_id] = source

    @property
    def profiles(self) -> Mapping[str, SourceProfile]:
        """Read-only policy projection; source bindings remain authoritative."""
        return MappingProxyType({key: source.profile for key, source in self.sources.items()})

    def replace_profile(self, profile: SourceProfile) -> None:
        source = self.sources.get(profile.profile_id)
        if source is None or source.profile.provider_id != profile.provider_id:
            raise SourceUnavailable("source_profile_unknown")
        self.sources[profile.profile_id] = replace(source, profile=profile)

    def _register_provider(self, provider: ResearchSourceProvider) -> None:
        identity = provider.capabilities().provider_id
        if identity in self.providers and self.providers[identity] is not provider:
            raise ValueError("Provider ID collides with a different implementation instance")
        self.providers[identity] = provider

    def extend(self, *sources: CatalystDataSource) -> DataSourceRegistry:
        return DataSourceRegistry((*self.sources.values(), *sources), providers=self.providers.values())

    def capabilities(self) -> list[SourceCapabilities]:
        return [provider.capabilities() for provider in self.providers.values()]

    def resolve(
        self, provider_id: str, profile_id: str, operation: str
    ) -> tuple[ResearchSourceProvider, SourceProfile]:
        source = self.sources.get(profile_id)
        if source is None or source.profile.provider_id != provider_id:
            raise SourceUnavailable("source_profile_unknown")
        provider, profile = source.provider, source.profile
        capabilities = provider.capabilities()
        if not profile.enabled or not capabilities.configured:
            raise SourceUnavailable("source_not_configured")
        if operation not in {"discover", "acquire"} or not getattr(capabilities, operation):
            raise SourceUnavailable("source_operation_unsupported")
        return provider, profile

    def validate_discovery(
        self, provider_id: str, request: DiscoveryRequest
    ) -> tuple[ResearchSourceProvider, SourceProfile]:
        provider, profile = self.resolve(provider_id, request.profile_id, "discover")
        approved = {(subject.namespace, subject.value) for subject in profile.approved_subjects}
        if any((subject.namespace, subject.value) not in approved for subject in request.subjects):
            raise SourceUnavailable("source_subject_not_approved")
        if request.question and not profile.allow_public_questions:
            raise SourceUnavailable("source_question_not_approved")
        if set(request.parameters) - set(profile.allowed_parameter_keys):
            raise SourceUnavailable("source_parameters_not_approved")
        if any(getattr(request.bounds, key) > maximum for key, maximum in profile.bounds.model_dump().items()):
            raise SourceUnavailable("source_request_exceeds_profile")
        return provider, profile

    @classmethod
    def from_profiles(
        cls, providers: Mapping[str, ResearchSourceProvider], profiles: Mapping[str, SourceProfile]
    ) -> DataSourceRegistry:
        for identity, provider in providers.items():
            if identity != provider.capabilities().provider_id:
                raise ValueError("Provider identity does not match its static registration")
        for identity, profile in profiles.items():
            if identity != profile.profile_id or profile.provider_id not in providers:
                raise ValueError("Profile does not name a registered provider")
        return cls(
            (CatalystDataSource(providers[p.provider_id], p) for p in profiles.values()),
            providers=providers.values(),
        )
