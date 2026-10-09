"""Make "this suite is offline" a GATE rather than a convention.

`tests/test_fetch.py` stays off the network by injecting `httpx.MockTransport`, which
works and is the right design — but it is a property of how each test is *written*, not
of the suite. One test constructed with `fetch.build_client()` instead would reach the
real internet, pass, and be slow and flaky rather than wrong; and a fixture-backed suite
that quietly started making live calls is exactly the "green signal for work that did not
happen" failure this package keeps running into.

So every socket connection from a `congress-wtf` test raises. Scoped to this directory
deliberately: the spine's suite has `integration`-marked tests that connect to real
PostgreSQL and Neo4j containers on purpose, and a repo-wide version of this would break
them.

`socket.socket.connect` and `connect_ex` are patched rather than `socket.socket.__init__`,
because creating a socket object is harmless and several libraries do it while probing
capabilities. Making a CONNECTION is the thing that must not happen.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from typing import Any

import pytest


class NetworkAccessInTestSuite(RuntimeError):
    """Raised instead of connecting. Names the fix, because a bare OSError would not."""


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    def _refuse(self: socket.socket, address: Any) -> None:
        raise NetworkAccessInTestSuite(
            f"a congress-wtf test tried to connect to {address!r}. This suite is offline "
            f"by construction: serve the response through `httpx.MockTransport` and commit "
            f"the bytes under tests/fixtures/ with an entry in PROVENANCE.md. If a live "
            f"call is genuinely the thing under test, it does not belong in the default "
            f"suite — mark it `integration`."
        )

    monkeypatch.setattr(socket.socket, "connect", _refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", _refuse)
    yield
