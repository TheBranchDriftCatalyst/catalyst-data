"""Production HTML masking; persistence and test snapshots belong to observers."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field, model_validator
from soupsieve import compile as compile_selector

from catalyst_data_sdk.pipelines.transformations import StageValue, TransformationStage


class HtmlMask(BaseModel):
    """First matching keep selector wins; all disjoint matches are retained in order.

    Selectors address structure, never words or claims. The complete configuration
    digest is part of the stage version so changed policies cannot alias old output.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str = Field(default="article", min_length=1)
    version: str = Field(default="1", min_length=1)
    keep: tuple[str, ...] = ("article", "main", '[role="main"]')
    exclude: tuple[str, ...] = (
        "script",
        "style",
        "noscript",
        "template",
        "nav",
        '[role="navigation"]',
        "body > header",
        "body > footer",
    )
    on_missing: Literal["fallback", "error"] = "fallback"
    min_text_characters: int = Field(default=80, ge=0)

    @model_validator(mode="after")
    def validate_selectors(self) -> HtmlMask:
        for selector in (*self.keep, *self.exclude):
            compile_selector(selector)
        return self

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


def apply_mask(capture: StageValue, mask: HtmlMask) -> StageValue:
    if capture.media_type.split(";", 1)[0].strip().lower() not in {
        "text/html",
        "application/xhtml+xml",
    }:
        raise ValueError("HTML masks require HTML input")
    soup = BeautifulSoup(capture.content, "html.parser")
    if soup.contains_replacement_characters:
        raise UnicodeError("HTML decoding lost characters")
    selected = ""
    roots = []
    for selector in mask.keep:
        matches = soup.select(selector)
        if matches:
            selected = selector
            # Nested matches must not duplicate paragraphs or tables.
            identities = {id(node) for node in matches}
            roots = [node for node in matches if not any(id(p) in identities for p in node.parents)]
            break
    warnings = []
    if not roots:
        if mask.keep and mask.on_missing == "error":
            raise ValueError("HTML mask did not match a content region")
        roots = [soup]
        if mask.keep:
            warnings.append("content_region_not_found")
    fragment = BeautifulSoup("\n".join(str(node) for node in roots), "html.parser")
    removed = {}
    for selector in mask.exclude:
        matches = fragment.select(selector)
        removed[selector] = len(matches)
        for node in reversed(matches):
            node.decompose()
    masked = str(fragment)
    text_count = len(fragment.get_text(" ", strip=True))
    if text_count < mask.min_text_characters:
        warnings.append("content_below_minimum")
    report = {
        "mask": mask.model_dump(mode="json"),
        "mask_sha256": mask.fingerprint,
        "source_sha256": capture.sha256,
        "selected_region": selected or "whole_document",
        "removed_nodes": removed,
        "warnings": warnings,
        "input_bytes": len(capture.content),
        "output_bytes": len(masked.encode()),
        "text_characters": text_count,
        "html": masked,
    }
    return StageValue(
        json.dumps(report, ensure_ascii=False, indent=2).encode(),
        "application/json",
        "degraded" if warnings else "complete",
    )


def mask_stages(mask: HtmlMask) -> tuple[TransformationStage, ...]:
    def mask_document(inputs: tuple[StageValue, ...]) -> StageValue:
        return apply_mask(inputs[0], mask)

    def masked_html(inputs: tuple[StageValue, ...]) -> StageValue:
        result = inputs[0]
        return StageValue(json.loads(result.content)["html"].encode(), "text/html", result.coverage)

    version = f"{mask.version}:{mask.fingerprint}"
    return (
        TransformationStage("extraction-mask", version, ("capture",), mask_document),
        TransformationStage("masked-document", version, ("extraction-mask",), masked_html),
    )
