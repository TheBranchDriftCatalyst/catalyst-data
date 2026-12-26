"""The health split is a contract, not a convention — SPEC §13.1 and ADR-0001.

    /health/live   process liveness, NO dependency calls, always 200
    /health/ready  PostgreSQL readiness; 503 when PostgreSQL is unreachable
    /health/graph  Neo4j availability, reported SEPARATELY and ALWAYS 200

The third line is the one worth a test file. A Neo4j outage must not make the spine
look unready, because the graph is a disposable projection (ADR-0001): losing it
degrades the product, it does not break it. A single `/health` that ANDed both
together would take the whole service down for a projection outage, which is exactly
backwards — and it is a one-line change away at all times, which is why this asserts
the status code and not just the body.

EVERY TEST HERE RUNS WITH BOTH DATABASES DOWN, on purpose. That is the condition the
contract is about, and it is also what keeps the default `pytest` run offline.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from catalyst_spine.api.main import app


def _port_is_closed(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.35)
        return sock.connect_ex((host, port)) != 0


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module", autouse=True)
def _require_databases_down() -> None:
    """Skip rather than lie if someone runs this with the stack up.

    A green `/health/ready` because PostgreSQL happens to be listening on 5432 would
    make this file pass for the wrong reason, and the "503 when unreachable"
    assertion would silently stop being tested. `make dev-db` and `tilt up` both put
    a real database within reach of the default settings, so the condition is
    routine, not hypothetical.
    """
    from catalyst_spine.settings import settings

    if not _port_is_closed(settings.postgres_host, settings.postgres_port):
        pytest.skip(
            f"PostgreSQL is reachable at {settings.postgres_host}:{settings.postgres_port}; "
            "this module asserts the BOTH-DATABASES-DOWN contract. Stop the local "
            "databases (make dev-db-down / tilt down) to run it."
        )


# ── /health/live ──────────────────────────────────────────────────────────────


def test_live_returns_200_with_both_databases_down(client: TestClient) -> None:
    """Liveness must not depend on anything. A database blip must not kill the pod."""
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "live"


def test_live_makes_no_dependency_calls(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prove the contract structurally, not just by its happy-path status code.

    Both probe helpers are replaced with something that fails loudly. If a future
    edit adds a database check to liveness — the obvious, well-meant change — this
    fails with a message naming the consequence, rather than passing because the
    database happened to be up in CI.
    """
    from catalyst_spine.api import main

    def _forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError(
            "/health/live called a dependency probe. SPEC §13.1 forbids it: "
            "k8s/base/spine-api/deployment.yaml points livenessProbe here, so a "
            "PostgreSQL blip would restart the pod, which fixes nothing and loses "
            "in-flight work. Put the check in /health/ready."
        )

    monkeypatch.setattr(main, "_probe_postgres", _forbidden)
    monkeypatch.setattr(main, "_probe_neo4j", _forbidden)

    assert client.get("/health/live").status_code == 200


# ── /health/ready ─────────────────────────────────────────────────────────────


def test_ready_returns_503_when_postgres_unreachable(client: TestClient) -> None:
    """PostgreSQL is authoritative; without it there are no canonical reads."""
    response = client.get("/health/ready")
    assert response.status_code == 503

    body = response.json()
    assert body["status"] == "not_ready"
    assert body["postgres"]["ok"] is False
    assert body["postgres"]["error"]


