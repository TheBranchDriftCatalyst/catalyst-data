"""Identifiers: immutable, non-dereferenceable, and never derived from a name.

ADR-0005 settled the URN shape. These tests hold the two rules that cannot be
recovered later if they lapse: a Person identifier minted from a name is permanent,
and a persisted URL is an identifier again the moment anything reads it back.
"""

from __future__ import annotations

import uuid

import pytest
from hypothesis import given
from hypothesis import strategies as st

from catalyst_spine.domain.enums import EntityType
from catalyst_spine.domain.identifiers import (
    NID,
    PREFIX,
    PROJECT,
    VIEW_PREFIX,
    IdentifierError,
    Urn,
    derive_url,
    mint,
    mint_person,
    parse,
    view_id,
)

_SEGMENTS = st.from_regex(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z", fullmatch=True).filter(
    lambda s: len(s) <= 60
)
_NON_PERSON = [t for t in EntityType if t is not EntityType.PERSON]


# ──────────────────────────────────────────────────────────────────────────────
# The shape
# ──────────────────────────────────────────────────────────────────────────────


def test_the_decided_example_renders_exactly() -> None:
    """ADR-0005's worked example, pinned byte-for-byte.

    The spec itself wobbles on segment order — §3.1 gives `<type>:<scope>:<slug>`
    while §9.3's receipt uses `<dataset>:<type>:<name>` — so the ADR picked a shape
    deliberately. This test is what makes that pick load-bearing rather than a
    preference, because the identifiers are immutable once anything unreproducible
    depends on them.
    """
    urn = mint(EntityType.SEAT, "us-federal", "attorney-general")
    assert str(urn) == "urn:catalyst:gov-os:seat:us-federal:attorney-general"


def test_one_nid_with_hierarchy_inside() -> None:
    """ADR-0005: `urn:catalyst:gov-os:` over `urn:catalyst-gov:`.

    One NID with hierarchy inside is how URN namespaces are meant to work
    (`urn:ietf:rfc:2648`, not `urn:ietf-rfc:`), it mirrors the `db.catalyst.io` /
    `net.catalyst.io` convention already in the homelab, and it scales to further
    catalyst projects without minting a fresh unregistered NID each time.

    `PREFIX` is asserted against a LITERAL rather than against
    `f"urn:{NID}:{PROJECT}:"`, which is how it was first written. That form
    re-derives the expected value from the same two constants the module builds
    `PREFIX` from, so it reads as a check on the shape while mostly checking that an
    f-string is an f-string. The literal is strictly stronger — it pins the
    separator, the ordering and both segments at once — and these identifiers are
    immutable the moment the database holds a decision that cannot be reproduced
    from the seed (ADR-0005), so the literal is the thing that actually matters.
    """
    assert PREFIX == "urn:catalyst:gov-os:"
    assert NID == "catalyst"
    assert PROJECT == "gov-os"


@given(st.sampled_from(_NON_PERSON), _SEGMENTS, _SEGMENTS)
def test_round_trip(entity_type: EntityType, scope: str, slug: str) -> None:
    urn = mint(entity_type, scope, slug)
    assert parse(str(urn)) == urn


def test_the_type_segment_is_closed() -> None:
    """An identifier cannot name a type the system has no table for.

    Tied to `EntityType` rather than being free text, so a typo is a parse error at
    the boundary instead of a row nothing can join to.
    """
    with pytest.raises(IdentifierError, match="not an entity type"):
        parse("urn:catalyst:gov-os:deparment:us-federal:state")


@pytest.mark.parametrize(
    "bad",
    [
        "urn:catalyst:gov-os:seat:us-federal",
        "urn:catalyst:gov-os:seat:us-federal:a:b",
        "urn:catalyst:gov-os:seat",
    ],
    ids=["too-few", "too-many", "type-only"],
)
def test_the_segment_count_is_exact(bad: str) -> None:
    with pytest.raises(IdentifierError, match="segments"):
        parse(bad)


@pytest.mark.parametrize(
    "bad", ["Attorney-General", "attorney general", "attorney_general", "a--b", "-a", "a-"]
)
def test_slugs_are_lowercase_hyphenated(bad: str) -> None:
    """Narrow on purpose: the charset excludes `:`, so the six-segment form can never
    be ambiguous. An ambiguous slug would only surface on a parse of real data.
    """
    with pytest.raises(IdentifierError, match="valid segment"):
        Urn(EntityType.SEAT, "us-federal", bad)


