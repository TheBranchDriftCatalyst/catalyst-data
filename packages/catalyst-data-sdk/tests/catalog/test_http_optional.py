"""The HTTP transport must import and construct without the optional 'http' extra.

These tests deliberately avoid ``importlib.reload``: reloading mutates the live
module ``__dict__`` in place, so already-bound methods start raising a *new*
``CatalogUnavailable`` class that callers' ``pytest.raises`` no longer matches.
The no-httpx environment is exercised in a child interpreter instead.
"""

import ast
import subprocess
import sys
from pathlib import Path

import pytest
from catalyst_data_sdk.catalog import http as http_module

# Installs a finder that makes `import httpx` fail exactly as an absent install would.
_BLOCK_HTTPX = """
import sys


class Blocker:
    def find_spec(self, name, path=None, target=None):
        if name == "httpx" or name.startswith("httpx."):
            raise ModuleNotFoundError("No module named 'httpx'", name="httpx")
        return None


sys.meta_path.insert(0, Blocker())
for name in [n for n in sys.modules if n == "httpx" or n.startswith("httpx.")]:
    del sys.modules[name]
"""


def _run_without_httpx(body: str) -> subprocess.CompletedProcess:
    """Execute `body` in a child interpreter where httpx cannot be imported."""
    return subprocess.run(
        [sys.executable, "-c", _BLOCK_HTTPX + body],
        check=True,
        capture_output=True,
        text=True,
    )


def test_httpx_is_not_imported_at_module_scope():
    """A top-level `import httpx` would break every consumer lacking the extra."""
    tree = ast.parse(Path(http_module.__file__).read_text())
    for node in tree.body:
        if isinstance(node, ast.Import):
            assert all(alias.name != "httpx" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module != "httpx"


def test_module_imports_without_the_http_extra():
    result = _run_without_httpx("from catalyst_data_sdk.catalog.http import HttpCatalog\nprint('imported')\n")
    assert result.stdout.strip() == "imported"


def test_supplied_client_needs_no_httpx():
    result = _run_without_httpx(
        "from catalyst_data_sdk.catalog.http import HttpCatalog\n"
        "catalog = HttpCatalog('https://catalog.test/', 'pub', 'token', client=object())\n"
        "print(catalog.url, catalog.publisher_id)\n"
    )
    assert result.stdout.strip() == "https://catalog.test pub"


def test_missing_httpx_raises_actionable_error():
    result = _run_without_httpx(
        "from catalyst_data_sdk.catalog.http import HttpCatalog\n"
        "try:\n"
        "    HttpCatalog('https://catalog.test/', 'pub', 'token')\n"
        "except ImportError as error:\n"
        "    print(error)\n"
        "else:\n"
        "    raise AssertionError('expected ImportError')\n"
    )
    message = result.stdout.strip()
    assert "httpx" in message
    assert "catalyst-data-sdk[http]" in message


def test_url_is_validated_before_httpx_is_needed():
    """Transport validation must not depend on the optional dependency."""
    with pytest.raises(ValueError, match="HTTPS or local loopback"):
        http_module.HttpCatalog("http://catalog.test/", "pub", "token")


def test_default_client_is_constructed_when_httpx_is_available():
    httpx = pytest.importorskip("httpx")
    catalog = http_module.HttpCatalog("https://catalog.test/", "pub", "token")
    try:
        assert isinstance(catalog.client, httpx.Client)
    finally:
        catalog.close()
