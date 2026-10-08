"""The `spine` CLI — the real implementation the Makefile names.

SPEC §16: "Equivalent CLI operations must be directly usable through
`poetry run spine ...`" (uv here). The Makefile is a thin naming layer over this,
which is why there is no second task runner (ADR-0012).
"""

from __future__ import annotations

from typing import NoReturn

import typer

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
