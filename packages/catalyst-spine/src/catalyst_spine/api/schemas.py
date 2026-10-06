"""Response models for the spine's HTTP surface.

WHY THESE EXIST AT ALL. Every handler originally returned `dict[str, Any]`, so
FastAPI emitted `{"type": "object", "additionalProperties": true}` for each 200 and
the schema carried **zero component schemas**. A TypeScript client generated from
that would be `Record<string, unknown>` everywhere — worse than no client, because
it would *look* typed while carrying nothing.

SPEC §16 requires generated API schemas, and ADR-0013 §5 makes a generated client
the only way a consumer may depend on the spine. Both are empty promises unless the
handlers declare real models. So: a concrete model per endpoint, and a test that
fails if one goes missing.

The design point worth preserving: `ProjectionStatus` keeps `authoritative_revision`
and `projection_revision` as two separate, separately-nullable fields. SPEC §13.1
forbids mixing a graph revision and a canonical revision into one
apparently-single-revision result, and ADR-0007 makes a whole screen depend on the
distinction. A typed model is where that separation becomes hard to lose — a `dict`
invites passing one blob around until nobody can tell which store answered.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class ProjectionState(StrEnum):
    """How the Neo4j projection stands relative to PostgreSQL.

    An enum rather than a free string so a consumer can exhaustively switch, and so a
    typo becomes a validation error instead of a silently-unhandled branch.
    """

    #: No migrations applied and no seed imported. The scaffold's resting state.
    NOT_INITIALISED = "not_initialised"
    #: projection_revision == authoritative_revision for the same epoch.
    CURRENT = "current"
    #: The graph is behind. NOT an error — ADR-0001 makes this an expected condition,
    #: and SPEC §9.3 forbids a projection delay turning a committed command into a
    #: failed one.
    LAGGING = "lagging"
    #: Neo4j is unreachable. Canonical reads and commands keep working.
    UNAVAILABLE = "unavailable"
    #: The graph's epoch does not match PostgreSQL's. Requires an explicit reset or
    #: rebuild; the projector must never silently regress (POSTGRES_PROJECTION §5).
    EPOCH_MISMATCH = "epoch_mismatch"


class PostgresProbe(BaseModel):
    """PostgreSQL reachability. `ok` gates readiness."""

    ok: bool = Field(description="True when a trivial query succeeded.")
    host: str
    port: int | None = None
    error: str | None = Field(
        default=None,
        description="Failure reason, credentials redacted. Null when ok.",
    )


class GraphProbe(BaseModel):
    """Neo4j reachability.

    Deliberately `available` rather than `ok`: this probe never gates readiness, and
    naming it `ok` would invite someone to AND it into a health check. An unavailable
    graph degrades the product; it does not break it (ADR-0001).
    """

    available: bool
    uri: str
    projection_state: ProjectionState | None = None
    error: str | None = Field(default=None, description="Failure reason, credentials redacted.")


class LiveResponse(BaseModel):
    """`/health/live` — process liveness. Makes no dependency calls, by contract."""

    status: str = Field(description="Always 'live' if the process is answering.")
    version: str


class ReadyResponse(BaseModel):
    """`/health/ready` — readiness for canonical reads and commands.

    Depends on PostgreSQL ONLY. Neo4j is reported separately at `/health/graph` and
    must never influence this answer.
    """

    status: str = Field(description="'ready' | 'not_ready'")
    postgres: PostgresProbe
    note: str


class GraphResponse(BaseModel):
    """`/health/graph` — always 200, even when the graph is down.

    An unavailable graph is a *reported condition*, not a failed request: the caller
    needs to read "unavailable" without handling an error.
    """

    graph: GraphProbe


class ProjectionStatus(BaseModel):
    """`/v1/projection-status` — the two-revision contract, typed.

    This is the model that makes ADR-0001 observable. Every consumer can tell "saved"
    from "visible in the graph" without guessing, which is what lets the UI say
    "saved; graph updating" instead of either lying or blocking.
    """

    dataset_id: str
    dataset_epoch: str | None = Field(
        default=None,
        description="UUID identifying this dataset incarnation. A changed epoch invalidates cursors.",
    )
    authoritative_revision: int | None = Field(
        default=None,
        description="PostgreSQL's committed revision. THE canonical one.",
    )
    projection_revision: int | None = Field(
        default=None,
        description="The revision Neo4j has actually applied. May trail the authoritative one.",
    )
    projection_state: ProjectionState
    lag: int | None = Field(
        default=None,
        description="authoritative_revision - projection_revision, or null when either is unknown.",
    )
    detail: str | None = Field(
        default=None,
        description="Human-readable explanation. Never load-bearing — parse the fields, not this.",
    )
