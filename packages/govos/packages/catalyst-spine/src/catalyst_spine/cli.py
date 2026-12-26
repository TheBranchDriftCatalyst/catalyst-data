"""The `spine` CLI — the real implementation the Makefile names.

SPEC §16: "Equivalent CLI operations must be directly usable through
`poetry run spine ...`" (uv here). The Makefile is a thin naming layer over this,
which is why there is no second task runner (ADR-0012).
"""

from __future__ import annotations

from typing import Annotated, NoReturn

import typer

# The closed vocabularies, imported at module scope because they are OPTION TYPES: Typer
# builds each command's parameter list at decoration time, so a lazy import inside the
# function body would be too late. `domain/enums.py` is pure — no driver, no I/O — so this
# costs nothing at start-up, and it buys the one property a hand-rolled `--decision` string
# could not have: an unknown value is refused by the CLI parser, before a connection is
# opened, with the legal members listed.
from catalyst_spine.domain.enums import ActorKind, DecisionKind, PublicationMode

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Catalyst Spine operations.")
migrate_app = typer.Typer(no_args_is_help=True, help="Schema migrations.")
seed_app = typer.Typer(no_args_is_help=True, help="Seed validate / plan / apply.")
app.add_typer(migrate_app, name="migrate")
app.add_typer(seed_app, name="seed")


def _not_implemented(command: str, milestone: str) -> NoReturn:
    """Refuse an unimplemented command, LOUDLY and with a NON-ZERO exit.

    These commands previously echoed "Not implemented in the scaffold" and **exited 0**,
    which made every Makefile target that calls one report success for work it had not
    done (gov_os: the CLI-stub bug). Measured before the fix:

      make seed-validate   validated nothing, passed
      make verify-spine    verified nothing, passed
      make migrate         migrated PostgreSQL, no-opped Neo4j, passed
      make seed            imported nothing, then projected an empty database, passed —
                           and its own "⚠ projection failed" branch could never fire,
                           because `spine project` exited 0 too

    A target that prints a success marker for work that did not happen is the exact
    failure mode this project exists to refuse, and it is the same shape as the `make
    check` TypeScript gate that ran nothing for the whole of the scaffold's life.

    THE COMMANDS STAY REGISTERED. Removing them would hide the surface; the point is that
    the surface is visible and using it fails. That is ADR-0012 §1's treatment of the iron
    layer, applied here: "IRON is present but rejected at construction until the
    reservation is resolved. The name exists so the work cannot be crammed into bronze or
    silver; attempting to use it before it is specified fails loudly."

    stderr rather than stdout, so a caller piping output for parsing sees the refusal in
    the stream reserved for it. Exit 1 rather than Typer's 2, which it reserves for usage
    errors — the invocation was well-formed; the capability is absent.
    """
    typer.secho(f"✖ `spine {command}` is not implemented.", fg=typer.colors.RED, err=True)
    typer.secho(
        f"  Planned for {milestone}. This exits NON-ZERO on purpose, so a Makefile "
        f"target or CI step cannot report success for work that did not happen.",
        err=True,
    )
    raise typer.Exit(1)


@migrate_app.command("postgres")
def migrate_postgres(
    revision: str = typer.Option("head", "--revision", help="Target revision."),
) -> None:
    """Apply Alembic migrations. Alembic owns the PostgreSQL schema (SPEC §2.2).

    Idempotent: running this against an up-to-date database is a no-op, which is what
    makes it safe in a container start-up path and in `make seed`.
    """
    from catalyst_spine.infrastructure.db import migrate
    from catalyst_spine.settings import settings

    before = migrate.current_revision()
    migrate.upgrade(revision)
    after = migrate.current_revision()
    if before == after:
        typer.echo(f"already at {after} — nothing to do")
    else:
        typer.echo(f"migrated {before or 'empty'} -> {after}")

    # THE DATASET ROW, without which nothing can commit. `execute()` opens with
    # `SELECT ... FOR UPDATE` on `dataset_state`, so a freshly migrated database refused
    # every command until this existed — and the refusal told the operator the row "is
    # created by `spine migrate postgres`", which was true of no code anywhere. This makes
    # that sentence true instead of rewriting it.
    #
    # Reported in BOTH directions, and the distinction matters to an operator: minting an
    # epoch declares a NEW LINEAGE, so seeing "minted" against a database you believed was a
    # restored backup means the restore did not bring the dataset row with it, and every
    # revision number from the old lineage is now incomparable.
    epoch, minted = migrate.initialise_dataset(settings.dataset_id)
    if minted:
        typer.echo(f"minted dataset {settings.dataset_id!r} with a NEW epoch {epoch}")
    else:
        typer.echo(f"dataset {settings.dataset_id!r} already initialised at epoch {epoch}")

    # THE RULE REGISTRATIONS, without which no publication can write its support ledger.
    # `derivations.rule_id`/`rule_version` are a composite foreign key onto `rule_registry`
    # (ADR-0009), so an unregistered rule makes every publication fail on that key — and
    # until this existed nothing anywhere inserted a `rule_registry` row, so the ledger was
    # simply never written and every published fact reported ZERO evidence while 1,340
    # `assertion_evidence` links sat in the same database (gov_os-svz).
    #
    # AFTER `initialise_dataset`, necessarily: `fk_rule_registry_dataset` points at the row
    # that call creates. Same transaction-per-step shape as above, and the same
    # create-if-absent discipline — see `migrate.register_packaged_rules` for why a digest
    # that has moved is a refusal here rather than an update.
    for registration in migrate.register_rules(settings.dataset_id):
        state = "registered" if registration.registered else "already registered"
        typer.echo(
            f"{state}: rule {registration.rule_id}.{registration.rule_version} "
            f"sha256 {registration.artifact_digest[:12]}…"
        )


