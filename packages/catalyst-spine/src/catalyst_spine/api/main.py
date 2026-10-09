"""The spine's HTTP surface.

Four platform routes plus the CANONICAL READ SURFACE. The graph slice, the fact
inspector and the command boundary are still absent, and absent rather than stubbed:
a route that answers without reading anything is worse than one that 404s, because a
consumer cannot tell the difference between "nothing is published" and "nothing is
implemented".

The health split is normative, not decorative (SPEC §13.1):

    /health/live   process liveness, NO dependency calls
    /health/ready  PostgreSQL readiness for commands and canonical reads
    /health/graph  Neo4j availability, reported SEPARATELY

That separation exists so a Neo4j outage cannot make the spine look unready. The
graph is disposable (ADR-0001); losing it degrades the product, it does not break
it. A single /health that ANDed both together would take the whole service down
for a projection outage, which is exactly backwards.

THE CANONICAL READS — `/v1/seats`, `/v1/seats/{seat_id}`, `/v1/officials`,
`/v1/organizations`, `/v1/organizations/{organization_id}`, `/v1/findings`,
`/v1/changes` and `/v1/digests` — all read PostgreSQL and never Neo4j, because
ADR-0001 makes PostgreSQL authoritative and the projection disposable. Three
properties of this surface are load-bearing and each is enforced below rather than
documented:

1. **An unavailable database is a 503, NEVER an empty page.** An empty result is the
   claim "we looked and there is nothing", and the spine must not make that claim on
   the strength of a failed connection. `_unavailable` turns every storage failure
   into a 503 with the reason redacted.

2. **Absence may only withhold, never grant.** A seat with no published occupant is
   `unknown` with a reason, or `explicitly_vacant` with the vacancy statement that
   sourced it — and the two are different wire shapes, not one nullable field. The
   decision is `reads.occupancy_of`; see its docstring for the ordered rule.

3. **An unsupported publication mode is refused, not silently answered.** SPEC §13.3:
   "make unavailable modes return an explicit unsupported-mode error rather than
   defaulting to institutional results."

THE ONE WEBSOCKET — `/v1/changes/stream` — is the same feed, pushed as it is
committed, and it READS `domain_events` rather than being pushed to from the command
boundary. SPEC §9.2 forbids notification delivery inside the command transaction, so
the stream polls the committed table over its own connection: the write path is
untouched, and a stream outage degrades to `GET /v1/changes` rather than to silence.
`api/stream.py` carries the justification and the three honesty properties that
distinguish a revision gap, a dropped connection and an unproven completeness claim
from each other. OpenAPI 3.1 cannot describe a channel, so the route is absent from
`openapi.json` while its FRAME TYPES are present — see `_openapi`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Response, WebSocket, status
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from catalyst_spine import __version__
from catalyst_spine.api import reads, schemas, stream
from catalyst_spine.api.schemas import (
    ChangePage,
    FindingPage,
    GraphProbe,
    GraphResponse,
    LiveResponse,
    Official,
    OfficialPage,
    OrganizationPage,
    PostgresProbe,
    ProjectionState,
    ProjectionStatus,
    ReadError,
    ReadyResponse,
    SeatPage,
    SourcedChangePage,
    SourcedDigestInventory,
    SourcedFindingPage,
    SourcedOfficialPage,
    SourcedOrganizationDetail,
    SourcedOrganizationPage,
    SourcedSeatDetail,
    SourcedSeatPage,
)
from catalyst_spine.domain.enums import PublicationMode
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


# ──────────────────────────────────────────────────────────────────────────────
# The canonical read surface — PostgreSQL only (ADR-0001)
# ──────────────────────────────────────────────────────────────────────────────

#: Built once, lazily. `create_engine` opens no connection, so constructing it at import
#: time would also be harmless — but the offline test suite imports this module with no
#: database anywhere, and a module-level engine makes "did importing the app touch
#: configuration?" a question somebody has to re-answer. Lazy keeps the import inert.
_READ_ENGINE: Engine | None = None


def _read_engine() -> Engine:
    global _READ_ENGINE  # noqa: PLW0603 — one process-wide pool, built on first use
    if _READ_ENGINE is None:
        from catalyst_spine.infrastructure.db.engine import EnginePurpose, create_spine_engine

        _READ_ENGINE = create_spine_engine(EnginePurpose.APPLICATION)
    return _READ_ENGINE


def canonical_reads() -> Iterator[reads.SpineReads]:
    """One PostgreSQL connection per request, scoped to the configured dataset.

    A FastAPI dependency rather than a module-level helper so tests can override it with
    a stub via `app.dependency_overrides`. The distinctions these endpoints exist to
    preserve are properties of the mapping layer, and a test that needs a container to
    assert one of them is a test that gets skipped.
    """
    try:
        connection = _read_engine().connect()
    except Exception as exc:  # noqa: BLE001 — every connect failure is the same 503
        raise _unavailable(exc) from exc
    try:
        yield reads.PostgresReads(connection, settings.dataset_id)
    finally:
        connection.close()


ReadStore = Annotated[reads.SpineReads, Depends(canonical_reads)]

#: The non-2xx shapes, declared so the generated TypeScript client types its error branch
#: instead of leaving it `unknown`.
_READ_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {
        "model": ReadError,
        "description": "An unsupported publication mode. Not silently answered (SPEC §13.3).",
    },
    409: {
        "model": ReadError,
        "description": "The cursor does not belong to this snapshot; restart paging.",
    },
    503: {
        "model": ReadError,
        "description": "PostgreSQL unavailable. NEVER an empty page — see the module docstring.",
    },
}


def _unavailable(exc: Exception) -> HTTPException:
    """A storage failure, as a 503 with the credentials stripped.

    503 AND NOT AN EMPTY RESULT. An empty page asserts "we looked and there is nothing",
    which is a finding the spine has not made when the connection failed. The reverse
    error — reporting unavailable when the dataset is genuinely empty — is recoverable;
    reporting emptiness for an outage is the one that gets believed.
    """
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"PostgreSQL unavailable for a canonical read: {_redact(exc)}",
    )


def _effective_on() -> date:
    """The SERVER-CAPTURED read date, per SPEC §6.3.

    Not a client parameter and not a stored `is_current` bit — the latter "becomes wrong
    when a date boundary passes". A client-supplied date would also let a caller ask the
    containment question against a far-future date, which is exactly how the open-interval
    trap reads as "current" (ADR-0009).
    """
    return datetime.now(UTC).date()


def _require_institutional(mode: PublicationMode) -> None:
    """Refuse any mode but institutional, explicitly.

    SPEC §13.3: "expose their contracts and make unavailable modes return an explicit
    unsupported-mode error rather than defaulting to institutional results." Answering an
    `exploratory` request with institutional facts would make a hypothesis view and the
    institutional map indistinguishable, which is the confusion `PublicationMode` exists
    to prevent.
    """
    if mode is not PublicationMode.INSTITUTIONAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"publication mode '{mode.value}' is not implemented in P0. This read is "
                f"refused rather than answered with institutional results (SPEC §13.3)."
            ),
        )


def _cursor_key(cursor: str | None, epoch: str | None, width: int) -> list[Any] | None:
    """Decode a cursor, or 409. `None` when no cursor was supplied."""
    if cursor is None:
        return None
    try:
        key = reads.decode_cursor(cursor, epoch)
    except reads.CursorError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if len(key) != width:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"malformed cursor: expected {width} key component(s), got {len(key)}",
        )
    return key


def _next_cursor(epoch: str | None, key: list[Any], returned: int, limit: int) -> str | None:
    """A cursor only when the page was FULL.

    A full page is the only situation in which more rows may exist. Issuing one on a short
    page would make a consumer fetch an empty page to discover the end, and — worse — make
    "the list ended" look like "the list was truncated".
    """
    if returned < limit:
        return None
    return reads.encode_cursor(epoch, key)


@app.get(
    "/v1/seats",
    tags=["canonical"],
    response_model=SourcedSeatPage,
    responses=_READ_RESPONSES,
)
async def list_seats(
    store: ReadStore,
    limit: Annotated[int, Query(ge=1, le=reads.MAX_LIMIT)] = reads.DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query()] = None,
    mode: Annotated[PublicationMode, Query()] = PublicationMode.INSTITUTIONAL,
) -> SourcedSeatPage:
    """The offices, paginated, each with its occupancy decided from published facts.

    An empty `items` list with a non-null `authoritative_revision` means the dataset
    genuinely holds no seats. An empty list with a NULL revision means no `dataset_state`
    row was read at all — the database is migrated but never seeded, or not migrated. The
    two are different and the provenance block is what tells them apart; neither is an
    error and neither is a vacancy.
    """
    _require_institutional(mode)
    effective_on = _effective_on()
    try:
        header = store.dataset()
        epoch = header.dataset_epoch if header else None
        key = _cursor_key(cursor, epoch, 1)
        rows = store.seats(after=str(key[0]) if key else None, limit=limit)
        seat_ids = [row.seat_id for row in rows]
        tenures = store.tenure_facts_for_seats(seat_ids)
        observations = store.observation_facts_for_seats(seat_ids)
        vacancies = store.vacancy_facts_for_seats(seat_ids)
        evidence = reads.group_evidence(
            store.evidence_for_facts(
                sorted(
                    {f.fact_id for f in tenures}
                    | {f.fact_id for f in observations}
                    | {f.fact_id for f in vacancies}
                )
            )
        )
    except SQLAlchemyError as exc:
        raise _unavailable(exc) from exc

    grouped = reads.group_seat_facts(
        seat_ids, tenures, observations, vacancies, evidence, effective_on=effective_on
    )
    items = [
        reads.seat_summary(row, grouped[row.seat_id], effective_on=effective_on) for row in rows
    ]
    return SourcedSeatPage(
        data=SeatPage(
            items=items,
            returned=len(items),
            limit=limit,
            next_cursor=_next_cursor(epoch, [seat_ids[-1]] if seat_ids else [], len(items), limit),
        ),
        provenance=reads.provenance(settings.dataset_id, header, effective_on),
    )


@app.get(
    "/v1/seats/{seat_id:path}",
    tags=["canonical"],
    response_model=SourcedSeatDetail,
    responses={
        **_READ_RESPONSES,
        404: {"model": ReadError, "description": "No such seat in this dataset."},
    },
)
async def get_seat(
    seat_id: str,
    store: ReadStore,
    mode: Annotated[PublicationMode, Query()] = PublicationMode.INSTITUTIONAL,
) -> SourcedSeatDetail:
    """One office in detail: every published fact about it, and the evidence behind each.

    `{seat_id:path}` because a seat id is a gov-os URN
    (`urn:catalyst:gov-os:seat:<scope>:<slug>`) and a colon-separated path parameter is
    matched correctly only by the `path` converter. Without it the route silently fails to
    match every real identifier the system mints.

    404 means NO SUCH SEAT. It is never used for "a seat with nothing published", which is
    a 200 carrying `occupancy.status = unknown` — conflating the two would make an
    unresearched office indistinguishable from one that does not exist.
    """
    _require_institutional(mode)
    effective_on = _effective_on()
    try:
        header = store.dataset()
        row = store.seat(seat_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"no seat {seat_id!r} in dataset {settings.dataset_id!r}. This is the "
                    f"absence of the ENTITY; a seat with nothing published answers 200 with "
                    f"occupancy status 'unknown'."
                ),
            )
        aliases = store.aliases(seat_id)
        tenures = store.tenure_facts_for_seats([seat_id])
        observations = store.observation_facts_for_seats([seat_id])
        vacancies = store.vacancy_facts_for_seats([seat_id])
        evidence = reads.group_evidence(
            store.evidence_for_facts(
                sorted(
                    {f.fact_id for f in tenures}
                    | {f.fact_id for f in observations}
                    | {f.fact_id for f in vacancies}
                )
            )
        )
    except SQLAlchemyError as exc:
        raise _unavailable(exc) from exc

    grouped = reads.group_seat_facts(
        [seat_id], tenures, observations, vacancies, evidence, effective_on=effective_on
    )
    return SourcedSeatDetail(
        data=reads.seat_detail(row, grouped[seat_id], aliases, effective_on=effective_on),
        provenance=reads.provenance(settings.dataset_id, header, effective_on),
    )


@app.get(
    "/v1/officials",
    tags=["canonical"],
    response_model=SourcedOfficialPage,
    responses=_READ_RESPONSES,
)
async def list_officials(
    store: ReadStore,
    limit: Annotated[int, Query(ge=1, le=reads.MAX_LIMIT)] = reads.DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query()] = None,
    mode: Annotated[PublicationMode, Query()] = PublicationMode.INSTITUTIONAL,
) -> SourcedOfficialPage:
    """Published officeholders: people with at least one published OCCUPIES fact.

    Membership is the published fact, not the person's existence. Somebody named only by a
    roster observation is NOT an officeholder here (SPEC §6.1: a roster "cannot establish
    the legal appointment date or the beginning of the person's tenure") — they appear
    under the seat they were reported for, labelled as an observation.

    A holding whose `supports_current_tenure` is false is still listed. Dropping it would
    answer "who holds office today" with silence about people whose service is published
    but whose end date was never recorded, and silence is the one thing this surface may
    not offer in place of a fact.
    """
    _require_institutional(mode)
    effective_on = _effective_on()
    try:
        header = store.dataset()
        epoch = header.dataset_epoch if header else None
        key = _cursor_key(cursor, epoch, 1)
        people = store.published_officeholders(after=str(key[0]) if key else None, limit=limit)
        person_ids = [person.person_id for person in people]
        tenures = store.tenure_facts_for_people(person_ids)
        evidence = reads.group_evidence(
            store.evidence_for_facts(sorted({f.fact_id for f in tenures}))
        )
    except SQLAlchemyError as exc:
        raise _unavailable(exc) from exc

    by_person: dict[str, list[Any]] = {person_id: [] for person_id in person_ids}
    for tenure_row in tenures:
        holdings = by_person.get(tenure_row.person_id)
        if holdings is not None:
            holdings.append(
                reads.tenure_fact(
                    tenure_row,
                    effective_on=effective_on,
                    # Indexed, not `.get(..., [])`. `group_evidence` is total over the fact
                    # ids just passed to `evidence_for_facts`, and the absent default used
                    # to be an empty list — which is exactly how "the support chain could
                    # not be resolved" was served as "this claim has no evidence".
                    evidence=evidence[tenure_row.fact_id],
                )
            )

    # A person with no holding is dropped rather than served with an empty list: the query
    # selected them BECAUSE a published OCCUPIES fact names them, so an empty bundle can
    # only mean the two reads disagreed, and `Official.holdings` is min_length=1 precisely
    # so that disagreement cannot be serialised as an officeholder of nothing.
    items = [
        Official(
            person_id=person.person_id,
            person_name=person.person_name,
            holdings=by_person[person.person_id],
        )
        for person in people
        if by_person[person.person_id]
    ]
    return SourcedOfficialPage(
        data=OfficialPage(
            items=items,
            returned=len(items),
            limit=limit,
            next_cursor=_next_cursor(
                epoch, [person_ids[-1]] if person_ids else [], len(people), limit
            ),
        ),
        provenance=reads.provenance(settings.dataset_id, header, effective_on),
    )


@app.get(
    "/v1/organizations",
    tags=["canonical"],
    response_model=SourcedOrganizationPage,
    responses=_READ_RESPONSES,
)
async def list_organizations(
    store: ReadStore,
    limit: Annotated[int, Query(ge=1, le=reads.MAX_LIMIT)] = reads.DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query()] = None,
    mode: Annotated[PublicationMode, Query()] = PublicationMode.INSTITUTIONAL,
) -> SourcedOrganizationPage:
    """Organizations the spine has heard of, with how many memberships it has observed.

    EVERY organization is listed, including those with no establishing instrument. SPEC
    §11.2 requires an unestablished entity to be inspectable rather than hidden, and
    hiding one here would make "we never retrieved the statute" look like "the committee
    does not exist" — an absence granting a fact, which is the thing this system refuses.

    `observed_member_count` counts OBSERVATIONS THE SPINE HOLDS, never the organization's
    size. No source retrieved so far states a committee's full roster, so a committee
    showing twelve has twelve observations and an unknown number of members.
    """
    _require_institutional(mode)
    effective_on = _effective_on()
    try:
        header = store.dataset()
        epoch = header.dataset_epoch if header else None
        key = _cursor_key(cursor, epoch, 1)
        rows = store.organizations(after=str(key[0]) if key else None, limit=limit)
        organization_ids = [row.organization_id for row in rows]
        facts = store.membership_facts_for_organizations(organization_ids)
        evidence = reads.group_evidence(
            store.evidence_for_facts(sorted({f.fact_id for f in facts}))
        )
    except SQLAlchemyError as exc:
        raise _unavailable(exc) from exc

    by_organization = reads.group_memberships(facts, evidence)
    items = [
        reads.organization_summary(row, by_organization.get(row.organization_id, []))
        for row in rows
    ]
    return SourcedOrganizationPage(
        data=OrganizationPage(
            items=items,
            returned=len(items),
            limit=limit,
            next_cursor=_next_cursor(
                epoch, [organization_ids[-1]] if organization_ids else [], len(rows), limit
            ),
        ),
        provenance=reads.provenance(settings.dataset_id, header, effective_on),
    )


@app.get(
    "/v1/organizations/{organization_id:path}",
    tags=["canonical"],
    response_model=SourcedOrganizationDetail,
    responses={
        **_READ_RESPONSES,
        404: {"model": ReadError, "description": "No such organization in this dataset."},
    },
)
async def get_organization(
    organization_id: str,
    store: ReadStore,
    mode: Annotated[PublicationMode, Query()] = PublicationMode.INSTITUTIONAL,
) -> SourcedOrganizationDetail:
    """One organization: its establishment state, and every membership observed for it.

    A member listed here was REPORTED on the date shown and nothing more. There is no end
    date and no `is_current`, because a roster carries neither — and a person's ABSENCE
    from a later roster is not a departure, so no field is served that could be read as
    one. `:path` because an organization id is a six-segment URN containing slashes.
    """
    _require_institutional(mode)
    effective_on = _effective_on()
    try:
        header = store.dataset()
        row = store.organization(organization_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"no organization {organization_id!r} in dataset "
                    f"{settings.dataset_id!r}. This is the absence of the ENTITY; an "
                    f"organization with nothing published answers 200 with an empty "
                    f"membership list and its establishment state."
                ),
            )
        facts = store.membership_facts_for_organizations([row.organization_id])
        evidence = reads.group_evidence(
            store.evidence_for_facts(sorted({f.fact_id for f in facts}))
        )
        aliases = store.aliases(row.organization_id)
    except SQLAlchemyError as exc:
        raise _unavailable(exc) from exc

    memberships = reads.group_memberships(facts, evidence).get(row.organization_id, [])
    return SourcedOrganizationDetail(
        data=reads.organization_detail(row, memberships, aliases),
        provenance=reads.provenance(settings.dataset_id, header, effective_on),
    )


@app.get(
    "/v1/findings",
    tags=["canonical"],
    response_model=SourcedFindingPage,
    responses=_READ_RESPONSES,
)
async def list_findings(
    store: ReadStore,
    limit: Annotated[int, Query(ge=1, le=reads.MAX_LIMIT)] = reads.DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query()] = None,
) -> SourcedFindingPage:
    """The review queue, OLDEST OUTSTANDING FIRST.

    Ordered by `first_seen_revision` ascending, which is what that column exists for: "a
    finding that has been outstanding for two hundred revisions is a different problem
    from one raised by the command you just ran, and without the distinction a queue of a
    hundred items offers no way in" (`models/meaning.py::PublicationFinding`).

    No `mode` parameter: a finding is not published in any mode. It is a record ABOUT an
    assertion that did not publish, or that published with no exclusivity assurance, so
    filtering it by publication mode would be a category error.

    The table is a CURRENT-STATE PROJECTION — a pass that no longer re-derives a finding
    deletes its row — so this is the outstanding queue, never a history. An empty queue
    means nothing is outstanding; it does not mean no pass has ever found anything.
    """
    effective_on = _effective_on()
    try:
        header = store.dataset()
        epoch = header.dataset_epoch if header else None
        key = _cursor_key(cursor, epoch, 2)
        after = (int(key[0]), str(key[1])) if key else None
        rows = store.findings(after=after, limit=limit)
    except SQLAlchemyError as exc:
        raise _unavailable(exc) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"malformed cursor: {type(exc).__name__}",
        ) from exc

    revision = header.authoritative_revision if header else None
    items = [reads.finding_item(row, revision) for row in rows]
    last = rows[-1] if rows else None
    return SourcedFindingPage(
        data=FindingPage(
            items=items,
            returned=len(items),
            limit=limit,
            next_cursor=_next_cursor(
                epoch,
                [last.first_seen_revision, last.finding_id] if last else [],
                len(items),
                limit,
            ),
        ),
        provenance=reads.provenance(settings.dataset_id, header, effective_on),
    )


@app.get(
    "/v1/changes",
    tags=["canonical"],
    response_model=SourcedChangePage,
    responses=_READ_RESPONSES,
)
async def list_changes(
    store: ReadStore,
    limit: Annotated[int, Query(ge=1, le=reads.MAX_LIMIT)] = reads.DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query()] = None,
) -> SourcedChangePage:
    """THE CHANGE STREAM, read. `domain_events` in feed order, oldest first.

    SPEC §9.4's public feed had no reader until this endpoint: `domain_events` is written
    in the same transaction as every authoritative change and nothing in the system
    selected from it, so the one ordered record of what the spine actually did was
    invisible.

    THIS IS AN OPERATIONAL CHANGE STREAM AND NOT A FEED. PRODUCT.md §6 refuses "a feed" —
    an engagement loop, notifications about politicians, outrage metrics — and what is
    served here is "revision 348 published one fact of kind X", for the reviewer and the
    operator. Identifiers and positions only; no person name, no label, no total designed
    to be screenshotted. `/v1/findings` is the queue of what needs attention, and this is
    the record of what happened.

    THREE PROPERTIES, EACH ENFORCED RATHER THAN DOCUMENTED:

    1. **A revision gap is named, never smoothed.** Every entry carries
       `reads.continuity`'s answer against the position before it, and the two readings of
       a jump are different wire shapes: `revisions_without_events` is ACCOUNTED silence
       (those revisions committed and announced nothing, which is the normal case — 18 of
       22 predicates map to no event type), while `undelivered` is the claim that
       something was missed. A consumer cannot render one as the other by forgetting a
       branch.

    2. **Completeness is scoped to what the read proved.** `data.window` states the
       bounds: one contiguous keyset read over the feed's own sort key, with no filter
       that could drop a row. What it does NOT claim is that nothing has been appended
       since — the head is reported separately, in the provenance.

    3. **An unavailable database is a 503, never an empty page.** An empty `items` with a
       non-null `authoritative_revision` means the feed genuinely holds nothing after the
       cursor. The same empty list from a failed connection would assert that the spine
       has done nothing, which is a claim it has not made.

    No `mode` parameter: an event is not published in a publication mode. It is a record
    that a PUBLISHED fact changed, and the mode it was published in travels inside the
    payload, so filtering the record by mode would be a category error — the same reason
    `/v1/findings` has none.

    Ascending, always. A newest-first page would make the gap claim unprovable for its
    last item, whose predecessor lies outside the page. A reader who wants recent activity
    opens `/v1/changes/stream` with a backfill window, which starts the socket at a
    position whose predecessor IS known.
    """
    effective_on = _effective_on()
    try:
        header = store.dataset()
        epoch = header.dataset_epoch if header else None
        key = _cursor_key(cursor, epoch, 2)
        after = (int(key[0]), int(key[1])) if key else None
        # No epoch means no `dataset_state` row, and the feed is ordered WITHIN an epoch
        # (SPEC §9.4). Reading it unscoped would interleave a restored backup's revision 40
        # with the live one's, so an uninitialised dataset answers an honest empty page
        # whose null revision says which kind of empty it is.
        rows = (
            store.change_events(epoch=epoch, after=after, limit=limit) if epoch is not None else []
        )
    except SQLAlchemyError as exc:
        raise _unavailable(exc) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"malformed cursor: {type(exc).__name__}",
        ) from exc

    items = reads.change_entries(rows, after=after)
    last = rows[-1] if rows else None
    return SourcedChangePage(
        data=ChangePage(
            items=items,
            returned=len(items),
            limit=limit,
            next_cursor=_next_cursor(
                epoch,
                [last.revision, last.event_index] if last else [],
                len(items),
                limit,
            ),
            window=reads.change_window(items, after=after),
        ),
        provenance=reads.provenance(settings.dataset_id, header, effective_on),
    )


@app.get(
    "/v1/digests",
    tags=["canonical"],
    response_model=SourcedDigestInventory,
    responses=_READ_RESPONSES,
)
async def digests(store: ReadStore) -> SourcedDigestInventory:
    """THE FOUR DIGEST KINDS, each in its own shape. They answer different questions.

    The digests are what makes the spine's claims checkable, and until now none of them
    was readable from outside the database. They are served as four DIFFERENTLY SHAPED
    blocks rather than a list of `{label, hash}` rows, because a uniform shape is how the
    difference between them disappears into one column headed "hash":

        content_sha256        INTEGRITY of retrieved bytes.
                              "Are these the bytes the manifest declared?"
        artifact_digest       INTEGRITY of the rule that ran.
                              "Is the rule that produced this the one that was reviewed?"
        content-derived ids   IDENTITY, AND NOT INTEGRITY AT ALL.
                              "Is this the same proposition?" Same proposition, same id —
                              a matching `fact_id` proves nothing about any bytes.
        configuration_digest  STATE FINGERPRINTS, at two different revisions.
        graph_digest          "Is the configuration/projection the one I last saw?"

    NONE of them is verified by this read, and each block says so with a required `false`
    literal rather than in prose a renderer can drop: `recomputed_at_read`,
    `compared_to_disk_at_read`, `establishes_integrity`. The checks happen where they
    belong — at intake (`infrastructure/intake/snapshot.py` recomputes the digest from the
    bytes and refuses a mismatch) and at rule load (`infrastructure/rules/loader.py`
    compares the registered digest against the artifact on disk) — and claiming them here
    would report a verification that did not happen.

    No `mode` parameter, for the same reason `/v1/findings` has none: a digest is not
    published in a publication mode.
    """
    effective_on = _effective_on()
    try:
        header = store.dataset()
        evidence = store.evidence_digest_counts()
        artifacts = store.rule_artifacts()
        # Scoped to THIS epoch. A checkpoint from a previous incarnation of the database
        # says nothing about this one, and POSTGRES_PROJECTION.md §5 requires an epoch
        # mismatch to force an explicit rebuild rather than read as progress.
        checkpoint = (
            store.graph_checkpoint(epoch=header.dataset_epoch) if header is not None else None
        )
    except SQLAlchemyError as exc:
        raise _unavailable(exc) from exc

    return SourcedDigestInventory(
        data=reads.digest_inventory(
            header=header,
            evidence=evidence,
            artifacts=artifacts,
            checkpoint=checkpoint,
        ),
        provenance=reads.provenance(settings.dataset_id, header, effective_on),
    )


# ──────────────────────────────────────────────────────────────────────────────
# The change stream's websocket — SPEC §9.2's prohibition, honoured by READING
# ──────────────────────────────────────────────────────────────────────────────


def change_stream_sessions() -> stream.ReadSessionFactory:
    """A FACTORY of short-lived read sessions, for the long-lived socket.

    Not the request-scoped `canonical_reads` dependency, and the difference matters: that
    one yields a connection for the lifetime of the request, which for a websocket is the
    lifetime of the SOCKET. One pool slot per viewer, held open and idle, is how a handful
    of dashboards starve the command path of the connections it needs to take the
    `dataset_state` lock.

    So each poll takes a connection and gives it straight back. A dependency rather than a
    module-level helper for the same reason as `canonical_reads`: tests override it with a
    stub, and the frame-level distinctions this stream exists to preserve are then
    assertable with no container.
    """

    @contextmanager
    def _session() -> Iterator[reads.SpineReads]:
        # `connect()` is inside the context manager, so a connection failure surfaces to
        # the poll loop as a failed READ — reported as `StreamReadFailed`, which keeps the
        # socket open and blind rather than closing it. A stream that died on one blip
        # would make a transient outage indistinguishable from a quiet system.
        connection = _read_engine().connect()
        try:
            yield reads.PostgresReads(connection, settings.dataset_id)
        finally:
            connection.close()

    return _session


@app.websocket("/v1/changes/stream")
async def change_stream(
    websocket: WebSocket,
    sessions: Annotated[stream.ReadSessionFactory, Depends(change_stream_sessions)],
    cursor: Annotated[str | None, Query()] = None,
    backfill: Annotated[int, Query(ge=0, le=reads.MAX_LIMIT)] = 0,
) -> None:
    """New events as they are committed, by POLLING `domain_events` — never by push.

    SPEC §9.2 forbids notification delivery inside the command transaction, which rules
    out both NOTIFY designs: a trigger on `domain_events` fires in the writer's
    transaction, and `pg_notify` from the command boundary IS the prohibited delivery. So
    this reads the committed table from its own connection. `api/stream.py`'s module
    docstring carries the full justification, including why the cursor — not the
    notification — is what makes the completeness claim possible.

    `backfill` starts the socket that many events behind the head, so a viewer opening the
    panel sees recent activity rather than a blank list. It is not a page: the server
    reads one row FURTHER back than the window
    (`PostgresReads.change_start_position`), so the first backfilled event's predecessor
    is known and its continuity is exact.

    `cursor` resumes after a position — the same opaque, epoch-bound token
    `GET /v1/changes` issues, which is what makes the socket and the REST endpoint two
    views of one feed rather than two feeds. Supplying both is REFUSED rather than
    resolved by precedence: they are two different starting points and silently preferring
    one would start a stream somewhere the client did not ask for.

    This route does not appear in `openapi.json` — OpenAPI 3.1 has no channel concept —
    but its FRAME TYPES do, injected by `_openapi` below, so the frontend types the socket
    from the generated client instead of hand-writing it (ADR-0015 §7).
    """
    await stream.run_change_stream(
        websocket,
        sessions=sessions,
        dataset_id=settings.dataset_id,
        cursor=cursor,
        backfill=min(backfill, settings.stream_max_backfill),
        poll_seconds=settings.stream_poll_seconds,
        heartbeat_seconds=settings.stream_heartbeat_seconds,
        batch_limit=settings.stream_batch_limit,
        redact=_redact,
    )


#: FastAPI's own `openapi()`, kept so `_openapi` can extend rather than reimplement it.
_fastapi_openapi = app.openapi


def _openapi() -> dict[str, Any]:
    """The OpenAPI document, PLUS the websocket frame types FastAPI cannot see.

    OpenAPI 3.1 has no websocket channel concept and FastAPI therefore emits nothing for a
    `@app.websocket` route — not even its response shapes. Left at that, the frontend
    would have to hand-write the frame types, which ADR-0015 §7 forbids precisely because
    a hand-written API type drifts in silence: the backend renames a field, the client
    keeps compiling, and the socket starts rendering `undefined`.

    So the frames are injected into `components.schemas` deliberately.
    `openapi-typescript` emits every entry there whether or not a path references it, so
    `ChangeStreamFrame` and its members reach `schema.d.ts` and the module's exhaustive
    `switch` over `frame.type` becomes a compile-time obligation like every other union on
    this surface.

    `setdefault` rather than assignment: the frames reference models FastAPI already
    emits for `GET /v1/changes` (`ChangeEntry`, `FeedPosition`, `CanonicalProvenance`),
    and FastAPI's definition is the authoritative one. Serialization mode, to match what
    FastAPI generates for a response — the two would otherwise disagree about which
    fields are required, and `CanonicalModel` exists to make them required.
    """
    document: dict[str, Any] = _fastapi_openapi()
    components: dict[str, Any] = document.setdefault("components", {}).setdefault("schemas", {})
    for name, definition in _stream_frame_schemas().items():
        components.setdefault(name, definition)
    return document


def _stream_frame_schemas() -> dict[str, Any]:
    """The frame union and everything it references, as JSON Schema component entries."""
    from pydantic import TypeAdapter

    adapter: TypeAdapter[schemas.ChangeStreamFrame] = TypeAdapter(schemas.ChangeStreamFrame)
    root = adapter.json_schema(ref_template="#/components/schemas/{model}", mode="serialization")
    definitions: dict[str, Any] = dict(root.pop("$defs", {}))
    # The union itself is the schema's ROOT and so has no `$defs` entry of its own. Named
    # explicitly, because it is the type a client's message handler switches over.
    definitions["ChangeStreamFrame"] = root
    return definitions


app.openapi = _openapi  # type: ignore[method-assign]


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
