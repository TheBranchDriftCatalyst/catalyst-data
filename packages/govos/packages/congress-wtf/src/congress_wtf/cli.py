"""The `wtf` CLI."""

from __future__ import annotations

from pathlib import Path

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
    """Report what the local stone store holds — observations AND findings.

    Findings are reported alongside observations, and deliberately not hidden behind
    a flag. The whole point of a separate finding log is that a retrieval failure is
    visible rather than inferred from a short record count; an operator summary that
    showed only observations would reinstate exactly that inference.
    """
    store = LocalArtifactStore(root)
    cas = Path(store.root) / "cas"
    artifacts = sum(1 for p in cas.rglob("*") if p.is_file()) if cas.exists() else 0

    observation_days = store.log_days()
    finding_days = store.log_days(findings=True)

    typer.echo(f"stone root       : {Path(store.root).resolve()}")
    typer.echo(f"artifacts        : {artifacts}")
    typer.echo(f"observation days : {len(observation_days)}")
    for day in observation_days[-5:]:
        typer.echo(f"  {day}  {_count(store, day, findings=False)}")

    typer.echo(f"finding days     : {len(finding_days)}")
    for day in finding_days[-5:]:
        typer.echo(f"  {day}  {_count(store, day, findings=True)}")
    if not finding_days:
        typer.echo("  (no findings — note this means none were RECORDED, which is")
        typer.echo("   only the same as 'nothing failed' once a fetcher has run)")


def _count(store: LocalArtifactStore, day: str, *, findings: bool) -> str:
    """Record count for one day, or the read error.

    `read_log` raises on a torn line rather than skipping it, so this reports the
    failure instead of printing a quietly-short number — a CLI that swallowed the
    error would turn a durability incident back into silent data loss.
    """
    try:
        return f"{sum(1 for _ in store.read_log(day, findings=findings))} records"
    except OSError as exc:
        return f"UNREADABLE — {exc}"
