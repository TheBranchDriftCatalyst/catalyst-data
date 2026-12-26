"""The medallion layer vocabulary — ADR-0012.

A closed enum with no default, because the alternative is documented upstream:
`catalyst-data` carries 116 bare `"layer"` string literals with no enum and no
validation, defaults a missing layer to `"raw"` in two places (one inside a bare
`except Exception`), and has three live assets silently writing to a layer nobody
declared. A typo there produces a new top-level prefix in the bucket.

So: closed enum, missing layer is a hard error, `raw` is not a name.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final


class Layer(StrEnum):
    """The five layers. Closed — a value outside this set fails at construction.

    Assumptions accumulate exactly one class per step (ADR-0012 §1):

        stone  -> bronze : the record boundary and the field set
        bronze -> iron   : which records across responses are the same record
        iron   -> silver : the controlled vocabulary, and its version in force
        silver -> gold   : canonical institutional identity, and acceptance policy
    """

    STONE = "stone"
    BRONZE = "bronze"
    IRON = "iron"
    SILVER = "silver"
    GOLD = "gold"


#: Layers `congress-wtf` may write. GOLD is the spine's, reached only through the
#: typed command API — §12.3 forbids an external writer touching canonical tables.
WRITABLE: Final[frozenset[Layer]] = frozenset({Layer.STONE, Layer.BRONZE, Layer.IRON, Layer.SILVER})

#: Reserved but unspecified (ADR-0008). The name exists so the work cannot be
#: crammed into bronze or silver; using it before it is specified fails loudly.
RESERVED: Final[frozenset[Layer]] = frozenset({Layer.IRON})

#: Content-addressed rather than asset-addressed. Immutability is a property of the
#: KEY LAYOUT, never of a bucket setting — upstream asserts "MinIO versioning
#: preserves history" in two comments and never enables it.
CONTENT_ADDRESSED: Final[frozenset[Layer]] = frozenset({Layer.STONE})


class LayerError(ValueError):
    """Raised for an absent, unknown, or not-yet-specified layer."""


def require(value: str | Layer | None) -> Layer:
    """Resolve a layer, raising on anything ambiguous. **Never defaults.**

    The no-default rule is the single most important line in this module.
    """
    if value is None or value == "":
        raise LayerError(
            "A layer is required and has no default. ADR-0012: defaulting is how "
            "catalyst-data acquired an accidental 'raw' layer with three assets in it."
        )
    if isinstance(value, str) and value == "raw":
        raise LayerError(
            "'raw' is not a layer name. Upstream already uses it as the "
            "forgot-your-label bucket, so the name is semantically taken. Use 'stone'."
        )
    try:
        layer = Layer(value)
    except ValueError as exc:
        raise LayerError(
            f"Unknown layer {value!r}. Valid: {', '.join(m.value for m in Layer)}"
        ) from exc
    if layer in RESERVED:
        raise LayerError(
            f"Layer {layer.value!r} is reserved but not yet specified (ADR-0008). "
            "Resolve the reservation before writing to it."
        )
    if layer not in WRITABLE:
        raise LayerError(
            f"congress-wtf may not write {layer.value!r}. Gold is the spine's, "
            "reached only through the typed command API (SPEC §12.3)."
        )
    return layer


def medallion_key(
    *,
    layer: Layer | str,
    producer: str,
    group: str,
    asset: str,
    partition: str | None = None,
) -> str:
    """Build a four-segment artifact key for a DERIVED layer.

        {layer}/{producer}/{group}/{asset}[/{partition}]

    `group` is a REQUIRED, DECLARED argument. Upstream derives it as
    `asset_name.split("_")[0]`, which silently diverges from the declared
    `group_name` for two of three domains and has already propagated into two
    documents and the only test that encodes a medallion key. A declared segment is
    one argument; a derived one is a drift generator.

    Stone does not use this — it is content-addressed. See `ArtifactStore`.
    """
    resolved = require(layer)
    if resolved in CONTENT_ADDRESSED:
        raise LayerError(
            f"{resolved.value!r} is content-addressed and does not use the medallion "
            "key. Use ArtifactStore.put() / cas_key() instead (ADR-0012 §2)."
        )
    for name, part in (("producer", producer), ("group", group), ("asset", asset)):
        if not part:
            # Fail loud on an unresolvable component, naming the incident — the
            # discipline upstream's path_builder records a P0 for, where
            # `gold/default/media/...` vs `gold/media_ingest/media/...` produced
            # "zero entities for days".
            raise LayerError(
                f"Key component {name!r} is empty. Every component is required; a "
                "silently-wrong prefix reads as 'no data' rather than as an error."
            )
    key = f"{resolved.value}/{producer}/{group}/{asset}"
    return f"{key}/{partition}" if partition else key
