"""The spine's HTTP surface.

SCAFFOLD STATE: health and projection-status only. The eight views, the entity and
fact endpoints, and the command boundary are Milestones B-D. What is here is
deliberately the part that encodes the ADR-0001 contract, because it is the part
every later endpoint has to be consistent with.

The health split is normative, not decorative (SPEC §13.1):

    /health/live   process liveness, NO dependency calls
    /health/ready  PostgreSQL readiness for commands and canonical reads
    /health/graph  Neo4j availability, reported SEPARATELY

That separation exists so a Neo4j outage cannot make the spine look unready. The
graph is disposable (ADR-0001); losing it degrades the product, it does not break
it. A single /health that ANDed both together would take the whole service down
for a projection outage, which is exactly backwards.
"""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, Response, status

from catalyst_spine import __version__
from catalyst_spine.api.schemas import (
    GraphProbe,
    GraphResponse,
    LiveResponse,
    PostgresProbe,
    ProjectionState,
    ProjectionStatus,
    ReadyResponse,
)
from catalyst_spine.settings import settings

app = FastAPI(
    title="Catalyst Spine",
    version=__version__,
    summary="Evidence-backed institutional map of the US federal government",
    description=(
        "PostgreSQL is authoritative. Neo4j is a disposable, rebuildable projection. "
        "Every graph response declares both revisions so lag is visible rather than silent."
    ),
)


@app.get("/health/live", tags=["health"], response_model=LiveResponse)
async def health_live() -> LiveResponse:
    """Process liveness. Makes no dependency calls, by contract.

    If this touched PostgreSQL, a database blip would get the pod killed and
    restarted, which fixes nothing and loses the in-flight work.
    """
    return LiveResponse(status="live", version=__version__)


@app.get("/health/ready", tags=["health"], response_model=ReadyResponse)
async def health_ready(response: Response) -> ReadyResponse:
    """Readiness for canonical reads and commands. PostgreSQL only.

    SPEC §15: when PostgreSQL is unavailable, readiness fails and mutations fail
    without a receipt or a commit claim. Neo4j is reported separately and never
    affects this answer.
    """
    pg = await _probe_postgres()
    if not pg.ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(
        status="ready" if pg.ok else "not_ready",
        postgres=pg,
        note="Neo4j is reported at /health/graph and does not affect readiness (ADR-0001).",
    )


@app.get("/health/graph", tags=["health"], response_model=GraphResponse)
async def health_graph() -> GraphResponse:
    """Neo4j availability and projection state.

    Always returns 200. An unavailable graph is a reported condition, not a failed
    request — the caller needs to be able to read "unavailable" without handling an
    error. The UI shows the canvas as unavailable and keeps search, inspection, and
    commands working.
    """
    return GraphResponse(graph=await _probe_neo4j())


@app.get("/v1/projection-status", tags=["projection"], response_model=ProjectionStatus)
async def projection_status() -> ProjectionStatus:
    """Authoritative revision versus applied graph revision, with lag.

    This endpoint is the reason ADR-0001 is implementable: every consumer can tell
    "saved" from "visible in the graph" without guessing. SPEC §9.3 forbids a
    projection timeout turning a committed command into a failed mutation, and this
    is how a caller distinguishes the two.
    """
    return ProjectionStatus(
        dataset_id=settings.dataset_id,
        projection_state=ProjectionState.NOT_INITIALISED,
        detail="Scaffold: no migrations applied and no seed imported yet.",
    )


async def _probe_postgres() -> PostgresProbe:
    """Probe PostgreSQL. Reports the reason on failure rather than just False."""
    try:
        import psycopg

        with (
            psycopg.connect(
                host=settings.postgres_host,
                port=settings.postgres_port,
                dbname=settings.postgres_db,
                user=settings.postgres_user,
                password=settings.postgres_password,
                connect_timeout=3,
            ) as conn,
            conn.cursor() as cur,
        ):
            cur.execute("SELECT 1")
            cur.fetchone()
        return PostgresProbe(ok=True, host=settings.postgres_host, port=settings.postgres_port)
    except Exception as exc:  # noqa: BLE001 — a probe reports, it does not raise
        return PostgresProbe(ok=False, host=settings.postgres_host, error=_redact(exc))


async def _probe_neo4j() -> GraphProbe:
    """Probe Neo4j. Never raises; an outage is a reported state."""
    try:
        from neo4j import GraphDatabase

        driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
            connection_timeout=3,
        )
        try:
            driver.verify_connectivity()
            with driver.session() as session:
                session.run("RETURN 1").consume()
        finally:
            driver.close()
        return GraphProbe(
            available=True,
            uri=settings.neo4j_uri,
            projection_state=ProjectionState.NOT_INITIALISED,
        )
    except Exception as exc:  # noqa: BLE001
        return GraphProbe(available=False, uri=settings.neo4j_uri, error=_redact(exc))


def _redact(exc: Exception) -> str:
    """Strip the password out of driver error text.

    SPEC §15 forbids logging credentials. Both psycopg and the Neo4j driver happily
    echo a DSN — including the password — into their exception messages.
    """
    text = f"{type(exc).__name__}: {exc}"
    if settings.postgres_password:
        text = text.replace(settings.postgres_password, "***")
    if settings.neo4j_password:
        text = text.replace(settings.neo4j_password, "***")
    return text[:300]


Mode = Literal["institutional", "exploratory", "forecast"]