def test_ready_does_not_consult_neo4j(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Readiness is PostgreSQL only. ADR-0001: the graph never gates the spine."""
    from catalyst_spine.api import main

    def _forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError(
            "/health/ready probed Neo4j. ADR-0001 point 2: a PostgreSQL commit "
            "succeeds with Neo4j down, so a graph outage must not make the spine "
            "unready. Report it at /health/graph."
        )

    monkeypatch.setattr(main, "_probe_neo4j", _forbidden)
    assert client.get("/health/ready").status_code == 503


def test_redaction_strips_both_passwords_from_driver_error_text() -> None:
    """THE password test that can actually fail. The two endpoint-level ones cannot.

    MEASURED: with nothing listening on 5432 or 7687, psycopg reports
    `OperationalError: connection failed: connection to server at "127.0.0.1", port
    5432 failed: ... Connection refused` and the Neo4j driver reports
    `ServiceUnavailable: Couldn't connect to 127.0.0.1:7687 ... Connection refused`.
    Neither echoes the DSN, so neither contains the password — which means deleting
    `_redact` outright leaves both endpoint leak tests GREEN. Verified by mutation:
    replacing `_redact`'s body with `return f"{type(exc).__name__}: {exc}"[:300]`
    broke nothing.

    The leak is real in exactly the case the offline suite cannot reach: a REACHABLE
    server that refuses the credentials, where psycopg puts the whole DSN —
    `postgresql://spine:<password>@host:5432/spine` — into the message. That is
    `make dev` with a stale password, and SPEC §15 forbids logging it.

    So the redaction is asserted DIRECTLY, on an exception carrying both secrets.
    The two endpoint tests below are kept as the end-to-end half: they are the ones
    that would catch a future handler returning a probe error without redacting it,
    and they do bite when the suite runs against a live stack.
    """
    from catalyst_spine.api import main
    from catalyst_spine.settings import settings

    assert settings.postgres_password, "the fixture is only meaningful with a password set"
    assert settings.neo4j_password

    leaked = RuntimeError(
        f"connection failed: postgresql://spine:{settings.postgres_password}"
        f"@db:5432/spine; graph bolt://neo4j:{settings.neo4j_password}@graph:7687"
    )
    redacted = main._redact(leaked)

    assert settings.postgres_password not in redacted
    assert settings.neo4j_password not in redacted
    assert "***" in redacted, "the secret must be replaced, not merely truncated away"
    assert "RuntimeError" in redacted, (
        "the exception type has to survive — a probe REPORTS a reason, and "
        "'something went wrong' is not a reason an operator can act on"
    )


def test_ready_never_leaks_the_postgres_password(client: TestClient) -> None:
    """SPEC §15. psycopg echoes the DSN — password included — into its exceptions.

    END-TO-END HALF ONLY, and it cannot fail in the default offline run: a refused
    connection produces no DSN, so there is no password in the body whether or not
    anything redacted it. See
    `test_redaction_strips_both_passwords_from_driver_error_text` above for the
    assertion that bites. This one earns its place when the suite runs against a
    live PostgreSQL with wrong credentials, and as the guard on the whole response
    body rather than on one helper's return value.
    """
    from catalyst_spine.settings import settings

    body = client.get("/health/ready").text
    assert settings.postgres_password
    assert settings.postgres_password not in body


# ── /health/graph — the one that must NOT 503 ─────────────────────────────────


def test_graph_returns_200_when_neo4j_is_down(client: TestClient) -> None:
    """THE central assertion of this file.

    An unavailable graph is a REPORTED CONDITION, not a failed request. The caller
    has to be able to read "unavailable" without handling an error, so the UI can
    show the canvas as unavailable while search, inspection and commands keep working.
    """
    response = client.get("/health/graph")
    assert response.status_code == 200, (
        "/health/graph returned "
        f"{response.status_code}. ADR-0001: a Neo4j outage DEGRADES the product, it "
        "does not break it. Returning 503 here makes a disposable projection into a "
        "hard dependency and takes the canvas, the search and the command boundary "
        "down together."
    )

    graph = response.json()["graph"]
    assert graph["available"] is False
    assert graph["error"]


def test_graph_never_leaks_the_neo4j_password(client: TestClient) -> None:
    """The same end-to-end half for the graph probe, with the same caveat: the Neo4j
    driver's connection-refused text carries no credentials either, so this cannot
    fail offline. `test_redaction_strips_both_passwords_from_driver_error_text` is
    the one that proves the redaction happens.
    """
    from catalyst_spine.settings import settings

    body = client.get("/health/graph").text
    assert settings.neo4j_password
    assert settings.neo4j_password not in body


# ── /v1/projection-status ─────────────────────────────────────────────────────


def test_projection_status_is_available_with_both_databases_down(
    client: TestClient,
) -> None:
    """The endpoint that makes ADR-0001 implementable must itself stay answerable.

    It is how a caller distinguishes "saved" from "visible in the graph" (SPEC §9.3),
    so it reports both revisions rather than failing when one store is unreachable.
    """
    response = client.get("/v1/projection-status")
    assert response.status_code == 200

    body = response.json()
    # Both revisions are named separately and neither is collapsed into the other.
    for key in (
        "dataset_id",
        "dataset_epoch",
        "authoritative_revision",
        "projection_revision",
        "projection_state",
        "lag",
    ):
        assert key in body, f"missing {key!r}; SPEC §13.1 requires both revisions labelled"


@pytest.mark.integration
def test_ready_returns_200_with_a_real_postgres(
    client: TestClient, migrated_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SPEC §17.3's real-database half: readiness must actually turn green.

    THIS TEST WAS UNRUNNABLE and it is worth saying why, because the shape of the
    mistake recurs. It read the AMBIENT settings, so it needed PostgreSQL listening on
    the default port — while the module-scoped autouse fixture above SKIPS the whole
    file whenever PostgreSQL is reachable, because the other nine tests assert the
    both-databases-down contract. So it failed when the database was down and skipped
    when it was up: a test that could not pass in either state, and whose failure was
    masked because the Makefile's old precondition meant the integration suite was only
    ever run with a compose database on 5432.

    It now points at the THROWAWAY container instead of at whatever happens to be
    listening, which makes it independent of the module gate's premise rather than in
    conflict with it.
    """
    from sqlalchemy.engine import make_url

    from catalyst_spine.settings import settings

    url = make_url(migrated_url)
    monkeypatch.setattr(settings, "postgres_host", url.host)
    monkeypatch.setattr(settings, "postgres_port", url.port)
    monkeypatch.setattr(settings, "postgres_db", url.database)
    monkeypatch.setattr(settings, "postgres_user", url.username)
    monkeypatch.setattr(settings, "postgres_password", url.password)

    response = client.get("/health/ready")
    assert response.status_code == 200, response.text
    assert response.json()["postgres"]["ok"] is True
    assert response.json()["status"] == "ready"