def test_parsing_does_not_normalise() -> None:
    """SPEC §3.1: "Treat their readable segments as identifiers, not automatically
    regenerated slugs."

    Case-folding or trimming on parse would make two spellings of one identifier
    silently unify — the same failure as merging namesakes, one layer down.
    """
    with pytest.raises(IdentifierError):
        parse("urn:catalyst:gov-os:seat:US-FEDERAL:attorney-general")
    with pytest.raises(IdentifierError):
        parse(" urn:catalyst:gov-os:seat:us-federal:attorney-general")


# ──────────────────────────────────────────────────────────────────────────────
# Rule 1 — a Person identifier is never derived from a name
# ──────────────────────────────────────────────────────────────────────────────


def test_a_person_urn_cannot_be_minted_from_a_slug() -> None:
    """SPEC §3.1: "Names, office titles, agency acronyms, URLs, and database-internal
    IDs are not canonical identity keys... Namesakes never merge solely on name
    similarity."

    `catalyst-data` is the worked example: its entity resolution merged on
    `exact_name` ALONE with no threshold, so two people named "John Smith" merged
    unconditionally. A readable person slug is a name-derived key whatever it is
    called, and it is immutable once published — so the refusal belongs at the only
    point where it is still cheap.
    """
    with pytest.raises(IdentifierError, match="never minted from a readable slug"):
        mint(EntityType.PERSON, "us-federal", "merrick-garland")


@given(st.sampled_from(_NON_PERSON), _SEGMENTS, _SEGMENTS)
def test_every_other_type_mints_readably(entity_type: EntityType, scope: str, slug: str) -> None:
    """The refusal is specific to Person. If it caught everything, the seed's
    human-readable identifiers — which SPEC §3.1 explicitly wants — would be
    impossible, and this test would be the only thing noticing.
    """
    assert mint(entity_type, scope, slug).entity_type is entity_type


@given(st.uuids())
def test_an_opaque_person_id_reports_itself_as_opaque(value: uuid.UUID) -> None:
    """`is_opaque` is the honest signal that an identifier carries no human meaning,
    so nothing downstream tries to read one as a name.
    """
    urn = mint_person(value)
    assert urn.entity_type is EntityType.PERSON
    assert urn.is_opaque
    assert parse(str(urn)) == urn


def test_a_readable_identifier_does_not_claim_to_be_opaque() -> None:
    assert not mint(EntityType.SEAT, "us-federal", "attorney-general").is_opaque


def test_mint_person_takes_its_uuid_rather_than_generating_one() -> None:
    """Determinism, and the "no I/O in domain/" contract.

    A function that consults an entropy source is not testable as a function, and the
    import-linter contract keeping `domain/` pure is only cheap to maintain if nothing
    in here wants a clock or a random source.
    """
    value = uuid.UUID("00000000-0000-4000-8000-000000000001")
    assert mint_person(value) == mint_person(value)
    assert str(mint_person(value)).endswith(str(value))


# ──────────────────────────────────────────────────────────────────────────────
# Rule 2 — a derived URL can never become an identifier
# ──────────────────────────────────────────────────────────────────────────────


def test_urls_are_derived_at_render_time() -> None:
    urn = mint(EntityType.SEAT, "us-federal", "attorney-general")
    assert derive_url(urn, "https://example.test") == (
        "https://example.test/id/seat/us-federal/attorney-general"
    )
    assert derive_url(urn, "https://example.test/") == (
        "https://example.test/id/seat/us-federal/attorney-general"
    )


def test_no_base_means_no_url() -> None:
    """ADR-0005: the base is "absent by default — so P0 needs no public deployment,
    and an unset base means there is no URL and the UI renders the URN."
    """
    urn = mint(EntityType.SEAT, "us-federal", "attorney-general")
    assert derive_url(urn, None) is None
    assert derive_url(urn, "") is None


@given(st.sampled_from(_NON_PERSON), _SEGMENTS, _SEGMENTS)
def test_a_derived_url_cannot_round_trip_back_as_an_identifier(
    entity_type: EntityType, scope: str, slug: str
) -> None:
    """**The guard that makes "never persist a derived URL" testable.**

    ADR-0005's hard rule cannot be enforced at the write site alone — someone will
    store one. What CAN be enforced is that reading it back fails loudly, so a
    persisted URL surfaces as an error rather than quietly becoming an identifier,
    which is the moment the domain commitment returns.
    """
    url = derive_url(mint(entity_type, scope, slug), "https://example.test")
    assert url is not None
    with pytest.raises(IdentifierError, match="is a URL, not an identifier"):
        parse(url)


