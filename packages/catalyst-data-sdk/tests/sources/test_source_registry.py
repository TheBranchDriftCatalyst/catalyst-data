"""Host policy updates and provider identity share one authoritative binding."""

import pytest
from catalyst_data_sdk.providers import DataProvider, ProviderDefinition
from catalyst_data_sdk.providers.contracts import SourceCapabilities
from catalyst_data_sdk.sources import DataSourceRegistry, SourcePolicy, SourceUnavailable


class SyntheticProvider(DataProvider):
    definition = ProviderDefinition(provider_id="synthetic.example", default_source_id="example.public")

    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            provider_id="synthetic.example",
            configured=True,
            discover=True,
            acquire=False,
            synthetic=True,
        )


def test_profile_replacement_controls_resolution_and_extensions():
    provider = SyntheticProvider()
    source = provider.bind(SourcePolicy(enabled=True))
    registry = DataSourceRegistry([source])
    assert registry.resolve("synthetic.example", "example.public", "discover")[0] is provider
    disabled = source.profile.model_copy(update={"enabled": False})
    registry.replace_profile(disabled)
    assert registry.sources[source.source_id].profile == disabled
    assert registry.profiles[source.source_id] == disabled
    for candidate in (registry, registry.extend()):
        with pytest.raises(SourceUnavailable, match="source_not_configured"):
            candidate.resolve("synthetic.example", "example.public", "discover")


def test_profiles_are_read_only_and_rebinding_cannot_change_provider():
    source = SyntheticProvider().bind(SourcePolicy(enabled=True))
    registry = DataSourceRegistry([source])
    with pytest.raises(TypeError):
        registry.profiles[source.source_id] = source.profile
    with pytest.raises(SourceUnavailable):
        registry.replace_profile(source.profile.model_copy(update={"provider_id": "other.provider"}))
    assert registry.sources[source.source_id] == source
