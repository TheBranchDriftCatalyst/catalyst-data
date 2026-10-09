"""The source-adapter registry. One entry per source; a second source is one more entry.

An adapter is a function `Mapping[str, LoadedSnapshot] -> IntakeBatch`. It parses verified
bytes and returns a proposal. It does not fetch, it does not open a database, and it decides
nothing: `application/intake.py` writes what it returns, through `execute()`.

THE REGISTRY IS CLOSED AND KEYED BY NAME, for the reason ADR-0012 §1 gives about layer
names — "a value outside the enum fails at construction" — and the reason ADR-0012 §3 gives
about the medallion `group` segment: "a declared segment is one line; a derived one is a
silent drift generator." So `spine intake <source>` resolves a key here and fails with the
available names, rather than importing a module path it was handed.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import MappingProxyType

from catalyst_spine.domain.intake import IntakeBatch, IntakeError
from catalyst_spine.infrastructure.intake import congress_legislators
from catalyst_spine.infrastructure.intake.snapshot import LoadedSnapshot, load

Adapter = Callable[[Mapping[str, LoadedSnapshot]], IntakeBatch]

#: Every source the spine can take in. ADR-0018's circle C0 has one so far.
ADAPTERS: Mapping[str, Adapter] = MappingProxyType(
    {
        congress_legislators.SOURCE_ID: congress_legislators.build,
    }
)


def adapter(source_id: str) -> Adapter:
    """Resolve one adapter by name, or fail naming the ones that exist."""
    try:
        return ADAPTERS[source_id]
    except KeyError:
        raise IntakeError(
            f"no intake adapter named {source_id!r}. Registered: {sorted(ADAPTERS)}."
        ) from None


__all__ = ["ADAPTERS", "Adapter", "LoadedSnapshot", "adapter", "load"]
