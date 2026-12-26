"""The spine must never import the ingestion plane — ADR-0013 §5, beads gov_os-iai.

    congress-wtf  ──────▶  spine     at P1, via a GENERATED OpenAPI client
    spine  ──X──▶  congress-wtf      never, in either phase

ADR-0013 §5 asks for four checks, not four intentions. This file is check 2, and it
walks the AST rather than grepping, because grep cannot tell these apart:

    import congress_wtf                      a violation
    from congress_wtf.store import ...       a violation
    importlib.import_module("congress_wtf")  a violation grep sees as a string
    # never import congress_wtf              a comment grep flags as a violation
    "ADR-0013: do not import congress_wtf"   a docstring grep flags as a violation

The last two matter in practice: the source tree is full of comments *naming* the
prohibition, so a grep-based check is guaranteed to produce false positives and will
be deleted by the first person it annoys. `make check` keeps its grep as a cheap
pre-commit tripwire; this is the one that can be trusted.

Check 1 (the suite runs with congress-wtf UNINSTALLED) is `make test-spine-isolated`.
Check 3 (no shared package may be added) is the `packages/contracts` assertion below
plus the one in `make check`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

#: The module the spine may not reach for, in any form.
FORBIDDEN = "congress_wtf"

SPINE_SRC = Path(__file__).resolve().parents[1] / "src" / "catalyst_spine"
REPO_ROOT = Path(__file__).resolve().parents[3]


def _python_files() -> list[Path]:
    return sorted(SPINE_SRC.rglob("*.py"))


def _static_import_offenders(tree: ast.AST) -> list[str]:
    """Real `import` / `from ... import` statements naming the forbidden module.

    Factored out of the per-file test so the SAME code that scans the real tree can
    be fed deliberate violations — see `test_the_static_walker_actually_fires`. A
    detector that is only ever run against a clean tree is indistinguishable from
    one that detects nothing, which is the failure this whole file exists to prevent
    one layer up (SESSION_STATUS.md gotcha 1).
    """
    offenders: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == FORBIDDEN or alias.name.startswith(FORBIDDEN + "."):
                    offenders.append(f"line {node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == FORBIDDEN or mod.startswith(FORBIDDEN + "."):
                names = ", ".join(a.name for a in node.names)
                offenders.append(f"line {node.lineno}: from {mod} import {names}")
    return offenders


def _dynamic_import_offenders(tree: ast.AST) -> list[str]:
    """`importlib.import_module("congress_wtf")` and `__import__("congress_wtf")`.

    The spellings someone reaches for when a static check blocks the obvious one.
    """
    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = (
            func.attr
            if isinstance(func, ast.Attribute)
            else func.id
            if isinstance(func, ast.Name)
            else ""
        )
        if name not in {"import_module", "__import__"}:
            continue
        for arg in node.args:
            if (
                isinstance(arg, ast.Constant)
                and isinstance(arg.value, str)
                and (arg.value == FORBIDDEN or arg.value.startswith(FORBIDDEN + "."))
            ):
                offenders.append(f"line {node.lineno}: {name}({arg.value!r})")
    return offenders


def test_the_source_tree_was_actually_found() -> None:
    """Guard against the whole suite passing because the glob matched nothing.

    A test that walks a directory is only as good as the directory existing. Without
    this, moving `src/` would turn every assertion below into a vacuous pass — the
    failure mode where the invariant stops being checked and nothing goes red.
    """
    assert SPINE_SRC.is_dir(), f"spine source tree not at {SPINE_SRC}"
    files = _python_files()
    assert len(files) >= 8, f"expected the spine's modules, found {len(files)}: {files}"
    assert (SPINE_SRC / "api" / "main.py") in files


@pytest.mark.parametrize("path", _python_files(), ids=lambda p: str(p.name))
def test_module_does_not_import_congress_wtf(path: Path) -> None:
    """Walk the AST of every spine module for a real import of the ingestion plane.

    Covers `import x`, `from x import y`, and relative-import edge cases. Deliberately
    does NOT look at comments or docstrings, which is the entire point.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    offenders = _static_import_offenders(tree)

    assert not offenders, (
        f"ADR-0013 §5 VIOLATED in {path.relative_to(REPO_ROOT)}:\n  "
        + "\n  ".join(offenders)
        + "\n\nThe dependency is single-directional: congress-wtf -> spine, and at P1 "
        "through a GENERATED OpenAPI client, never a Python import. The spine must "
        "start and pass its acceptance gate with congress-wtf uninstalled "
        "(`make test-spine-isolated`)."
    )


