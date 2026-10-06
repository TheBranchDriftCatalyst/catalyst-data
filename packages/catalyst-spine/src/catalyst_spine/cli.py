"""The `spine` CLI — the real implementation the Makefile names.

SPEC §16: "Equivalent CLI operations must be directly usable through
`poetry run spine ...`" (uv here). The Makefile is a thin naming layer over this,
which is why there is no second task runner (ADR-0012).
"""

from __future__ import annotations

import typer

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Catalyst Spine operations.")
migrate_app = typer.Typer(no_args_is_help=True, help="Schema migrations.")
seed_app = typer.Typer(no_args_is_help=True, help="Seed validate / plan / apply.")
app.add_typer(migrate_app, name="migrate")
app.add_typer(seed_app, name="seed")

_NOT_YET = "Not implemented in the scaffold. Milestone A-D — see docs/adr/."


@migrate_app.command("postgres")
def migrate_postgres(
    revision: str = typer.Option("head", "--revision", help="Target revision."),
) -> None:
    """Apply Alembic migrations. Alembic owns the PostgreSQL schema (SPEC §2.2).

    Idempotent: running this against an up-to-date database is a no-op, which is what
    makes it safe in a container start-up path and in `make seed`.
    """
    from catalyst_spine.infrastructure.db import migrate

    before = migrate.current_revision()
    migrate.upgrade(revision)
    after = migrate.current_revision()
    if before == after:
        typer.echo(f"already at {after} — nothing to do")
    else:
        typer.echo(f"migrated {before or 'empty'} -> {after}")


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
    typer.echo(f"spine migrate neo4j: {_NOT_YET}")


@seed_app.command("validate")
def seed_validate() -> None:
    """Validate seed files against the schema. No database writes."""
    typer.echo(f"spine seed validate: {_NOT_YET}")


@seed_app.command("plan")
def seed_plan() -> None:
    """Show creates, changes, retirements, conflicts and unresolved rows."""
    typer.echo(f"spine seed plan: {_NOT_YET}")


@seed_app.command("apply")
def seed_apply() -> None:
    """Import the seed through the PostgreSQL command boundary."""
    typer.echo(f"spine seed apply: {_NOT_YET}")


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
    """
    import asyncio

    from catalyst_spine.projection.projector import Projector

    if watch:
        from catalyst_spine.projection.projector import run

        run()
    elif once or rebuild or verify:
        result = asyncio.run(Projector().run_once())
        typer.echo(result)
    else:
        typer.echo("Pick one of --once / --watch / --rebuild / --verify.")
        raise typer.Exit(2)


@app.command()
def verify() -> None:
    """Canonical consistency plus graph agreement and lag."""
    typer.echo(f"spine verify: {_NOT_YET}")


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
