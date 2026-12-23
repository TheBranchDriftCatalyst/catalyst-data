"""The capture / testing / benchmark seam, enforced rather than documented.

The previous version of this file parametrized **5 of 10** packages. That
exemption is exactly why ``integrations/dagster.py`` could import
``catalyst_data_sdk.testing.snapshots.viewer.review`` and pass CI: ``integrations``
was simply not in the list. Every production package is covered now, and the
``testing`` <-> ``benchmark`` non-aggression rule is asserted in both directions.
"""

import ast
from pathlib import Path

import catalyst_data_sdk
import pytest

SRC = Path(catalyst_data_sdk.__file__).parent

PRODUCTION_PACKAGES = (
    "assets",
    "catalog",
    "formatting",
    "graph",
    "integrations",
    "pipelines",
    "prompts",
    "providers",
    "sources",
)
"""Everything a host imports at runtime. None of it may reach into ``testing``."""

SEAM_PACKAGES = ("capture", "testing", "benchmark", "viewer")


def imported_modules(path: Path) -> list[str]:
    """Every dotted module name this file imports, including function-body imports.

    ``ast.walk`` deliberately descends into function bodies: the leak that
    motivated this test hid inside ``PipelineSnapshotObserver.__exit__``, where a
    lazy import reads as a cycle-avoidance trick rather than a boundary breach.
    """
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
        elif isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
    return names


def package_imports(package: str) -> list[tuple[Path, str]]:
    root = SRC / package
    return [(path, name) for path in sorted(root.rglob("*.py")) for name in imported_modules(path)]


def assert_no_imports(package: str, forbidden: str) -> None:
    offenders = [
        (path, name) for path, name in package_imports(package) if name.startswith(f"catalyst_data_sdk.{forbidden}")
    ]
    assert not offenders, f"{package}/ must not import catalyst_data_sdk.{forbidden}: " + ", ".join(
        f"{path.relative_to(SRC)} -> {name}" for path, name in offenders
    )


@pytest.mark.parametrize("package", PRODUCTION_PACKAGES)
def test_production_packages_do_not_import_testing(package):
    """A host that never runs a test must still be able to import production code."""
    assert (SRC / package).is_dir(), f"{package} is listed but does not exist"
    assert_no_imports(package, "testing")


@pytest.mark.parametrize("package", PRODUCTION_PACKAGES)
def test_production_packages_do_not_import_benchmark(package):
    assert_no_imports(package, "benchmark")


def test_every_package_is_classified():
    """A new top-level package must be assigned a side of the seam, not forgotten.

    This is the guard the old 5-of-10 parametrization lacked. Adding a package
    without listing it here fails here, instead of silently acquiring an
    exemption from every rule in this file.
    """
    found = {
        path.name
        for path in SRC.iterdir()
        if path.is_dir() and (path / "__init__.py").exists() and not path.name.startswith("_")
    }
    assert found == set(PRODUCTION_PACKAGES) | set(SEAM_PACKAGES), found


def test_capture_is_the_bottom_of_the_seam():
    """``capture/`` is shared, so it may not depend on anything above it."""
    for forbidden in ("testing", "benchmark", "viewer"):
        assert_no_imports("capture", forbidden)


def test_testing_does_not_import_benchmark():
    assert_no_imports("testing", "benchmark")


def test_benchmark_does_not_import_testing():
    """The sibling rule, asserted from the empty side before it fills up.

    ``benchmark/`` is the Phase 3 landing zone. Asserting the rule now means the
    first scoring module that reaches for a receipt fails here rather than
    quietly welding the two harnesses together.
    """
    assert_no_imports("benchmark", "testing")


def test_viewer_testing_dependency_is_pinned():
    """The one remaining ``viewer -> testing`` edge, pinned so it cannot grow.

    ``viewer/browser.py`` and ``viewer/pipeline.py`` render check-receipt status,
    which means reading ``CheckReceipt`` files -- and the reader lives in
    ``testing/receipts.py`` per the approved layout. This is real boundary debt:
    ``benchmark -> viewer -> testing`` is an indirect cross-import of exactly the
    kind the seam forbids. It is recorded here rather than papered over with a
    function-body import, and the allowed set is frozen at one module so the next
    viewer feature cannot widen it unnoticed.
    """
    reached = {
        name.removeprefix("catalyst_data_sdk.testing.")
        for _, name in package_imports("viewer")
        if name.startswith("catalyst_data_sdk.testing")
    }
    assert reached == {"receipts"}, reached


def test_shim_package_is_the_only_path_back_into_the_old_layout():
    """Nothing in the new layout may import the deprecated ``testing.snapshots.*``.

    Otherwise removing the shims in 0.3.0 breaks the SDK itself, not just hosts.
    """
    for package in SEAM_PACKAGES + PRODUCTION_PACKAGES:
        offenders = [
            (path, name)
            for path, name in package_imports(package)
            if name.startswith("catalyst_data_sdk.testing.snapshots") and "testing/snapshots" not in path.as_posix()
        ]
        assert not offenders, offenders


def test_public_composition_interfaces():
    from catalyst_data_sdk.providers import DataProvider, ProviderDefinition
    from catalyst_data_sdk.sources import CatalystDataSource, DataSourceRegistry, SourcePolicy

    assert DataProvider.__module__ == "catalyst_data_sdk.providers.base"
    assert ProviderDefinition.__module__ == "catalyst_data_sdk.providers.base"
    assert CatalystDataSource.__module__ == "catalyst_data_sdk.sources.models"
    assert SourcePolicy.__module__ == "catalyst_data_sdk.sources.models"
    assert DataSourceRegistry.__module__ == "catalyst_data_sdk.sources.registry"


def test_source_contract_import_is_independent_of_provider_import_order():
    """A fresh consumer can import source policy before loading a provider."""
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-c",
            "from catalyst_data_sdk.sources.models import CatalystDataSource, SourcePolicy; "
            "from catalyst_data_sdk.providers import DataProvider",
        ],
        check=True,
        capture_output=True,
    )


@pytest.mark.parametrize(
    "order",
    [
        ("catalyst_data_sdk.testing.receipts", "catalyst_data_sdk.viewer.review"),
        ("catalyst_data_sdk.viewer.review", "catalyst_data_sdk.testing.receipts"),
        ("catalyst_data_sdk.viewer.browser", "catalyst_data_sdk.testing.receipts"),
        ("catalyst_data_sdk.testing.receipts", "catalyst_data_sdk.viewer.browser"),
    ],
)
def test_receipts_and_viewer_import_in_either_order(order):
    """The cycle ``receipts -> viewer.review -> ... -> receipts`` is gone.

    It existed because ``write_private`` was defined in the viewer while the
    viewer imported ``receipts``. Both orders are checked in a fresh interpreter,
    because an already-populated ``sys.modules`` hides a cycle.
    """
    import subprocess
    import sys

    subprocess.run(
        [sys.executable, "-c", "; ".join(f"import {module}" for module in order)],
        check=True,
        capture_output=True,
    )
