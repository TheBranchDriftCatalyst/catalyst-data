"""The `wtf` CLI."""

from __future__ import annotations

import typer

from congress_wtf.store import LocalArtifactStore

app = typer.Typer(no_args_is_help=True, add_completion=False, help="congress-wtf operations.")


@app.callback()
def _main() -> None:
    """congress-wtf operations.

    This no-op callback exists to keep the app in SUBCOMMAND mode. Typer collapses a
    Typer() with exactly one command and no callback into that single command, so
    `wtf stone-stat` failed with "Got unexpected extra argument(s) (stone-stat)" —
    the subcommand name was being parsed as a positional argument. The collapse is
    silent and reverses itself the moment a second command is added, which is the
    worst version of the bug: it would have fixed itself later and looked like it had
    never been broken.
    """


@app.command()
def stone_stat(root: str = ".local/stone") -> None:
    """Report what the local stone store holds."""
    from pathlib import Path

    store = LocalArtifactStore(root)
    cas = Path(store.root) / "cas"
    artifacts = sum(1 for p in cas.rglob("*") if p.is_file()) if cas.exists() else 0
    obs_dir = Path(store.root) / "observations"
    days = sorted(p.name for p in obs_dir.glob("*.jsonl.gz")) if obs_dir.exists() else []
    typer.echo(f"stone root       : {Path(store.root).resolve()}")
    typer.echo(f"artifacts        : {artifacts}")
    typer.echo(f"observation days : {len(days)}")
    for d in days[-5:]:
        typer.echo(f"  {d}")
