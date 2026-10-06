"""Guard the guard: prove the import-linter contracts are not vacuous.

WHY THIS FILE EXISTS. `make test-spine-isolated` once reported success while
asserting nothing — a uv workspace shares one `.venv`, so the "isolated" run still
had `congress_wtf` importable. A passing check that checks nothing is worse than no
check, because it buys false confidence.

So these tests do two different jobs:

  1. The contracts are DECLARED — all five, by name. Catches silent deletion.
  2. The contracts FIRE — a deliberate violation is introduced and
     `lint-imports` is asserted to catch it. Catches vacuity.

Test 2 writes a module into the real source tree and removes it in a `finally`.
That is deliberate: running against the real configuration is the only thing that
proves the real configuration works. It is why these tests must not run in
parallel with anything that imports the spine.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

#: Every test here inspects the REPOSITORY — it reads `pyproject.toml`, writes probe
#: modules into the source tree, and runs `lint-imports` over the monorepo's import
#: graph. None of that describes the installed `catalyst-spine` distribution, and
#: `make test-spine-isolated` deliberately installs ONLY that distribution (with
#: `congress_wtf` absent), so the independence contract cannot even be evaluated there.
#:
#: Marked rather than skipped conditionally, so the exclusion is visible in the Makefile
#: command instead of hidden in a runtime guess about which environment this is.
pytestmark = pytest.mark.repo_tree

REPO_ROOT = Path(__file__).resolve().parents[3]
SPINE_SRC = REPO_ROOT / "packages" / "catalyst-spine" / "src" / "catalyst_spine"

#: Every contract that must exist, keyed by the ADR or SPEC section it enforces.
#: Adding a contract to pyproject.toml without adding it here is fine; REMOVING one
#: from pyproject.toml without removing it here fails, which is the point.
REQUIRED_CONTRACTS = {
    "ADR-0013 §5": "The two packages never import each other",
    "ADR-0001 point 3": "The projector cannot infer, assess, or publish",
    "SPEC §16 purity": "The domain layer has no I/O",
    "layering": "Layering: api -> application -> domain",
    "dependency inversion": "Infrastructure implements domain ports, never the reverse",
    "SPEC §9.2 no external I/O": "The command boundary reaches nothing external",
}


#: The console script, resolved next to the running interpreter. NOT
#: `python -m importlinter.cli` — that module has no `__main__` guard, so it imports
#: cleanly and exits 0 without running anything. These tests caught exactly that on
#: their first run, which is a pleasing demonstration of why they exist.
LINT_IMPORTS = Path(sys.executable).parent / "lint-imports"


def _lint_imports() -> subprocess.CompletedProcess[str]:
    assert LINT_IMPORTS.exists(), f"lint-imports not found at {LINT_IMPORTS}. Run `make bootstrap`."
    return subprocess.run(
        [str(LINT_IMPORTS), "--no-logo"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _contracts() -> list[dict]:
    with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["tool"]["importlinter"]["contracts"]


# ── 1. the contracts are declared ─────────────────────────────────────────────


@pytest.mark.parametrize(("enforces", "prefix"), REQUIRED_CONTRACTS.items())
def test_contract_is_declared(enforces: str, prefix: str) -> None:
    """Each architectural contract is present in pyproject.toml."""
    names = [c["name"] for c in _contracts()]
    assert any(n.startswith(prefix) for n in names), (
        f"The contract enforcing {enforces} is gone from "
        f"[tool.importlinter]. Declared contracts: {names}"
    )


def test_package_boundary_is_independence_not_one_way() -> None:
    """The package contract must be `independence`, in both directions.

    ADR-0013 §5: the dependency arrow congress-wtf -> spine is real but lives at the
    HTTP level — at P1 congress-wtf gets a client GENERATED from the spine's OpenAPI
    schema, and generated code does not import catalyst_spine. Downgrading this to a
    one-way `forbidden` would permit congress_wtf to import the spine directly,
    which is the shared-code coupling ADR-0002 §3 refused.
    """
    contract = next(c for c in _contracts() if c["name"].startswith("The two packages never"))
    assert contract["type"] == "independence", (
        f"Expected an `independence` contract, found {contract['type']!r}. "
        "A one-way `forbidden` would allow congress_wtf -> catalyst_spine imports."
    )
    assert set(contract["modules"]) == {"catalyst_spine", "congress_wtf"}


# ── 2. the contracts fire ─────────────────────────────────────────────────────


def test_contracts_pass_on_a_clean_tree() -> None:
    """Baseline: the real tree satisfies every contract."""
    result = _lint_imports()
    assert result.returncode == 0, (
        f"lint-imports failed on a clean tree:\n{result.stdout}\n{result.stderr}"
    )
    assert "0 broken" in result.stdout


def test_the_command_boundary_cannot_reach_the_network() -> None:
    """SPEC §9.2's prohibitions, proven enforceable rather than documented.

    "There is no Neo4j write, HTTP fetch, LLM call, file write, or notification
    delivery inside this transaction." Three of those are a network client, so the
    contract makes the clients unreachable from the layer that owns the transaction —
    a command body cannot fetch what its package cannot import, even indirectly
    through a helper.

    This is NOT redundant with the runtime tripwire in
    `test_command_boundary_integration.py`. The tripwire proves the one command it
    exercises makes no external call; this proves no command CAN, including ones not
    written yet. An accidental call on a covered path is the tripwire's job; the
    dependency that would make such a call possible anywhere is this one's.

    The violation is written INDIRECTLY, through a helper, because that is the case the
    per-file linters cannot see and therefore the one worth proving.
    """
    helper = SPINE_SRC / "application" / "_io_probe_helper.py"
    entry = SPINE_SRC / "application" / "_io_probe.py"
    try:
        helper.write_text("import httpx  # noqa\n")
        entry.write_text("from catalyst_spine.application import _io_probe_helper  # noqa\n")

        result = _lint_imports()
        assert result.returncode != 0, (
            "An httpx import reachable from catalyst_spine.application was NOT caught. "
            f"SPEC §9.2's prohibition is unenforced.\n{result.stdout}"
        )
        assert "reaches nothing external" in result.stdout, (
            f"A contract broke, but not this one:\n{result.stdout}"
        )
    finally:
        helper.unlink(missing_ok=True)
        entry.unlink(missing_ok=True)

    assert _lint_imports().returncode == 0, "the probe files were not fully removed"


def test_an_indirect_boundary_violation_is_caught() -> None:
    """A TWO-HOP violation must be caught — the case ruff cannot see.

    `ruff`'s banned-api rule is a per-file check, so it only catches a literal
    `import congress_wtf` written inside spine source. It cannot see
    `spine.api -> spine.application.helper -> congress_wtf`. import-linter walks the
    graph, so it can. If this test ever fails, the graph-level guard has been lost
    and only the shallow one remains.
    """
    helper = SPINE_SRC / "application" / "_contract_probe_helper.py"
    entry = SPINE_SRC / "api" / "_contract_probe.py"
    try:
        helper.write_text("import congress_wtf.layers  # noqa\n")
        entry.write_text("from catalyst_spine.application import _contract_probe_helper  # noqa\n")

        result = _lint_imports()
        assert result.returncode != 0, (
            "An indirect spine -> congress_wtf import was NOT caught. "
            f"The boundary guard is vacuous.\n{result.stdout}"
        )
        assert "never import each other" in result.stdout
        # The chain itself must appear, not merely a verdict — a report that cannot
        # name the path is not actionable.
        assert "_contract_probe_helper" in result.stdout
    finally:
        helper.unlink(missing_ok=True)
        entry.unlink(missing_ok=True)


def test_a_projector_reaching_the_derivation_layer_is_caught() -> None:
    """ADR-0001 point 3 as an import graph property.

    The projector may not infer a fact, assess a claim, or publish. `application/`
    is where derivation, assessment and publication live, so this contract is that
    prohibition made mechanical instead of remembered.
    """
    probe = SPINE_SRC / "projection" / "_contract_probe.py"
    target = SPINE_SRC / "application" / "_contract_probe_target.py"
    try:
        target.write_text("VALUE = 1\n")
        probe.write_text("from catalyst_spine.application import _contract_probe_target  # noqa\n")

        result = _lint_imports()
        assert result.returncode != 0, (
            "The projector was allowed to import the derivation layer. "
            f"ADR-0001 point 3 is unenforced.\n{result.stdout}"
        )
        assert "projector cannot infer" in result.stdout
    finally:
        probe.unlink(missing_ok=True)
        target.unlink(missing_ok=True)


def test_domain_io_is_caught() -> None:
    """The domain layer must stay pure, transitively.

    Proven via an indirect path: domain -> api -> fastapi. The domain holds
    identity, the predicate registry, temporal rules and the reducers; SPEC §17.3
    wants property-based tests over them, which is only cheap while they need no
    database.
    """
    probe = SPINE_SRC / "domain" / "_contract_probe.py"
    try:
        probe.write_text("from catalyst_spine.api import main  # noqa\n")

        result = _lint_imports()
        assert result.returncode != 0, (
            f"The domain layer was allowed to reach I/O.\n{result.stdout}"
        )
        assert "domain layer has no I/O" in result.stdout
        # The transitive driver dependency must be reported, not just the direct hop.
        assert "fastapi" in result.stdout
    finally:
        probe.unlink(missing_ok=True)