@pytest.mark.parametrize("path", _python_files(), ids=lambda p: str(p.name))
def test_module_does_not_import_congress_wtf_dynamically(path: Path) -> None:
    """The same prohibition, routed around the import statement.

    `importlib.import_module("congress_wtf")` and `__import__("congress_wtf")` are
    imports that the previous test cannot see, and they are what someone reaches for
    when a static check blocks the obvious spelling. Catching them is the difference
    between an enforced boundary and a speed bump.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    offenders = _dynamic_import_offenders(tree)

    assert not offenders, (
        f"ADR-0013 §5 VIOLATED (dynamic import) in {path.relative_to(REPO_ROOT)}:\n  "
        + "\n  ".join(offenders)
    )


# ── the walker is only trusted once seen to fire ──────────────────────────────
#
# Everything above passes on a clean tree, which is exactly the state in which a
# broken detector and a working one are indistinguishable. FOUND BY MUTATION:
# changing `FORBIDDEN` to a module name that appears nowhere left all 36 per-file
# assertions green — the AST walk ran, found nothing, and reported success, which is
# the same defect as `make test-spine-isolated` reporting success while sharing a
# `.venv` and `python -m importlinter.cli` exiting 0 without running.
#
# The fire tests feed the detector source TEXT rather than writing probe modules
# into the real tree. `test_import_contracts.py` has to use the real tree because it
# is exercising a real import graph; this file is testing a pure function over an
# AST, so synthetic source is both sufficient and safe to run in parallel.

_STATIC_VIOLATIONS = {
    "plain-import": "import congress_wtf\n",
    "submodule-import": "import congress_wtf.store\n",
    "aliased-import": "import congress_wtf.layers as layers\n",
    "from-package": "from congress_wtf import layers\n",
    "from-submodule": "from congress_wtf.store import LocalArtifactStore\n",
    "nested-in-function": "def helper():\n    from congress_wtf.layers import Layer\n    return Layer\n",
    "guarded-by-type-checking": (
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import congress_wtf.store\n"
    ),
}

#: The false positives a grep-based check produces, which is why this walks the AST.
#: All five appear in the real source tree — this file's own docstring contains two
#: of them — so a detector that flags any of them gets deleted by the first person it
#: annoys, and the boundary goes unguarded for a different reason.
_STATIC_INNOCENT = {
    "comment": "# never import congress_wtf — ADR-0013 §5\n",
    "module-docstring": '"""ADR-0013: do not import congress_wtf from the spine."""\n',
    "string-literal": 'MESSAGE = "the spine must never import congress_wtf"\n',
    "longer-module-name": "import congress_wtf_client  # a GENERATED client is the sanctioned seam\n",
    "attribute-of-that-name": "class Cfg:\n    congress_wtf = False\n",
}


@pytest.mark.parametrize("source", _STATIC_VIOLATIONS.values(), ids=list(_STATIC_VIOLATIONS))
def test_the_static_walker_actually_fires(source: str) -> None:
    """Each real spelling of the violation is detected. Proves the walker is not blind."""
    offenders = _static_import_offenders(ast.parse(source))
    assert offenders, (
        f"the AST walker did not flag:\n{source}\nEvery per-file assertion in this "
        f"module is vacuous while this is true."
    )


@pytest.mark.parametrize("source", _STATIC_INNOCENT.values(), ids=list(_STATIC_INNOCENT))
def test_the_static_walker_does_not_cry_wolf(source: str) -> None:
    """And each near-miss is NOT detected — the reason this is an AST walk and not a grep.

    `congress_wtf_client` is the load-bearing one: ADR-0013 §5's sanctioned seam is a
    GENERATED OpenAPI client, and a prefix match would ban the very thing the ADR
    prescribes.
    """
    assert _static_import_offenders(ast.parse(source)) == []


_DYNAMIC_VIOLATIONS = {
    "importlib": 'import importlib\nm = importlib.import_module("congress_wtf")\n',
    "importlib-submodule": 'import importlib\nm = importlib.import_module("congress_wtf.store")\n',
    "bare-import-module": 'from importlib import import_module\nm = import_module("congress_wtf")\n',
    "dunder-import": 'm = __import__("congress_wtf")\n',
}

_DYNAMIC_INNOCENT = {
    "a-permitted-module": 'import importlib\nm = importlib.import_module("catalyst_spine.domain")\n',
    "longer-module-name": 'import importlib\nm = importlib.import_module("congress_wtf_client")\n',
    "mentioned-in-a-string": 'ERR = "do not import_module congress_wtf"\n',
}


@pytest.mark.parametrize("source", _DYNAMIC_VIOLATIONS.values(), ids=list(_DYNAMIC_VIOLATIONS))
def test_the_dynamic_walker_actually_fires(source: str) -> None:
    """The routed-around spellings are detected too, or the static check is a speed bump."""
    assert _dynamic_import_offenders(ast.parse(source)), (
        f"the dynamic-import walker did not flag:\n{source}"
    )


@pytest.mark.parametrize("source", _DYNAMIC_INNOCENT.values(), ids=list(_DYNAMIC_INNOCENT))
def test_the_dynamic_walker_does_not_cry_wolf(source: str) -> None:
    assert _dynamic_import_offenders(ast.parse(source)) == []


def test_no_shared_contracts_package_exists() -> None:
    """ADR-0013 §5 check 3, and the reason it is a check and not a convention.

    A `packages/contracts` leaf shared by both sides is the coupling ADR-0002 §3
    refused to adopt from `../catalyst-llm/packages/catalyst-contracts-core`.
    Recreating it inside gov-os is the same mistake with a shorter path: it turns
    every envelope change into a two-package release, where a generated client from a
    published schema versions cleanly.

    It is phrased as "this directory does not exist" because the failure mode is a
    well-intentioned refactor, and a refactor that trips a test becomes the design
    discussion the ADR asks for.
    """
    forbidden = REPO_ROOT / "packages" / "contracts"
    assert not forbidden.exists(), (
        f"{forbidden} exists. ADR-0013 §5: a shared contracts package between the "
        "spine and congress-wtf is a DESIGN DISCUSSION, not a refactor. The P1 seam "
        "is a generated OpenAPI client, committed, so contract drift shows up as a "
        "diff rather than a runtime surprise."
    )


def test_spine_distribution_does_not_depend_on_congress_wtf() -> None:
    """Belt and braces at the packaging layer, where the import would come from.

    An AST check proves no module imports it today. A dependency declaration is how
    it would become importable tomorrow — and `uv sync` would then make the violation
    work, which is worse than making it fail.
    """
    import tomllib

    manifest = REPO_ROOT / "packages" / "catalyst-spine" / "pyproject.toml"
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))

    declared: list[str] = list(data["project"].get("dependencies", []))
    for extra in data["project"].get("optional-dependencies", {}).values():
        declared.extend(extra)

    offenders = [d for d in declared if "congress" in d.lower().replace("_", "-")]
    assert not offenders, (
        f"catalyst-spine declares {offenders}. ADR-0013 §5: there must never be a "
        "congress-wtf dependency, in dependencies or in an extra."
    )
