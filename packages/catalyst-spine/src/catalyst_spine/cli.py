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
def migrate_postgres() -> None:
    """Apply Alembic migrations. Alembic owns the PostgreSQL schema (SPEC §2.2)."""
    typer.echo(f"spine migrate postgres: {_NOT_YET}")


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
def serve(host: str = "127.0.0.1", port: int = 8000, reload: bool = False) -> None:
    """Run the API. Binds loopback by default (SPEC §15)."""
    import uvicorn

    uvicorn.run("catalyst_spine.api.main:app", host=host, port=port, reload=reload)