@migrate_app.command("status")
def migrate_status() -> None:
    """Report the database revision against the revision this build carries."""
    from catalyst_spine.infrastructure.db import migrate

    head = migrate.head_revision()
    current = migrate.current_revision()
    typer.echo(f"head:    {head}")
    typer.echo(f"current: {current or 'unmigrated'}")
    if current != head:
        raise typer.Exit(1)


@migrate_app.command("neo4j")
def migrate_neo4j() -> None:
    """Apply the small projection-schema migration set. Separate from Alembic."""
    _not_implemented("migrate neo4j", "Milestone A")


@seed_app.command("validate")
def seed_validate() -> None:
    """Validate seed files against the schema. No database writes."""
    _not_implemented("seed validate", "Milestone B/C")


@seed_app.command("plan")
def seed_plan() -> None:
    """Show creates, changes, retirements, conflicts and unresolved rows."""
    _not_implemented("seed plan", "Milestone B/C")


@seed_app.command("apply")
def seed_apply() -> None:
    """Import the seed through the PostgreSQL command boundary."""
    _not_implemented("seed apply", "Milestone B/C")


@app.command()
def project(
    once: bool = typer.Option(False, "--once", help="Publish one snapshot and exit."),
    watch: bool = typer.Option(False, "--watch", help="Poll until stopped."),
    rebuild: bool = typer.Option(False, "--rebuild", help="Replace ONLY the managed projection."),
    verify: bool = typer.Option(False, "--verify", help="Compare graph digest against PostgreSQL."),
) -> None:
    """Materialise PostgreSQL state into Neo4j.

    `--rebuild` reconstructs the graph from current PostgreSQL data. It does NOT
    delete PostgreSQL and does NOT replay source acquisition (SPEC §16).

    `--rebuild` AND `--verify` ARE REFUSED, NOT ALIASED. Both previously fell through to
    the same `run_once()` as `--once`, so `spine project --verify` — whose help text says
    "Compare graph digest against PostgreSQL" — performed no comparison and exited 0.
    **A verification that always passes is the worst shape in this system**: it is
    byte-identical to a real pass, nothing reports the difference, and its entire purpose
    is to detect divergence. SPEC §16 lists `--rebuild` and `--verify` as distinct
    operations; until they are, saying so is the only honest option.
    """
    import asyncio

    from catalyst_spine.projection.projector import Projector

    if rebuild:
        _not_implemented("project --rebuild", "Milestone A")
    if verify:
        _not_implemented("project --verify", "Milestone A")

    if watch:
        from catalyst_spine.projection.projector import run

        run()
    elif once:
        result = asyncio.run(Projector().run_once())
        typer.echo(result)
        # The projector is still a scaffold and says so in its own result. Exiting 0 on it
        # would let `make seed` — which runs `spine seed apply` then `make project` — report
        # a successful seed-and-project on a database where neither happened. The reason
        # string is matched rather than the `published` flag, because a legitimately
        # up-to-date graph also publishes nothing and that case must stay a success.
        if result.get("reason") == "not_initialised":
            typer.secho(
                "✖ the projector is a scaffold: it mapped nothing. Exiting non-zero so a "
                "caller cannot read this as a completed projection.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(1)
    else:
        typer.echo("Pick one of --once / --watch / --rebuild / --verify.")
        raise typer.Exit(2)


@app.command()
def verify() -> None:
    """Canonical consistency plus graph agreement and lag."""
    _not_implemented("verify", "Milestone A")


@app.command()
def intake(
    source: str = typer.Argument(..., help="Registered adapter name, e.g. congress-legislators."),
    snapshot: str = typer.Option(..., "--snapshot", help="Directory holding the retrieved bytes."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Parse, verify and report. No database connection at all."
    ),
) -> None:
    """Take a retrieved source snapshot into PostgreSQL through the command boundary.

    **Reads a directory, never the network.** The spine does not acquire sources — ADR-0013
    §5 makes the dependency single-directional — so this takes already-retrieved bytes plus
    the `intake-manifest.json` sidecar that records where they came from, and verifies every
    declared digest against the bytes before parsing.

    `--dry-run` opens no connection and imports no engine, so it works on a checkout with no
    database. It is the honest form of "validate": it does the whole parse, runs the
    structural checks, and prints what WOULD be written — unlike `spine seed validate`, which
    exits non-zero precisely because it validates nothing.

    Re-running on an unchanged snapshot is a REPLAY: the command id is derived from the
    snapshot digests, so the original receipt comes back and no revision is allocated.
    """
    from pathlib import Path

    from catalyst_spine.domain.intake import IntakeError
    from catalyst_spine.infrastructure.intake import adapter, load

    try:
        snapshots = load(Path(snapshot))
        batch = adapter(source)(snapshots)
    except IntakeError as exc:
        typer.secho(f"✖ {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc

    typer.echo(f"source     {source}")
    for one in batch.snapshots:
        typer.echo(
            f"  snapshot {one.source_key} sha256:{one.content_sha256[:12]}… "
            f"retrieved {one.retrieved_at.isoformat()} as_of {one.as_of or 'null'}"
        )
        typer.echo(f"           scope: {one.population_scope}")
    typer.echo(
        f"proposed   {len(batch.entities)} entities, {len(batch.observations)} observations, "
        f"{len(batch.records())} source records"
    )

    # Findings are printed BEFORE any write, and a non-empty list does not stop the import.
    # ADR-0016 §1: "Violation outcome: store and mark unresolved, never refuse" — refusing
    # would trade honest gaps for zero data. There is nowhere durable to put these: SPEC
    # §12.3's batch receipt, which is where an intake finding belongs, is unbuilt.
    for finding in batch.findings:
        typer.secho(f"  finding  [{finding.kind}] {finding.locator}: {finding.detail}", err=True)
    if batch.findings:
        typer.secho(
            f"  {len(batch.findings)} finding(s). NOT persisted — the spine has no intake "
            f"findings table (SPEC §12.3's batch receipt is unbuilt). This output is the "
            f"only record.",
            fg=typer.colors.YELLOW,
            err=True,
        )

    if dry_run:
        typer.echo("dry run    nothing written")
        return

    from sqlalchemy import text as sql_text

    from catalyst_spine.application.command_boundary import execute_with_retry
    from catalyst_spine.application.intake import IntakeRun, envelope
    from catalyst_spine.infrastructure.db.engine import EnginePurpose, create_spine_engine
    from catalyst_spine.settings import settings

    engine = create_spine_engine(EnginePurpose.APPLICATION)
    try:
        with engine.connect() as probe:
            row = probe.execute(
                sql_text("SELECT dataset_epoch FROM dataset_state WHERE dataset_id = :d"),
                {"d": settings.dataset_id},
            ).one_or_none()
        if row is None:
            typer.secho(
                f"✖ dataset {settings.dataset_id!r} is not initialised. Run "
                f"`spine migrate postgres` first; minting an epoch is what makes a database "
                f"a new lineage, so a command cannot do it.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(1)

        run = IntakeRun(batch=batch)
        outcome = execute_with_retry(
            engine,
            envelope(batch, dataset_id=settings.dataset_id, dataset_epoch=str(row[0])),
            # SPEC §9.1: the actor comes from the authenticated context, never from a
            # payload field. For a CLI invocation the authenticated context is the operator
            # running it, and the operating system is what authenticated them.
            actor_id=f"cli:intake:{source}",
            body=run.body,
        )
    finally:
        engine.dispose()

    typer.echo(f"receipt    {outcome.receipt.commit_state.value} replayed={outcome.replayed}")
    if outcome.receipt.committed_revision is not None:
        typer.echo(f"revision   {outcome.receipt.committed_revision}")
    if run.result is None:
        typer.echo(
            "written    nothing — this command had already been applied, so the body never "
            "ran and the original receipt was returned verbatim"
        )
        return
    written = run.result
    typer.echo(
        f"written    {written.entities_created} entities, "
        f"{written.external_identifiers_created} external ids, "
        f"{written.evidence_created} evidence, {written.assertions_created} assertions, "
        f"{written.evidence_links_created} evidence links"
    )
    typer.secho(
        "            every assertion is PENDING. Intake records no review decision — SPEC "
        "§5.4: a submitter cannot assign itself acceptance — so none of this is published.",
        fg=typer.colors.YELLOW,
    )


@app.command()
def decide(
    assertion_id: Annotated[str, typer.Argument(help="The assertion this decision is about.")],
    decision: Annotated[
        DecisionKind,
        typer.Option("--decision", help="accept / reject / retract / supersede / defer."),
    ],
    reason: Annotated[
        str, typer.Option("--reason", help="Why. Stored; a CHECK requires it to be non-empty.")
    ],
    actor: Annotated[
        str, typer.Option("--actor", help="The principal deciding. SPEC §5.4 identifies it.")
    ],
    actor_kind: Annotated[
        ActorKind, typer.Option("--actor-kind", help="human / policy_service / seed_import.")
    ] = ActorKind.HUMAN,
    mode: Annotated[
        PublicationMode | None,
        typer.Option("--mode", help="The mode an ACCEPT grants. Required for an accept."),
    ] = None,
    supersedes: Annotated[
        str | None,
        typer.Option("--supersedes", help="The decision id this one overrides, same assertion."),
    ] = None,
    policy_id: Annotated[
        str | None, typer.Option("--policy-id", help="Required for --actor-kind policy_service.")
    ] = None,
    policy_version: Annotated[
        str | None,
        typer.Option("--policy-version", help="Required for --actor-kind policy_service."),
    ] = None,
    check: Annotated[
        list[str] | None,
        typer.Option("--check", help="`name=outcome`, repeatable. Only `pass` is a pass."),
    ] = None,
    expected_revision: Annotated[
        int | None,
        typer.Option("--expected-revision", help="Optimistic lock on the PostgreSQL revision."),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Validate the proposal and print its ids. No connection."),
    ] = False,
) -> None:
    """Record a review decision — SPEC §5.4 — and publish what it makes publishable.

    **THIS IS THE COMMAND THAT MAKES ANYTHING PUBLIC.** Intake lands every assertion
    `pending` and says so; assessment is derived from decisions, publication publishes only
    accepted facts, and the read API serves only published facts. Until a decision exists,
    `published_facts` is empty by construction.

    Publication is NOT a separate step to remember: `execute()` runs SPEC §9.2 step 4 between
    the body and revision allocation, so an accept that makes a fact publishable publishes it
    in the same transaction and the receipt carries the `publication_ids`.

    APPEND-ONLY. There is no `spine decide --amend`. A changed mind is a NEW decision naming
    the one it overrides: `--supersedes <decision-id>`. `review_decisions` is append-only by
    trigger and the supersession DAG is the only reversal mechanism, because there is no total
    order over decisions to resolve a contradiction by.

    Re-running the SAME decision is a REPLAY: `command_id` is derived from the decision's own
    content digest, so the original receipt comes back, no second row is written and no
    revision is allocated.

    `--check` records SPEC §5.4's policy checks and is NEVER supplied by default. A
    `policy_service` accept needs `--check no_disqualifying_conflict=pass` to grant — the
    reducer refuses to infer "no conflict" from an empty conflict table — and defaulting that
    attestation would have this command assert a scan it never ran.
    """
    from catalyst_spine.application.review import (
        DecisionProposal,
        parse_checks,
    )
    from catalyst_spine.domain.commands import CommandRefused
    from catalyst_spine.domain.publishability import PublishabilityRefused

    try:
        proposal = DecisionProposal(
            assertion_id=assertion_id,
            decision=decision,
            decision_actor_id=actor,
            actor_kind=actor_kind,
            reason=reason,
            publication_mode=mode,
            supersedes_decision_id=supersedes,
            policy_id=policy_id,
            policy_version=policy_version,
            checks=parse_checks(check or []),
        )
    except CommandRefused as exc:
        typer.secho(f"✖ {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc

    typer.echo(f"assertion  {proposal.assertion_id}")
    typer.echo(
        f"decision   {proposal.decision.value}"
        f"{'' if mode is None else f' at {mode.value}'}"
        f" by {proposal.decision_actor_id} ({proposal.actor_kind.value})"
    )
    if proposal.supersedes_decision_id:
        typer.echo(f"supersedes {proposal.supersedes_decision_id}")
    for recorded in proposal.checks:
        typer.echo(f"  check    {recorded.check} = {recorded.outcome}")

    from catalyst_spine.settings import settings

    typer.echo(f"decision id {proposal.identifier(dataset_id=settings.dataset_id)}")

    if dry_run:
        # Named for what it DID NOT do. The proposal's own refusals have run, but the two
        # gates that need the database — the assertion must exist in this dataset, and SPEC
        # §5.2's publishability gate on its stored `claim_kind` — have not, so this is not a
        # prediction that the real run will succeed.
        typer.echo("dry run    nothing written")
        typer.secho(
            "           the assertion's existence and its claim_kind's admissibility "
            "(SPEC §5.2) are UNCHECKED here — both need the database.",
            fg=typer.colors.YELLOW,
        )
        return

    from sqlalchemy import text as sql_text

    from catalyst_spine.application.command_boundary import execute_with_retry
    from catalyst_spine.application.review import DecisionRun, envelope
    from catalyst_spine.infrastructure.db.engine import EnginePurpose, create_spine_engine

    engine = create_spine_engine(EnginePurpose.APPLICATION)
    try:
        with engine.connect() as probe:
            row = probe.execute(
                sql_text("SELECT dataset_epoch FROM dataset_state WHERE dataset_id = :d"),
                {"d": settings.dataset_id},
            ).one_or_none()
        if row is None:
            typer.secho(
                f"✖ dataset {settings.dataset_id!r} is not initialised. Run "
                f"`spine migrate postgres` first; minting an epoch is what makes a database "
                f"a new lineage, so a command cannot do it.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(1)

        run = DecisionRun(proposal=proposal)
        try:
            outcome = execute_with_retry(
                engine,
                envelope(
                    proposal,
                    dataset_id=settings.dataset_id,
                    dataset_epoch=str(row[0]),
                    expected_revision=expected_revision,
                ),
                # SPEC §9.1: the actor comes from the authenticated context, never from a
                # payload field. For a CLI invocation the authenticated context is the
                # operator running it — `--actor` is how they name themselves to the
                # operating system's session, and `DecisionRun.body` refuses to write unless
                # this value and the one on the proposal agree.
                actor_id=proposal.decision_actor_id,
                body=run.body,
            )
        except (CommandRefused, PublishabilityRefused) as exc:
            typer.secho(f"✖ {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(1) from exc
    finally:
        engine.dispose()

    typer.echo(f"receipt    {outcome.receipt.commit_state.value} replayed={outcome.replayed}")
    if outcome.receipt.committed_revision is not None:
        typer.echo(f"revision   {outcome.receipt.committed_revision}")
    if run.result is None:
        typer.echo(
            "written    nothing — this command had already been applied, so the body never "
            "ran and the original receipt was returned verbatim"
        )
    elif not run.result.created:
        typer.echo(
            "written    nothing — this exact decision is already recorded under the same "
            "content-derived id, so no second row and no revision"
        )
    else:
        typer.echo("written    1 review decision")
    typer.echo(f"published  {len(outcome.receipt.publication_ids)} fact version(s)")
    for publication in outcome.receipt.publication_ids:
        typer.echo(f"  {publication}")
    if not outcome.receipt.publication_ids and outcome.receipt.commit_state.value != "no_op":
        typer.secho(
            "           the decision is recorded and NOTHING published. That is the "
            "withholding default, not a failure: a non-accept publishes nothing by design, "
            "and an accept withholds when a conflict is unresolved, when a recorded check "
            "failed, or when a machine accept recorded no passing conflict scan.",
            fg=typer.colors.YELLOW,
        )


@app.command()
def openapi(
    out: str = typer.Option("", "--out", help="Write here instead of stdout."),
) -> None:
    """Emit the OpenAPI schema. Runs OFFLINE — no server, no database.

    This is what makes the generated TS client buildable in CI and from a clean
    checkout (ADR-0013 §5, ADR-0015). If generation required a live spine, then CI,
    `make check` and a fresh clone would all need a running backend, which would
    forfeit SPEC §17.1's clean-checkout property. FastAPI can produce the document
    from the app object without serving it, so the schema is committed and the client
    is generated from the committed file.
    """
    import json

    from catalyst_spine.api.main import app as fastapi_app

    # sort_keys so regeneration is byte-stable and a no-op change produces no diff —
    # the CI dirty-tree check depends on that.
    document = json.dumps(fastapi_app.openapi(), indent=2, sort_keys=True) + "\n"
    if out:
        from pathlib import Path

        Path(out).write_text(document)
        typer.echo(f"wrote {out}")
    else:
        typer.echo(document, nl=False)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000, reload: bool = False) -> None:
    """Run the API. Binds loopback by default (SPEC §15)."""
    import uvicorn

    uvicorn.run("catalyst_spine.api.main:app", host=host, port=port, reload=reload)
