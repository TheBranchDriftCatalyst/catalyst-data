"""Identifiers — ADR-0005's URN decision, and the rules that keep it immutable.

    urn:catalyst:gov-os:<type>:<scope>:<slug>
    urn:catalyst:gov-os:seat:us-federal:attorney-general

A URN rather than a dereferenceable `https` IRI because an IRI bakes a domain into
every identifier permanently and there is no domain to commit to. `catalyst.io`
appears ~94 times in the homelab, but as **Kubernetes API groups** (`db.catalyst.io`,
`net.catalyst.io`) — a naming convention implying no ownership. Minting
`https://catalyst.io/…` identifiers would claim someone else's namespace. A URN
commits to nothing, cannot 404, and no registrar or DNS failure can invalidate it.

Recorded honestly: **`catalyst` is not an IANA-registered NID.** RFC 8141 namespaces
go through a registration process and this one has not. Common in practice, breaks
nothing technically, formally improper.

TWO RULES THIS MODULE ENFORCES RATHER THAN DOCUMENTS:

1. **A Person URN is never minted from a name.** SPEC §3.1: "For newly discovered
   people, use opaque generated IDs. Names, office titles, agency acronyms, URLs,
   and database-internal IDs are not canonical identity keys... Namesakes never
   merge solely on name similarity." `mint()` refuses `EntityType.PERSON` outright;
   `mint_person()` takes a UUID and nothing else. The research precedent is specific:
   `catalyst-data`'s entity resolution merged on `exact_name` ALONE with no
   threshold, so two people named "John Smith" merged unconditionally.

2. **A derived URL cannot round-trip back as an identifier.** `parse()` rejects
   anything that looks like a URL, so a stored URL fails loudly on read instead of
   silently becoming an identifier — which is the moment the domain commitment
   returns. ADR-0005's hard rule is "never persist a derived URL"; this is the half
   of it a test can hold.

This module is pure. `mint_person` takes its UUID as an argument rather than calling
`uuid4()`, because a function that consults a random source is not testable as a
function — and the import-linter contract that keeps `domain/` free of I/O is only
cheap to maintain if nothing in here wants a clock or an entropy source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID

from catalyst_spine.domain.enums import EntityType

#: RFC 8141 namespace identifier. Unregistered — see the module docstring.
NID = "catalyst"

#: The project segment. `gov-os` rather than `spine` because these identify
#: INSTITUTIONAL ENTITIES, which belong to the project rather than to one deployable:
#: `congress-wtf` references them without minting any.
PROJECT = "gov-os"

PREFIX = f"urn:{NID}:{PROJECT}:"

#: SPEC §3.4: "Namespace display IDs as `view.*`; they must not collide with entity
#: IDs." A view group such as "independent agencies" is a display decision, not a
#: fourth constitutional branch, and an identifier that could be either would make
#: that distinction unenforceable.
VIEW_PREFIX = "view."

#: Lowercase alphanumerics and single internal hyphens. The charset is chosen so a
#: slug CANNOT contain `:` — a slug that could would make the six-segment form
#: ambiguous, and the ambiguity would only surface on a parse of real data.
_SEGMENT = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

#: Anything a reader could mistake for a locator. Checked before the prefix check so
#: the error names the actual problem.
_URL_LIKE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://|^//|^www\.", re.ASCII)


class IdentifierError(ValueError):
    """An invalid identifier. Raised at construction or parse, never deferred."""


@dataclass(frozen=True, slots=True, order=True)
class Urn:
    """A parsed identifier. Immutable, and immutable after publication in the
    stronger sense too.

    ADR-0005 located the real boundary on when the namespace locks — not
    "publication", which was too absolute, but: *does the database contain decisions
    that cannot be reproduced from the seed?* While everything is re-derivable,
    changing the namespace is `regenerate the seed → make reset-hard → re-seed`,
    which replaces a reproducible artifact instead of mutating append-only records.
    It stops being cheap once the database holds manually entered occupants, accepted
    ingestion batches, or human review decisions.
    """

    entity_type: EntityType
    scope: str
    slug: str

    def __post_init__(self) -> None:
        for name, value in (("scope", self.scope), ("slug", self.slug)):
            if not _SEGMENT.match(value):
                raise IdentifierError(
                    f"{name} {value!r} is not a valid segment. Lowercase alphanumerics "
                    f"and single internal hyphens only — a segment containing ':' would "
                    f"make the six-segment form ambiguous."
                )

    def __str__(self) -> str:
        return f"{PREFIX}{self.entity_type.value}:{self.scope}:{self.slug}"

    @property
    def is_opaque(self) -> bool:
        """Whether the slug is a generated UUID rather than a readable name.

        True for Persons minted by `mint_person`, and the honest signal that this
        identifier carries no human meaning — so nothing should try to read one.
        """
        try:
            UUID(self.slug)
        except ValueError:
            return False
        return True


def parse(text: str) -> Urn:
    """Parse an identifier. Strict: no normalisation, no case folding, no repair.

    SPEC §3.1: "Treat their readable segments as identifiers, not automatically
    regenerated slugs." Normalising on parse would mean two spellings of one
    identifier silently unify — which is the same failure as merging namesakes, one
    layer down.
    """
    if _URL_LIKE.match(text):
        raise IdentifierError(
            f"{text!r} is a URL, not an identifier. ADR-0005's hard rule is that a "
            f"derived URL is NEVER persisted: the moment one is stored it is an "
            f"identifier again and the domain commitment returns. URLs are derived at "
            f"render time by `derive_url` and read back by nothing."
        )
    if text.startswith(VIEW_PREFIX):
        raise IdentifierError(
            f"{text!r} is a view display ID, not an entity identifier. SPEC §3.4 keeps "
            f"them in separate namespaces so a display grouping cannot be mistaken for "
            f"an institution."
        )
    if not text.startswith(PREFIX):
        raise IdentifierError(f"{text!r} does not start with {PREFIX!r}")

    rest = text[len(PREFIX) :]
    parts = rest.split(":")
    if len(parts) != 3:
        raise IdentifierError(
            f"{text!r} has {len(parts)} segments after the prefix, expected 3 "
            f"(<type>:<scope>:<slug>)"
        )
    type_segment, scope, slug = parts
    try:
        entity_type = EntityType(type_segment)
    except ValueError:
        raise IdentifierError(
            f"{type_segment!r} is not an entity type. The type segment is CLOSED and "
            f"tied to EntityType, so an identifier cannot name a type the system has no "
            f"table for: {[t.value for t in EntityType]}"
        ) from None
    return Urn(entity_type, scope, slug)


def mint(entity_type: EntityType, scope: str, slug: str) -> Urn:
    """Mint a readable identifier.

    Refuses `PERSON`. SPEC §3.1 excludes names from being identity keys, and
    `catalyst-data` is the worked example of what happens otherwise: its entity
    resolution merged on `exact_name` with no threshold, so two people named "John
    Smith" merged unconditionally. A readable person slug is a name-derived key
    whatever it is called, and once published it is immutable — so this is enforced
    at the only point where it is still cheap.
    """
    if entity_type is EntityType.PERSON:
        raise IdentifierError(
            "A Person identifier is never minted from a readable slug. SPEC §3.1: "
            "'For newly discovered people, use opaque generated IDs. Names... are not "
            "canonical identity keys.' Use mint_person(uuid). If you are importing a "
            "person the sources identify by a stable external key (a bioguide ID, say), "
            "that key belongs in external_identifiers, not in the URN."
        )
    return Urn(entity_type, scope, slug)


def mint_person(uuid: UUID, *, scope: str = "us-federal") -> Urn:
    """Mint an opaque Person identifier from a UUID supplied by the caller.

    The UUID is a parameter so this stays a pure function. Infrastructure calls
    `uuid4()`; the domain does not consult an entropy source, which is what keeps the
    "no I/O in domain/" contract honest and the property tests deterministic.

    `scope` is admittedly the weakest part of the shape: a person exists independent
    of any office, so a JURISDICTION is a slightly odd thing to scope them by. It
    reads as "identified in the context of this map" rather than "belongs to this
    jurisdiction", and keeping the six-segment form uniform across every entity type
    is worth that much awkwardness.
    """
    return Urn(EntityType.PERSON, scope, str(uuid))


def view_id(name: str) -> str:
    """A display-grouping identifier, in its own namespace. SPEC §3.4.

    "A view group such as 'independent agencies' is not a fourth constitutional
    branch. An organization appearing in multiple views remains one canonical
    organization."
    """
    if not _SEGMENT.match(name):
        raise IdentifierError(f"view name {name!r} is not a valid segment")
    return f"{VIEW_PREFIX}{name}"


def derive_url(urn: Urn, base: str | None) -> str | None:
    """Resolve a URN to a URL at RENDER time. Never stored.

        urn:catalyst:gov-os:seat:us-federal:attorney-general
          → {base}/id/seat/us-federal/attorney-general

    `base` is runtime configuration and ABSENT BY DEFAULT, so P0 needs no public
    deployment and an unset base means there is no URL — the UI renders the URN.
    Changing the host changes every URL and no identifier.

    The subtle case ADR-0005 calls out is RDF export: if it emits derived https IRIs
    as `@id`, consumers treat THOSE as identity. So the export keeps the URN as
    canonical `@id` and offers the https form as `rdfs:seeAlso` — a link, not an
    identity. The SHACL identity shape patterns on `urn:`, never on a host.
    """
    if not base:
        return None
    return f"{base.rstrip('/')}/id/{urn.entity_type.value}/{urn.scope}/{urn.slug}"
