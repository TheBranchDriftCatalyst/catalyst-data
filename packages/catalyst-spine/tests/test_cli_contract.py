"""The CLI's honesty contract: an unimplemented command must FAIL, not report success.

WHY THIS EXISTS. Five commands — `seed validate`, `seed plan`, `seed apply`,
`migrate neo4j`, `verify` — echoed "Not implemented in the scaffold" and **exited 0**.
Two more, `project --rebuild` and `project --verify`, silently fell through to the same
`Projector.run_once()` as `--once`.

Measured consequences before the fix, every one of them a Makefile target reporting
success for work that did not happen:

    make seed-validate   validated nothing, passed
    make verify-spine    verified nothing, passed
    make migrate         migrated PostgreSQL, no-opped Neo4j, passed
    make seed            imported nothing, projected an empty database, passed — and its
                         own "⚠ projection failed" branch could never fire, because
                         `spine project` exited 0 too

The worst of them was `project --verify`. Its help text says "Compare graph digest
against PostgreSQL"; it compared nothing and exited 0. **A verification that always
passes is byte-identical to a real pass**, nothing reports the difference, and detecting
divergence is the command's entire reason to exist.

SPEC §16 requires these operations to be "directly usable", and the Makefile is a thin
naming layer over this CLI — so a stub that exits 0 propagates a false success into every
caller, including CI.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from typer.testing import CliRunner

from catalyst_spine.cli import app

runner = CliRunner()

CLI_SOURCE = Path(__file__).resolve().parents[1] / "src" / "catalyst_spine" / "cli.py"

#: Commands that are not implemented yet, as a REGISTER rather than a rule.
#:
#: Deliberately a hand-written list. When one of these is implemented, DELETE ITS ROW —
#: that edit is the point, because it makes "this capability now exists" a reviewed diff
#: instead of a silent behaviour change. The companion test
#: `test_no_command_announces_itself_unimplemented_on_a_success_exit` is the part that
#: generalises to commands added later.
UNIMPLEMENTED: tuple[tuple[str, ...], ...] = (
    ("seed", "validate"),
    ("seed", "plan"),
    ("seed", "apply"),
    ("migrate", "neo4j"),
    ("verify",),
    ("project", "--rebuild"),
    ("project", "--verify"),
)


@pytest.mark.parametrize("argv", UNIMPLEMENTED, ids=lambda a: " ".join(a))
def test_an_unimplemented_command_exits_non_zero(argv: tuple[str, ...]) -> None:
    """The invariant: absent capability => non-zero exit.

    This test can fail in exactly one way — someone makes a stub exit 0 again — which is
    precisely the regression it exists to catch. It is NOT asserting the message text,
    because the message is allowed to change and the exit code is not.
    """
    result = runner.invoke(app, list(argv))
    assert result.exit_code != 0, (
        f"`spine {' '.join(argv)}` exited 0 while doing nothing. Every Makefile target "
        f"and CI step that calls it then reports success for work that did not happen. "
        f"Route the refusal through `cli._not_implemented`, which exits 1.\n"
        f"Output was:\n{result.output}"
    )


@pytest.mark.parametrize("argv", UNIMPLEMENTED, ids=lambda a: " ".join(a))
def test_an_unimplemented_command_says_so_on_stderr(argv: tuple[str, ...]) -> None:
    """A refusal has to be legible, not just a bare exit code.

    Separate from the exit-code test on purpose: a command could exit non-zero for an
    unrelated reason (a missing database, a usage error) and the exit-code test alone
    would pass while the operator learned nothing. Both halves together say "refused,
    and here is why".
    """
    result = runner.invoke(app, list(argv))
    assert "not implemented" in result.output.lower(), (
        f"`spine {' '.join(argv)}` exited {result.exit_code} without saying it is "
        f"unimplemented, so an operator cannot tell a missing capability from a broken "
        f"environment.\nOutput was:\n{result.output}"
    )


def test_project_rebuild_and_verify_are_not_aliases_for_once() -> None:
    """`--rebuild` and `--verify` must REFUSE, never silently do `--once`'s work.

    The original bug: `elif once or rebuild or verify:` sent all three down one path. So
    `--verify` ran a projection pass and reported success without comparing anything.
    This pins the distinction structurally — the three flags must not share a branch — by
    checking the refusal happens BEFORE any projector work, which is observable because a
    refusal names the flag it refused.
    """
    for flag in ("--rebuild", "--verify"):
        result = runner.invoke(app, ["project", flag])
        assert result.exit_code != 0, f"project {flag} exited 0"
        assert flag in result.output, (
            f"project {flag} did not name the flag it refused, so it is indistinguishable "
            f"from a generic projector failure. Output:\n{result.output}"
        )


def test_no_command_announces_itself_unimplemented_on_a_success_exit() -> None:
    """The STRUCTURAL guard, and the one that covers commands written after today.

    Reads `cli.py`'s AST and asserts no function body both prints an
    unimplemented-sounding message and lacks a raise. The register above cannot do this:
    it only knows the commands that existed when someone remembered to add a row.

    An AST check rather than a grep, because a grep for "not implemented" matches this
    module's own docstrings and comments — which is how such a guard ends up either
    noisy or quietly disabled.
    """
    tree = ast.parse(CLI_SOURCE.read_text())
    offenders: list[str] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        # Does this function print something that sounds like an unimplemented notice?
        announces = False
        for inner in ast.walk(node):
            if not isinstance(inner, ast.Constant) or not isinstance(inner.value, str):
                continue
            if "not implemented" in inner.value.lower():
                announces = True
                break
        if not announces:
            continue
        # If it does, it must also raise — `typer.Exit`, or anything else. A function that
        # announces absence and then returns normally exits 0.
        raises = any(isinstance(inner, ast.Raise) for inner in ast.walk(node))
        if not raises:
            offenders.append(node.name)

    assert not offenders, (
        f"These functions in cli.py announce that something is not implemented and then "
        f"RETURN NORMALLY, which exits 0: {offenders}. A caller — `make seed`, CI — reads "
        f"that as success. Raise `typer.Exit` with a non-zero code, or call "
        f"`cli._not_implemented`."
    )


def test_the_register_covers_every_command_routed_through_not_implemented() -> None:
    """The register must not drift behind the source.

    Counts the call sites of `_not_implemented` in `cli.py` and requires the register to
    account for all of them. Without this, someone adds a sixth stub, forgets the register
    row, and the parametrised tests above silently stop covering it — a finding not
    reported, which is this project's named worst failure mode.
    """
    tree = ast.parse(CLI_SOURCE.read_text())
    call_sites = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_not_implemented"
    ]
    assert len(call_sites) == len(UNIMPLEMENTED), (
        f"cli.py has {len(call_sites)} `_not_implemented` call sites but UNIMPLEMENTED "
        f"lists {len(UNIMPLEMENTED)} commands. Add the missing row, or delete the stale "
        f"one if you just implemented a command."
    )


def test_openapi_still_succeeds() -> None:
    """The control. If every command exited non-zero this file would pass vacuously.

    `spine openapi` is fully implemented and runs offline, so it MUST exit 0 — which is
    what proves the tests above are measuring the stubs rather than a CLI that is simply
    broken for everything.
    """
    result = runner.invoke(app, ["openapi"])
    assert result.exit_code == 0, f"`spine openapi` broke: {result.output}"
    assert '"openapi"' in result.output, "openapi emitted no schema document"
