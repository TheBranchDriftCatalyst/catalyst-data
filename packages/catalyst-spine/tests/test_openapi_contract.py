"""The OpenAPI schema must stay generatable into a USEFUL typed client.

WHY THIS EXISTS. Every handler once returned `dict[str, Any]`, so FastAPI emitted
`{"type": "object", "additionalProperties": true}` for each 200 and the document
carried **zero component schemas**. Nothing failed. Tests passed, the API worked, the
schema was served — and a TypeScript client generated from it would have been
`Record<string, unknown>` for every response. That is worse than no client, because
it looks typed.

SPEC §16 requires generated API schemas; ADR-0013 §5 makes a generated client the
only sanctioned way a consumer depends on the spine; ADR-0015 builds the frontend on
one. All three are empty promises if a handler quietly returns a bare dict, and a
reviewer will not notice — the defect is invisible at the call site and only shows up
two layers downstream.

So these tests check the PROPERTY the client generator actually needs, not that
someone remembered a convention.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute

from catalyst_spine.api.main import app

REPO_ROOT = Path(__file__).resolve().parents[3]
COMMITTED_SCHEMA = REPO_ROOT / "packages" / "catalyst-spine" / "openapi.json"

#: Routes FastAPI adds for itself, which carry no response model by design.
_BUILTIN_PATHS = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


def _api_routes() -> list[APIRoute]:
    return [r for r in app.routes if isinstance(r, APIRoute) and r.path not in _BUILTIN_PATHS]


def test_there_are_routes_to_check() -> None:
    """Guard the guard: if route discovery breaks, the rest passes vacuously."""
    assert len(_api_routes()) >= 4, (
        "Found almost no routes — the discovery below is probably broken, which would "
        "make every other test in this file pass while checking nothing."
    )


@pytest.mark.parametrize("route", _api_routes(), ids=lambda r: f"{r.path}")
def test_every_route_declares_a_response_model(route: APIRoute) -> None:
    """Each endpoint declares a concrete Pydantic response model.

    `dict[str, Any]` is the specific thing being banned: it is what FastAPI turns into
    an untyped object, and it is the natural thing to write while scaffolding.
    """
    assert route.response_model is not None, (
        f"{route.path} declares no response_model. A bare return annotation produces "
        f"`additionalProperties: true` in the schema and `Record<string, unknown>` in "
        f"the generated client. Add a model in catalyst_spine.api.schemas."
    )
    assert route.response_model is not dict, f"{route.path} returns a bare dict."
    origin = getattr(route.response_model, "__origin__", None)
    assert origin is not dict, (
        f"{route.path} returns {route.response_model!r}. A parameterised dict still "
        f"generates an untyped object — declare a Pydantic model instead."
    )


def test_schema_has_component_schemas() -> None:
    """The document must actually contain named types.

    This is the check that would have caught the original defect: paths existed, the
    API worked, and `components.schemas` was empty.
    """
    schema: dict[str, Any] = app.openapi()
    components = schema.get("components", {}).get("schemas", {})
    assert components, (
        "The OpenAPI document declares ZERO component schemas. Every response is an "
        "untyped object and the generated client would be useless."
    )


@pytest.mark.parametrize("route", _api_routes(), ids=lambda r: f"{r.path}")
def test_no_200_response_is_an_untyped_object(route: APIRoute) -> None:
    """No success response may be a free-form object.

    Checks the emitted document rather than the Python annotation, because the
    document is what the generator consumes — and the two can disagree.
    """
    schema: dict[str, Any] = app.openapi()
    for method in (m.lower() for m in route.methods or []):
        operation = schema["paths"].get(route.path, {}).get(method)
        if not operation:
            continue
        for code, response in operation.get("responses", {}).items():
            if not code.startswith("2"):
                continue
            body = response.get("content", {}).get("application/json", {}).get("schema")
            if body is None:
                continue
            assert body.get("additionalProperties") is not True, (
                f"{method.upper()} {route.path} returns a free-form object for {code}. "
                f"The generated TS type would be Record<string, unknown>."
            )
            assert "$ref" in body or body.get("type") != "object" or "properties" in body, (
                f"{method.upper()} {route.path} returns an object with no $ref and no "
                f"properties for {code} — nothing for a generator to work with."
            )


def test_projection_status_keeps_the_two_revisions_separate() -> None:
    """ADR-0001's contract, asserted on the schema itself.

    SPEC §13.1 forbids mixing a graph revision and a canonical revision into one
    apparently-single-revision result, and ADR-0007 makes an entire screen depend on
    telling them apart. A single `revision` field — or one of the two quietly dropped
    — would break that at the type level, where it is hardest to notice and most
    expensive to unwind once consumers exist.
    """
    schema: dict[str, Any] = app.openapi()
    model = schema["components"]["schemas"].get("ProjectionStatus")
    assert model is not None, "ProjectionStatus is missing from the schema."
    properties = model.get("properties", {})
    for field in ("authoritative_revision", "projection_revision", "projection_state"):
        assert field in properties, (
            f"ProjectionStatus lost `{field}`. The two revisions must stay separate "
            f"and separately nullable — see ADR-0001 and SPEC §13.1."
        )


def test_committed_schema_is_current() -> None:
    """`packages/catalyst-spine/openapi.json` matches what the app emits.

    The committed file is what the TS client is generated from (ADR-0015), so drift
    here means the frontend is typed against an API that no longer exists. CI
    regenerates and fails on a dirty tree; this is the same check, locally.
    """
    assert COMMITTED_SCHEMA.exists(), (
        f"{COMMITTED_SCHEMA} is missing. Regenerate with: uv run spine openapi --out "
        f"packages/catalyst-spine/openapi.json"
    )
    expected = json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"
    actual = COMMITTED_SCHEMA.read_text()
    assert actual == expected, (
        "The committed openapi.json is stale. Regenerate it:\n"
        "  uv run spine openapi --out packages/catalyst-spine/openapi.json"
    )


def test_schema_generates_offline_without_a_server() -> None:
    """`spine openapi` must work with no server and no database.

    If generation needed a live spine, CI and a clean checkout would both need a
    running backend — forfeiting SPEC §17.1's clean-checkout property, which is the
    whole reason the schema is committed rather than fetched.
    """
    result = subprocess.run(
        [str(Path(sys.executable).parent / "spine"), "openapi"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"`spine openapi` failed:\n{result.stderr}"
    document = json.loads(result.stdout)
    assert document["components"]["schemas"], "Offline generation produced no schemas."
