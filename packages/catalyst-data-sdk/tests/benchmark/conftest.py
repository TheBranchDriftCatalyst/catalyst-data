"""Shared access to the cross-language parity fixture.

``fixtures/parity_report.json`` is written in the TypeScript scorer's
*normalized* shape (``chunkId`` / ``type`` / ``subject``) because that is the
shape ``scoreReport()`` consumes, and it is the single source of truth for both
sides of the parity check. The adapters below translate it into the canonical
``catalyst_contracts_core`` Python wire shape (``canonical_type``,
``provenance.chunk_id``, ``subject_text``) on the way into the Python scorer --
so the parity test also proves the scorer's field-name fallbacks line up with
what the TypeScript importer normalizes to.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


def _mention(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "text": row["text"],
        "canonical_type": row["type"],
        "provenance": {"chunk_id": row["chunkId"]},
    }
    for key in ("span_start", "span_end"):
        if key in row:
            out[key] = row[key]
    return out


def _assertion(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "subject_text": row["subject"],
        "predicate": row["predicate"],
        "object_text": row["object"],
        "provenance": {"chunk_id": row["chunkId"]},
    }


def _model(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": row["name"],
        "stats": row.get("stats", {}),
        "mentions": [_mention(m) for m in row.get("mentions", [])],
        "assertions": [_assertion(a) for a in row.get("assertions", [])],
    }
    # Absent means full coverage and must stay absent -- not an empty list.
    if "chunkIds" in row:
        out["chunk_ids"] = list(row["chunkIds"])
    if "supportsRelationships" in row:
        out["supports_relationships"] = row["supportsRelationships"]
    return out


@pytest.fixture(scope="session")
def parity_report() -> dict[str, Any]:
    """The shared fixture, translated into the Python wire shape."""
    raw = json.loads((FIXTURES / "parity_report.json").read_text(encoding="utf-8"))
    return {
        "chunks": raw["chunks"],
        "gold": {
            "mentions": [_mention(m) for m in raw["gold"]["mentions"]],
            "assertions": [_assertion(a) for a in raw["gold"]["assertions"]],
        },
        "models": [_model(m) for m in raw["models"]],
    }


@pytest.fixture(scope="session")
def typescript_scores() -> dict[str, dict[str, Any]]:
    """Scores produced by running the real TypeScript scorer on the fixture."""
    return json.loads((FIXTURES / "parity_scores_ts.json").read_text(encoding="utf-8"))
