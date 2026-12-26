"""Bounded, deterministic source-to-concordance operations, independent of orchestration."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from typing import Literal, Self

from pydantic import Field, JsonValue, model_validator

from catalyst_data_sdk import (
    AssetEnvelope,
    AssetHandling,
    AssetModel,
    AssetParent,
    AssetRef,
    AssetRegistry,
    DataAssetRevision,
    RegisterAsset,
)

PIPELINE_PREFIX = "catalyst.pipeline."
TRANSFORM_VERSION = "1"


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def fingerprint(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


class PinnedSource(AssetModel):
    ref: AssetRef
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class InputManifest(AssetModel):
    schema_version: Literal["1"] = "1"
    sources: tuple[PinnedSource, ...] = Field(min_length=1, max_length=100)


class EntityMention(AssetModel):
    source_ref: AssetRef
    locator: str = Field(min_length=1, max_length=1000)
    namespace: str | None = Field(default=None, min_length=1, max_length=160)
    identifier: str | None = Field(default=None, min_length=1, max_length=500)
    label: str | None = Field(default=None, min_length=1, max_length=300)

    @model_validator(mode="after")
    def identity_pair(self) -> Self:
        if (self.namespace is None) != (self.identifier is None):
            raise ValueError("An entity identifier requires its namespace")
        if self.identifier is None and self.label is None:
            raise ValueError("Entity observation has neither an identifier nor a label")
        return self


class MentionManifest(AssetModel):
    schema_version: Literal["1"] = "1"
    input_manifest: AssetRef
    mentions: tuple[EntityMention, ...] = Field(max_length=1000)
    unsupported_sources: tuple[AssetRef, ...] = Field(max_length=100)


class ConcordanceCandidate(AssetModel):
    candidate_id: str
    status: Literal["needs_review"] = "needs_review"
    basis: Literal["exact_namespaced_identifier", "unresolved_label"]
    mentions: tuple[EntityMention, ...]
    label_collision: bool = False


class ConcordanceManifest(AssetModel):
    schema_version: Literal["1"] = "1"
    mention_manifest: AssetRef
    candidates: tuple[ConcordanceCandidate, ...]
    unsupported_sources: tuple[AssetRef, ...]
    authority: Literal["candidates_only_no_entity_merge"] = "candidates_only_no_entity_merge"


def extract_mentions(asset: DataAssetRevision) -> tuple[EntityMention, ...]:
    """Only explicit structured observations; no inferred identity from document titles."""
    envelope = asset.envelope
    supplied = envelope.metadata.get("entity_mentions")
    if supplied is not None:
        if not isinstance(supplied, list) or len(supplied) > 10:
            raise ValueError("Structured entity observations exceed bounds or have invalid shape")
        result = []
        for index, entry in enumerate(supplied):
            if not isinstance(entry, dict) or set(entry) - {"namespace", "identifier", "label"}:
                raise ValueError("Invalid structured entity observation")
            result.append(
                EntityMention.model_validate(
                    {
                        **entry,
                        "source_ref": asset.ref,
                        "locator": f"envelope.metadata.entity_mentions[{index}]",
                    }
                )
            )
        return tuple(result)
    # The SEC connector retains cik:accession:document, not a ticker or inferred company name.
    if (
        envelope.source_type == "regulatory.sec.filing"
        and envelope.origin.namespace == "sec.edgar"
        and envelope.origin.native_key is not None
        and re.fullmatch(r"\d{10}:\d{10}-\d{2}-\d{6}:[^:]+", envelope.origin.native_key)
    ):
        return (
            EntityMention(
                source_ref=asset.ref,
                locator="envelope.origin.native_key:cik",
                namespace="sec.cik",
                identifier=envelope.origin.native_key.split(":")[0],
            ),
        )
    return ()


def concord(mentions: Sequence[EntityMention]) -> tuple[ConcordanceCandidate, ...]:
    """Group explicit identifiers within one scope; name similarity never merges entities."""
    if len(mentions) > 1000 or len({m.source_ref.scope_id for m in mentions}) > 1:
        raise ValueError("Concordance is bounded and scoped")
    groups: dict[str, list[EntityMention]] = {}
    labels: dict[str, set[str]] = {}
    for mention in mentions:
        identity = (
            [mention.source_ref.scope_id, mention.namespace, mention.identifier]
            if mention.identifier is not None
            else mention.model_dump(mode="json")
        )
        key = fingerprint(identity)
        if mention not in groups.setdefault(key, []):
            groups[key].append(mention)
        if mention.label:
            labels.setdefault(mention.label.casefold().strip(), set()).add(key)
    result = []
    for key, members in sorted(groups.items()):
        ordered = tuple(sorted(members, key=lambda m: canonical(m.model_dump(mode="json"))))
        result.append(
            ConcordanceCandidate(
                candidate_id=key,
                mentions=ordered,
                basis="exact_namespaced_identifier" if ordered[0].identifier is not None else "unresolved_label",
                label_collision=any(len(labels[m.label.casefold().strip()]) > 1 for m in ordered if m.label),
            )
        )
    return tuple(result)


class AssetPipeline:
    """Inject an authorized registry and a current-policy gate. Never fetches or calls an LLM."""

    def __init__(self, registry: AssetRegistry, scope_id: str, authorize: Callable[[AssetRef], None]):
        self.registry, self.scope_id, self.authorize = registry, scope_id, authorize

    def _read(self, ref: AssetRef) -> bytes:
        if ref.scope_id != self.scope_id:
            raise ValueError("Pipeline source belongs to another scope")
        self.authorize(ref)
        return self.registry.read(ref)

    def _save(self, stage: str, value: AssetModel, parents: Sequence[AssetRef]) -> AssetRef:
        content = value.model_dump_json().encode()
        unique = {canonical(ref.model_dump()): ref for ref in parents}
        ordered = [unique[key] for key in sorted(unique)]
        handling = AssetHandling(
            classification="private",
            retain="allowed",
            index_text=True,
            model_process="unknown",
            export="unknown",
        )
        envelope = AssetEnvelope(
            source_type=PIPELINE_PREFIX + stage,
            representation="derived",
            media_type="application/json",
            title="Catalyst " + stage.replace("_", " "),
            parents=tuple(AssetParent(ref=ref, relation="derived_from") for ref in ordered),
            transform="catalyst." + stage,
            transform_version=TRANSFORM_VERSION,
            lineage_completeness="complete",
            handling=handling,
            metadata={"authority": "derived_candidates_not_independent_evidence"},
        )
        key = fingerprint({"stage": stage, "version": TRANSFORM_VERSION, "body": value.model_dump(mode="json")})
        return self.registry.register(
            RegisterAsset(idempotency_key="pipeline:" + key, content=content, envelope=envelope)
        )

    def pin(self, refs: Sequence[AssetRef]) -> AssetRef:
        if not 1 <= len(refs) <= 100 or len(set(canonical(r.model_dump()) for r in refs)) != len(refs):
            raise ValueError("Select 1–100 distinct exact source revisions")
        sources = []
        for ref in sorted(refs, key=lambda r: canonical(r.model_dump())):
            content = self._read(ref)
            if self.registry.get(ref).envelope.source_type.startswith(PIPELINE_PREFIX):
                raise ValueError("Select original source assets, not prior pipeline outputs")
            sources.append(PinnedSource(ref=ref, sha256=hashlib.sha256(content).hexdigest()))
        return self._save("input_manifest", InputManifest(sources=tuple(sources)), refs)

    def mentions(self, input_ref: AssetRef) -> AssetRef:
        if self.registry.get(input_ref).envelope.source_type != PIPELINE_PREFIX + "input_manifest":
            raise ValueError("Expected an exact pipeline input manifest")
        inputs = InputManifest.model_validate_json(self._read(input_ref))
        mentions: list[EntityMention] = []
        unsupported: list[AssetRef] = []
        for source in inputs.sources:
            if hashlib.sha256(self._read(source.ref)).hexdigest() != source.sha256:
                raise ValueError("Pinned source hash differs from retained content")
            found = extract_mentions(self.registry.get(source.ref))
            mentions.extend(found)
            if not found:
                unsupported.append(source.ref)
        return self._save(
            "entity_mentions",
            MentionManifest(
                input_manifest=input_ref,
                mentions=tuple(mentions),
                unsupported_sources=tuple(unsupported),
            ),
            [input_ref],
        )

    def concordance(self, mention_ref: AssetRef) -> AssetRef:
        if self.registry.get(mention_ref).envelope.source_type != PIPELINE_PREFIX + "entity_mentions":
            raise ValueError("Expected an exact entity-observation manifest")
        body = MentionManifest.model_validate_json(self._read(mention_ref))
        # Recheck every exact source before consuming an older observation manifest.
        inputs = InputManifest.model_validate_json(self._read(body.input_manifest))
        expected = {canonical(source.ref.model_dump()): source.sha256 for source in inputs.sources}
        for source in inputs.sources:
            if hashlib.sha256(self._read(source.ref)).hexdigest() != source.sha256:
                raise ValueError("Pinned source hash differs from retained content")
        if any(canonical(m.source_ref.model_dump()) not in expected for m in body.mentions):
            raise ValueError("Entity observation lacks a pinned source")
        output = ConcordanceManifest(
            mention_manifest=mention_ref,
            candidates=concord(body.mentions),
            unsupported_sources=body.unsupported_sources,
        )
        return self._save("concordance_candidates", output, [mention_ref])


def projection_metadata(asset: DataAssetRevision) -> dict[str, JsonValue]:
    """Allowlisted catalog metadata; never titles, native IDs, source bodies or prompts."""
    return {
        "sdk/ref": asset.ref.model_dump(mode="json"),
        "sdk/sha256": asset.content_sha256,
        "sdk/byte_length": asset.byte_length,
        "sdk/source_type": asset.envelope.source_type,
        "sdk/representation": asset.envelope.representation,
    }
