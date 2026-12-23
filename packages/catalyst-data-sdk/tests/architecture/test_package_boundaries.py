"""Production abstractions must remain usable without snapshot/testing imports."""

import ast
from pathlib import Path

import catalyst_data_sdk
import pytest


# TODO: this can be enforced via import lint i think we should use that and remove this....
@pytest.mark.parametrize("package", ["assets", "providers", "sources", "pipelines", "prompts"])
# TODO use improt-lint to check this and enforce it more appropriately
def test_production_packages_do_not_import_testing(package):
    root = Path(catalyst_data_sdk.__file__).parent / package
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            imports = []
            if isinstance(node, ast.ImportFrom):
                imports = [node.module or ""]
            elif isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            assert all(not name.startswith("catalyst_data_sdk.testing") for name in imports), path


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
