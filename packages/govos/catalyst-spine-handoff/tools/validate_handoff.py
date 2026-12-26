#!/usr/bin/env python3
"""Validate documentation and fixture integrity; never claims application tests ran."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BASELINE: dict[str, str] = {'INPUT_REVIEW.md': '0d0ae58620b8b312ed88621e02490b18c6a073003e4e37de94feeac25fbfc7d1', 'input/original-government-charts.md': 'e7b20a972d1d073107893b308e2317bfb60392ff650ff7bb2a4fe209c910681b', 'input/source-nodes.csv': '1d10607e9f76e7edcd6414bf0aa3bf59a6bd6facd5bf29b8f701a9c947302fd0', 'input/source-relations.csv': '233abfae035e7bd5621f8fe248df5b50525624fadd0c055fe7015646173b3bc7', 'input/inventory-manifest.json': '6bba344954840a6c3e94c80f417c3e7bd055537fb307548b6be079b60741a17e'}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def csv_rows(name: str) -> list[dict[str, str]]:
    with (ROOT / name).open(newline="", encoding="utf-8") as source:
        return list(csv.DictReader(source))


def validate() -> dict[str, Any]:
    errors: list[str] = []
    check_results: dict[str, bool] = {}

    def check(name: str, ok: bool, message: str) -> None:
        check_results[name] = ok
        if not ok:
            errors.append(message)

    check("original_review_and_inventory_bytes_preserved",
          all((ROOT / name).is_file() and digest(ROOT / name) == expected
              for name, expected in BASELINE.items()),
          "Original input/review content changed.")

    manifest = json.loads((ROOT / "input/inventory-manifest.json").read_text())
    nodes = csv_rows("input/source-nodes.csv")
    edges = csv_rows("input/source-relations.csv")
    check("inventory_counts_match_original",
          len(nodes) == manifest["node_definition_occurrences"] == 232
          and len(edges) == manifest["explicit_arrow_occurrences"] == 166,
          "Source inventory occurrence counts differ.")
    ids = [row["occurrence_id"] for row in nodes + edges]
    check("unique_inventory_occurrence_ids", len(ids) == len(set(ids)),
          "Duplicate inventory occurrence ID.")
    check("inventory_marked_unreviewed",
          all(row["disposition"] == "pending_review" for row in nodes + edges),
          "Mechanically extracted inventory was silently promoted.")
    defined = {(row["chart_id"], row["source_local_id"]) for row in nodes}
    check("all_explicit_arrow_endpoints_resolve_within_source_chart",
          all((row["chart_id"], endpoint) in defined for row in edges
              for endpoint in (row["source_local_id"], row["target_local_id"])),
          "Source arrow references an unknown chart-local endpoint.")

    json_paths = sorted(ROOT.rglob("*.json"))
    invalid_json: list[str] = []
    for path in json_paths:
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError) as exc:
            invalid_json.append(f"{path.relative_to(ROOT)}: {exc}")
    check("json_files_parse", not invalid_json, "; ".join(invalid_json))

    bad_fences: list[str] = []
    bad_links: list[str] = []
    bad_json_blocks: list[str] = []
    source_anchors = set(re.findall(r'<a id="([^"]+)"',
                                   (ROOT / "SOURCES.md").read_text()))
    source_refs: set[str] = set()
    for path in sorted(ROOT.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        if len(re.findall(r"^\s*```", text, flags=re.M)) % 2:
            bad_fences.append(str(path.relative_to(ROOT)))
        for block in re.findall(r"^```json\s*\n(.*?)^```", text, re.M | re.S):
            try:
                json.loads(block)
            except ValueError as exc:
                bad_json_blocks.append(f"{path.relative_to(ROOT)}: {exc}")
        for link in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
            if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", link) or link.startswith("#"):
                continue
            target, _, anchor = link.partition("#")
            dest = path.parent / target
            if not dest.is_file():
                bad_links.append(f"{path.relative_to(ROOT)} -> {link}")
            elif dest.resolve() == (ROOT / "SOURCES.md").resolve():
                source_refs.add(anchor)
                if anchor not in source_anchors:
                    bad_links.append(f"Unknown source anchor: {link}")
    check("markdown_code_fences_balanced", not bad_fences, str(bad_fences))
    check("json_fenced_examples_parse", not bad_json_blocks, str(bad_json_blocks))
    check("relative_links_and_source_anchors_resolve", not bad_links, str(bad_links))

    interpretation = json.loads((ROOT / "examples/interpretation-proposal.json").read_text())
    evidence = interpretation["evidence_records"][0]
    artifact = ROOT / "examples" / evidence["artifact_ref"]
    check("synthetic_evidence_checksum_matches_fixture",
          artifact.is_file() and digest(artifact) == evidence["content_sha256"],
          "Synthetic source checksum does not match bundled bytes.")
    config = json.loads((ROOT / "examples/configuration-snapshot.json").read_text())
    control = {key: value for key, value in config.items()
               if key not in {"example_only", "spine_revision", "configuration_revision", "configuration_digest"}}
    control_hash = hashlib.sha256(json.dumps(control, sort_keys=True,
                                            separators=(",", ":")).encode()).hexdigest()
    check("configuration_example_digest_matches", control_hash == config["configuration_digest"],
          "Configuration fixture digest mismatch.")

    spec = (ROOT / "SPEC.md").read_text()
    prompt = (ROOT / "AGENT_PROMPT.md").read_text()
    forbidden = ["Store compact provenance records in Neo4j:",
                 "Use one `SpineState` node per dataset",
                 "Store durable `DomainEvent` nodes in Neo4j",
                 "Neo4j holds institutional identities, reviewed assertions",
                 "Neo4j unavailable: readiness fails and mutations fail"]
    check("obsolete_v01_authority_phrases_removed",
          not any(phrase in spec + prompt for phrase in forbidden),
          "Obsolete v0.1 authoritative Neo4j instruction remains.")
    check("required_v02_topics_present",
          all(term in spec for term in ["PostgreSQL", "Dagster", "MCP", "InterpretationRun",
                                         "publication_mode", "dataset_epoch", "publication_serial",
                                         "desired_projection_revision", "REPORTED_OCCUPANT"]),
          "Required v0.2 topic is missing from the main specification.")
    check("numbered_spec_sections_complete",
          [int(n) for n in re.findall(r"^## (\d+)\.", spec, re.M)] == list(range(20)),
          "Main specification section numbering is missing or duplicated.")

    return {
        "scope": "handoff_artifacts_only",
        "handoff_version": "0.2",
        "validation_passed": not errors,
        "checks": check_results,
        "source_sha256": digest(ROOT / "input/original-government-charts.md"),
        "node_definition_occurrences": len(nodes),
        "explicit_arrow_occurrences": len(edges),
        "mermaid_charts_in_original": manifest["mermaid_chart_count"],
        "json_files_checked": len(json_paths),
        "source_anchors_referenced": sorted(source_refs),
        "application_implemented": False,
        "application_tests_run": False,
        "databases_started": False,
        "live_dagster_or_mcp_or_llm_run": False,
        "current_officeholders_verified_or_seeded": False,
        "sibling_repository_inspected": False,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-report", action="store_true",
                        help="Write HANDOFF_CHECKS.json after validating the package.")
    args = parser.parse_args()
    result = validate()
    output = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.write_report:
        (ROOT / "HANDOFF_CHECKS.json").write_text(output, encoding="utf-8")
    sys.stdout.write(output)
    return 0 if result["validation_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