@pytest.mark.parametrize(
    "locator",
    [
        "https://catalyst.io/id/seat/us-federal/attorney-general",
        "http://example.test/id/seat",
        "//example.test/id/seat",
        "www.example.test/id/seat",
        "ftp://example.test/x",
    ],
)
def test_anything_locator_shaped_is_refused(locator: str) -> None:
    """Including `catalyst.io` specifically, which is the tempting one.

    It appears ~94 times in `talos-homelab` — but as Kubernetes API groups
    (`db.catalyst.io`, `net.catalyst.io`), a naming convention implying no ownership.
    Minting identifiers under it would claim someone else's namespace, and that is the
    reason these are URNs at all.
    """
    with pytest.raises(IdentifierError, match="URL"):
        parse(locator)


# ──────────────────────────────────────────────────────────────────────────────
# View IDs — SPEC §3.4
# ──────────────────────────────────────────────────────────────────────────────


def test_view_ids_live_in_their_own_namespace() -> None:
    assert view_id("independent-agencies") == "view.independent-agencies"


@given(_SEGMENTS)
def test_a_view_id_never_parses_as_an_entity(name: str) -> None:
    """SPEC §3.4: display IDs "must not collide with entity IDs".

    "A view group such as 'independent agencies' is not a fourth constitutional
    branch." ADR-0011 makes this concrete: two of the eight named views report zero
    published entities and a deferred count, and a view ID that could be read as an
    entity ID would let that empty grouping render as an institution.
    """
    with pytest.raises(IdentifierError, match="view display ID"):
        parse(view_id(name))


@given(st.sampled_from(_NON_PERSON), _SEGMENTS, _SEGMENTS)
def test_an_entity_id_is_never_view_shaped(entity_type: EntityType, scope: str, slug: str) -> None:
    assert not str(mint(entity_type, scope, slug)).startswith(VIEW_PREFIX)


# ──────────────────────────────────────────────────────────────────────────────
# The scope segment is an OPEN vocabulary, and must stay open
# ──────────────────────────────────────────────────────────────────────────────

#: Jurisdiction levels the project intends to reach (ADR-0018's circles C0-C6), spelled under the
#: existing segment charset. None of these required a code change when this test was written.
OPEN_JURISDICTIONS: tuple[str, ...] = (
    "us-federal",
    "us-state-ca",
    "us-county-ca-alameda",
    "us-city-ca-oakland",
    "us-school-district-ca-oakland-unified",
)


@pytest.mark.parametrize("scope", OPEN_JURISDICTIONS)
def test_a_new_jurisdiction_needs_no_code_change(scope: str) -> None:
    """ADDING a jurisdiction must stay free, forever.

    ADR-0018 §2 originally called the jurisdiction vocabulary irreversible and C0-blocking. It is
    neither, and the correction turns on a distinction worth pinning in a test rather than in prose:

        ADDING   a value  -> nothing already published changes. Free.
        CHANGING a value  -> rewrites identifiers others already hold. Expensive.

    The scope segment is deliberately validated against **no closed vocabulary** — only the segment
    charset — so there is no enum to extend and no migration to write. This test exists so that
    someone who later reaches for a `JurisdictionScope` enum, reasonably enough, discovers that
    doing so would CLOSE a vocabulary the project needs open as it "discovers more things", and has
    to argue with a failing test rather than with a comment.
    """
    urn = mint(EntityType.SEAT, scope, "some-office")
    assert parse(str(urn)) == urn, f"{scope} did not round-trip"
    assert urn.scope == scope


def test_the_scope_segment_is_not_tied_to_a_closed_vocabulary() -> None:
    """The property, stated directly rather than inferred from the examples above.

    A jurisdiction nobody has thought of yet must mint. Asserted with a deliberately invented scope
    so the test cannot pass merely because someone added today's five to an allowlist.
    """
    invented = "us-tribal-nation-some-future-thing"
    urn = mint(EntityType.SEAT, invented, "an-office")
    assert parse(str(urn)).scope == invented


def test_the_charset_still_refuses_what_would_make_a_urn_ambiguous() -> None:
    """Open is not unvalidated — the CONTROL for the two tests above.

    Without this they would pass against a scope segment that accepted anything, which would be a
    worse defect than a closed vocabulary: a scope containing `:` makes the six-segment form
    ambiguous, and uppercase or underscores would let one jurisdiction have several spellings, which
    is the drift the convention in `gov_os-f8v.1` exists to prevent.
    """
    for bad in ("us-state:ca", "US-FEDERAL", "us_state_ca", "us--state", "us-state-"):
        with pytest.raises(IdentifierError):
            mint(EntityType.SEAT, bad, "x")
