"""The layer vocabulary is closed and never defaults — ADR-0012 §1.

Every assertion here corresponds to a failure that actually happened upstream in
`catalyst-data`, which is why they are tests and not comments:

    no default for a missing layer   defaulting to "raw" in two places (one inside a
                                     bare `except Exception`) created an accidental
                                     fifth layer with three live assets in it
    "raw" is not a name              upstream burned it as the forgot-your-label
                                     bucket, so the name is semantically taken
    iron is rejected                 reserved by ADR-0008 and not yet specified; the
                                     name exists so the work cannot be crammed into
                                     bronze or silver
    gold is refused to this package  gold is PostgreSQL rows behind the spine's typed
                                     command API (SPEC §12.3), not an artifact prefix
    stone refuses medallion_key      stone is content-addressed; its immutability is a
                                     property of the KEY LAYOUT, not a bucket setting
    every key component is required  upstream's `gold/default/media/...` versus
                                     `gold/media_ingest/media/...` produced "zero
                                     entities for days" — a silently-wrong prefix
                                     reads as "no data" rather than as an error

ADR-0012's consequences section notes upstream has ZERO tests on its path layer, which
is why four of its documents disagree with the code. This file is the countermeasure.
"""

from __future__ import annotations

import pytest

from congress_wtf.layers import (
    CONTENT_ADDRESSED,
    RESERVED,
    WRITABLE,
    Layer,
    LayerError,
    medallion_key,
    require,
)

# ── the enum is closed ────────────────────────────────────────────────────────


def test_layer_is_exactly_the_five_names() -> None:
    """Closed, in a fixed order. A sixth member is a conversation, not a commit."""
    assert [m.value for m in Layer] == ["stone", "bronze", "iron", "silver", "gold"]


def test_layer_rejects_a_value_outside_the_set() -> None:
    with pytest.raises(ValueError):
        Layer("platinum")


def test_layer_is_a_str_enum_so_keys_interpolate_as_their_names() -> None:
    """`f"{Layer.STONE}"` must be "stone", not "Layer.STONE".

    Not pedantry: the enum's whole job is to build storage keys, and a StrEnum that
    stringified to its repr would silently produce `Layer.BRONZE/congress_wtf/...`
    prefixes — the exact class of silently-wrong prefix ADR-0012 §3 is about.
    """
    assert f"{Layer.STONE}" == "stone"
    assert Layer.BRONZE == "bronze"


def test_the_ownership_sets_say_what_the_adr_says() -> None:
    assert frozenset({Layer.STONE, Layer.BRONZE, Layer.IRON, Layer.SILVER}) == WRITABLE
    assert frozenset({Layer.IRON}) == RESERVED
    assert frozenset({Layer.STONE}) == CONTENT_ADDRESSED
    assert Layer.GOLD not in WRITABLE


# ── require() never defaults ──────────────────────────────────────────────────


def test_require_none_raises() -> None:
    """The single most important line in the module. A missing layer is an error."""
    with pytest.raises(LayerError) as exc:
        require(None)
    assert "no default" in str(exc.value)


def test_require_empty_string_raises() -> None:

    with pytest.raises(LayerError) as exc:
        require("")
    assert "no default" in str(exc.value)


def test_require_raw_raises_and_explains_the_forgot_your_label_bucket() -> None:
    """`raw` is rejected for a reason beyond redundancy, and the message must say so.

    Upstream already uses `raw/` as the destination for assets that lost their layer
    metadata. Adopting the name would collide semantically with "this asset has no
    label", so the error names that rather than just saying "unknown layer".
    """

    with pytest.raises(LayerError) as exc:
        require("raw")
    message = str(exc.value)
    assert "'raw' is not a layer name" in message
    assert "forgot-your-label" in message
    assert "stone" in message, "the error must name the replacement, not just the refusal"


def test_require_iron_raises_because_it_is_reserved() -> None:
    """ADR-0008 reserved iron without specifying it. Using it early fails loudly."""

    with pytest.raises(LayerError) as exc:
        require("iron")
    message = str(exc.value)
    assert "reserved" in message
    assert "ADR-0008" in message


def test_require_gold_raises_because_congress_wtf_may_not_write_it() -> None:
    """The silver -> gold transition crosses the command boundary (SPEC §12.3)."""

    with pytest.raises(LayerError) as exc:
        require("gold")
    message = str(exc.value)
    assert "may not write" in message
    assert "command API" in message


def test_require_unknown_layer_lists_the_valid_ones() -> None:

    with pytest.raises(LayerError) as exc:
        require("platinum")
    assert "Unknown layer" in str(exc.value)
    assert "stone" in str(exc.value)


@pytest.mark.parametrize("value", ["stone", "bronze", "silver"])
def test_require_accepts_the_writable_non_reserved_layers(value: str) -> None:

    assert require(value) is Layer(value)


def test_require_accepts_an_enum_member_not_only_a_string() -> None:

    assert require(Layer.BRONZE) is Layer.BRONZE


# ── medallion_key — derived layers only ───────────────────────────────────────


def test_medallion_key_refuses_stone_because_stone_is_content_addressed() -> None:
    """Two addressing schemes, and stone is not on this one (ADR-0012 §2).

    Stone is keyed by WHAT THE BYTES ARE, so a recompute cannot overwrite it. Letting
    it through medallion_key would give it an asset-addressed, rewritable key and
    quietly destroy the only property the stone layer has.
    """
    with pytest.raises(LayerError) as exc:
        medallion_key(
            layer=Layer.STONE, producer="congress_wtf", group="bills", asset="bill_records"
        )
    message = str(exc.value)
    assert "content-addressed" in message
    assert "ArtifactStore" in message, "the error must point at the right API"


def test_medallion_key_builds_the_four_segment_key() -> None:
    assert (
        medallion_key(
            layer=Layer.BRONZE, producer="congress_wtf", group="bills", asset="bill_records"
        )
        == "bronze/congress_wtf/bills/bill_records"
    )


def test_medallion_key_appends_the_partition_when_given() -> None:
    assert (
        medallion_key(
            layer=Layer.BRONZE,
            producer="congress_wtf",
            group="bills",
            asset="bill_records",
            partition="119-hr-1234",
        )
        == "bronze/congress_wtf/bills/bill_records/119-hr-1234"
    )


@pytest.mark.parametrize("missing", ["producer", "group", "asset"])
def test_medallion_key_refuses_an_empty_component(missing: str) -> None:
    """Fail loud on an unresolvable component, naming the incident.

    ADR-0012 §3 adopts upstream's discipline here because their `path_builder.py`
    records a P0 for exactly this: `gold/default/media/...` versus
    `gold/media_ingest/media/...` produced "zero entities for days", because a
    silently-wrong prefix reads as an empty result rather than as a failure.
    """
    kwargs = {"producer": "congress_wtf", "group": "bills", "asset": "bill_records"}
    kwargs[missing] = ""

    with pytest.raises(LayerError) as exc:
        medallion_key(layer=Layer.BRONZE, **kwargs)  # type: ignore[arg-type]
    message = str(exc.value)
    assert missing in message
    assert "required" in message


def test_medallion_key_still_refuses_a_reserved_or_unwritable_layer() -> None:
    """The key builder resolves through require(), so it inherits every refusal."""
    for bad in ("iron", "gold", "raw", ""):
        with pytest.raises(LayerError):
            medallion_key(layer=bad, producer="congress_wtf", group="bills", asset="bill_records")
