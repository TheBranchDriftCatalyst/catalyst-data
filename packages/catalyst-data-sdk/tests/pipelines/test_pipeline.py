"""Pure SDK concordance contracts; no Dagster, database, model or network required."""

from datetime import UTC, datetime

import pytest
from catalyst_data_sdk import AssetEnvelope, AssetOrigin, AssetRef, DataAssetRevision
from catalyst_data_sdk.pipelines.concordance import (
    EntityMention,
    concord,
    extract_mentions,
    projection_metadata,
)


def mention(asset, identifier=None, namespace=None, label=None, scope="synthetic-scope"):
    return EntityMention(
        source_ref=AssetRef(scope_id=scope, asset_id=asset, revision=1),
        locator="synthetic.observation[0]",
        namespace=namespace,
        identifier=identifier,
        label=label,
    )


def test_names_do_not_merge_and_identifiers_are_namespaced_with_exact_sources():
    values = [
        mention("one", "1", "sec.cik", "Acme"),
        mention("two", "1", "sec.cik", "ACME INC"),
        mention("three", "1", "other.registry", "Acme"),
        mention("four", label="Acme"),
    ]
    result = concord(values)
    assert len(result) == 3 and sorted(len(row.mentions) for row in result) == [1, 1, 2]
    assert all(row.status == "needs_review" and row.label_collision for row in result)
    assert sum(row.basis == "unresolved_label" for row in result) == 1
    assert {m.source_ref.asset_id for row in result for m in row.mentions} == {
        "one",
        "two",
        "three",
        "four",
    }
    assert concord(list(reversed(values))) == result
    assert concord(values + [values[0]]) == result


def test_cross_scope_concordance_requires_an_explicit_future_authority_boundary():
    with pytest.raises(ValueError, match="scoped"):
        concord([mention("a", "1", "sec.cik"), mention("b", "1", "sec.cik", scope="foreign")])


@pytest.mark.parametrize("fields", [{"namespace": "sec.cik"}, {"identifier": "1"}, {}])
def test_partial_or_absent_identity_is_not_fabricated(fields):
    with pytest.raises(ValueError):
        mention("a", **fields)


def revision(envelope):
    return DataAssetRevision(
        ref=AssetRef(scope_id="scope", asset_id="asset", revision=3),
        envelope=envelope,
        content_sha256="a" * 64,
        artifact_ref="a" * 64,
        byte_length=42,
        capture_id="capture",
        actor="test",
        capture_method="supplied_bytes",
        registered_at=datetime.now(UTC),
    )


def test_sec_cik_is_derived_only_from_explicit_retained_filing_identity():
    envelope = AssetEnvelope(
        source_type="regulatory.sec.filing",
        representation="original_capture",
        media_type="text/html",
        title="PRIVATE SOURCE TITLE",
        origin=AssetOrigin(namespace="sec.edgar", native_key="0000123456:0000123456-26-000001:filing.htm"),
    )
    asset = revision(envelope)
    observed = extract_mentions(asset)
    assert len(observed) == 1 and observed[0].identifier == "0000123456"
    assert observed[0].source_ref == asset.ref and observed[0].label is None
    assert extract_mentions(revision(envelope.model_copy(update={"source_type": "news.article"}))) == ()
    assert "PRIVATE SOURCE TITLE" not in str(projection_metadata(asset))


def test_structured_mentions_cannot_override_their_source_revision():
    envelope = AssetEnvelope(
        source_type="synthetic.release",
        representation="original_capture",
        media_type="application/json",
        title="Synthetic",
        metadata={"entity_mentions": [{"label": "Synthetic", "source_ref": "forged"}]},
    )
    with pytest.raises(ValueError, match="Invalid structured"):
        extract_mentions(revision(envelope))
