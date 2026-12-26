"""Published source aliases never reveal local policy/subject identifiers."""

from catalyst_data_sdk.catalog.sources import describe_source
from catalyst_data_sdk.providers import DataProvider, ProviderDefinition
from catalyst_data_sdk.providers.contracts import PublicSubject, SourceCapabilities
from catalyst_data_sdk.sources import SourcePolicy


class Provider(DataProvider):
    definition = ProviderDefinition(
        provider_id="synthetic.public", default_source_id="PRIVATE_PROFILE", accepts_subjects=True
    )

    def capabilities(self):
        return SourceCapabilities(provider_id="synthetic.public", configured=True, discover=True, acquire=False)


def test_public_source_descriptor_is_explicit_redacted_and_stable():
    provider = Provider()
    source = provider.bind(
        SourcePolicy(enabled=True, approved_subjects=(PublicSubject(namespace="sec.cik", value="PRIVATE_SUBJECT"),))
    )
    description = describe_source(source, public_id="public-filings")
    assert "PRIVATE" not in description.model_dump_json()
    assert description.operations == ("discover",)
    changed_policy = provider.bind(SourcePolicy(enabled=False), source_id="ANOTHER_PRIVATE_PROFILE")
    assert describe_source(changed_policy, public_id="public-filings") == description
    assert describe_source(source, public_id="other").definition_digest != description.definition_digest
