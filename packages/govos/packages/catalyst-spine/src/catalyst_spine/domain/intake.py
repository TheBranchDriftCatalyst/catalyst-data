"""Source intake — the value objects a pull proposes, and the rules that bound them.

ADR-0014's gate G5: **`congress-wtf` PROPOSES, the command API DECIDES.** This module is
the proposal's type. An adapter reads a retrieved snapshot and returns an `IntakeBatch`;
`application/intake.py` writes it through `execute()`. Nothing here touches a database, a
file or a clock, so every rule below is testable as a function.

THE ONE RULE THIS MODULE EXISTS TO ENFORCE
──────────────────────────────────────────

**Intake may only propose claims whose temporal form is `observed_on`.**

SPEC §6.1: a roster observation "can establish 'reported occupant as of this
observation.' It cannot establish the legal appointment date or the beginning of the
person's tenure." ADR-0014's gate G6 says the same in storage terms — intake enters as
`claim_kind = reported_observation`, never `institutional_event` — and its gate G9 forbids
any inference hop that promotes one to the other.

So `admissible_predicates()` is COMPUTED FROM THE PREDICATE REGISTRY, not written out:
a predicate is admissible at intake exactly when its `temporal_forms` is `{observed_on}`.
Today that is `REPORTED_OCCUPANT` and `REPORTED_MEMBER_OF`. A hand-written list would go
stale the moment a third observation predicate is registered, and ADR-0016 §1 records what
happens then — its hand-written placement-predicate list "has now been wrong twice".

The inverse matters more. `OCCUPIES` and `SERVES_ON` carry intervals and are therefore
NOT admissible here, whatever a source's `start` and `end` fields say. A source stating
term dates has stated them; promoting them to a tenure is a separate, evidenced decision
by a reviewer or a policy, and the dates stay available in the evidence record's excerpt
until someone makes it. That is the difference between withholding and granting, and
**absence may only ever withhold.**

WHAT IS DELIBERATELY NOT HERE
─────────────────────────────

No `assessment`, no `publication_mode`, no `review_decisions`. SPEC §5.4: "A submitter
cannot assign itself privileged acceptance by adding a field to its payload." An intake
batch produces `pending` claims and nothing else; a `publication_mode` field on these
types would be the payload field §5.4 names.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from catalyst_spine.domain.commands import payload_hash
from catalyst_spine.domain.enums import (
    ClaimKind,
    EntityType,
    LifecycleStatus,
    Predicate,
    ProductionMethod,
    SourceKind,
    TemporalKind,
)
from catalyst_spine.domain.identifiers import IdentifierError, Urn, mint
from catalyst_spine.domain.predicates import PREDICATES, ValueKind
from catalyst_spine.domain.temporal import Observation
from catalyst_spine.domain.validation import AssertionRef, predicate_cycles, unplaced_seats

#: The one `production_method` an automated structured pull may claim.
#:
#: SPEC §5.2's vocabulary has five members and only this one describes a deterministic
#: parse of structured data. `LLM_EXTRACTION` would be a lie about the mechanism,
#: `HUMAN_ENTRY` a lie about the actor (and SPEC §5.1: "A manual claim identifies its
#: operator and evidence type rather than pretending to be an official record" — the
#: inverse misuse is just as wrong), `RULE_DERIVATION` is for `domain/` derivations over
#: already-accepted claims, and `MODEL_INFERENCE` for a model's prediction.
#:
#: It carries NO trust implication. SPEC §5.2 is explicit that the four dimensions are
#: independent: "An LLM-extracted explicit statement can be institutionally publishable. A
#: human-entered unsupported claim may remain review-only."
INTAKE_PRODUCTION_METHOD = ProductionMethod.STRUCTURED_EXTRACTION

#: ADR-0014 G6, as a constant rather than a convention.
INTAKE_CLAIM_KIND = ClaimKind.REPORTED_OBSERVATION

#: 64 lowercase hex. Matches `evidence_records.content_sha256_is_lowercase_hex`.
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

#: Lowercase alphanumerics and single internal hyphens — `identifiers._SEGMENT`'s charset.
_NON_SLUG = re.compile(r"[^a-z0-9]+")


class IntakeError(ValueError):
    """A proposal that cannot be admitted. Raised at construction, never deferred.

    A subclass of `ValueError` to match `IdentifierError`, `TemporalError` and
    `FactIdentityError`. Raised rather than reported because these are STRUCTURAL
    violations of the intake contract — a predicate that cannot carry an observation, an
    entity type a predicate does not accept — and an adapter that produces one is broken,
    not looking at awkward data. Findings about the DATA are reported; see `Finding`.
    """


def admissible_predicates() -> frozenset[Predicate]:
    """The predicates intake may propose: exactly those whose only temporal form is
    `observed_on`.

    Derived from `PREDICATES` so a third observation predicate is covered the day it is
    registered, and so an interval-bearing predicate can never be admitted by someone
    editing a list. The registry already encodes the rule — `REPORTED_OCCUPANT` and
    `REPORTED_MEMBER_OF` are declared `_OBSERVATION_ONLY`, and their notes say why:
    "`OBSERVED_ON` only, enforced. This predicate cannot express an interval, which is
    what makes 'the page listed them on this date' unable to become 'they served from this
    date'."
    """
    only_observed = frozenset({TemporalKind.OBSERVED_ON})
    return frozenset(
        predicate
        for predicate, entry in PREDICATES.items()
        if entry.temporal_forms == only_observed and not entry.derived_only
    )


def slug(name: str) -> str:
    """A readable URN slug from a source's own name string.

    SPEC §3.1 permits readable segments for institutions and FORBIDS them for people;
    `identifiers.mint` enforces the person half, and nothing here works around it —
    `ProposedEntity` refuses a slug on a `PERSON`.

    MINTED ONCE, NEVER REGENERATED. SPEC §3.1: "Treat their readable segments as
    identifiers, not automatically regenerated slugs." That is why identity resolution
    goes through `external_identifiers` (see `ProposedEntity.key`) and not through this
    function: a committee that is renamed keeps its identifier, because the writer finds it
    by `thomas_id` and never recomputes a slug for a row that already exists.

    Raises rather than returning a placeholder for a name with no alphanumerics. A
    fabricated slug would mint an identifier that is immutable by design and meaningless
    by construction.
    """
    collapsed = _NON_SLUG.sub("-", name.strip().lower()).strip("-")
    if not collapsed:
        raise IntakeError(
            f"{name!r} yields no slug. Minting one anyway would create an immutable "
            f"identifier with no readable content; this is a finding about the source "
            f"record, not a value to invent."
        )
    return collapsed


@dataclass(frozen=True, slots=True)
class Finding:
    """Something true about the DATA that a human should see, carried not raised.

    ADR-0016 §1's contract, in this layer: "Violation outcome: store and mark unresolved,
    never refuse." SPEC §11.2 keeps unresolved items "inspectable" and unpublished, so a
    source record this adapter cannot map is reported alongside the records it could,
    rather than failing the whole pull.

    There is no `findings` table in the spine's schema — SPEC §12.3's batch receipt, which
    is where an intake finding belongs, is unbuilt. So these reach an operator through the
    CLI and no further, and that is a gap rather than a design.
    """

    kind: str
    detail: str
    #: The source's own locator for the record, so a reviewer can find it in the snapshot.
    locator: str

    def __post_init__(self) -> None:
        for name in ("kind", "detail", "locator"):
            if not str(getattr(self, name)).strip():
                raise IntakeError(f"a finding's {name} cannot be blank")


@dataclass(frozen=True, slots=True)
class SourceSnapshot:
    """One retrieved file, exactly as its manifest describes it. ADR-0008 §3.

    **`retrieved_at` IS REQUIRED AND HAS NO DEFAULT, and that is the single most
    load-bearing line in this module.** A `datetime.now()` fallback would let the spine
    stamp an observation date on data it did not observe today — the "verification
    timestamp from your own knowledge" failure. If the manifest does not record when the
    bytes were fetched, the bytes have no observation date and intake refuses them.

    `population_scope` and `window` are required for the same reason, and ADR-0008 §6
    states it: "A batch that cannot state its completeness is rejected at intake, not
    accepted as complete." They are deliberately free TEXT rather than a boolean, because
    "a boolean licenses 'missing ⇒ departed' as the default operating mode, which §12.3 and
    §6.2 both forbid" (ADR-0013 §2).

    `as_of` is the SOURCE's own statement about its currency and is usually absent — all
    four `congress-legislators` files record `as_of: null`, because the repository
    publishes none. `observed_on` is therefore normally our retrieval date; see that
    property for why that is a true statement rather than a convenient one.
    """

    source_key: str
    publisher: str
    name: str
    url: str
    local_path: str
    source_kind: SourceKind
    content_sha256: str
    retrieved_at: datetime
    record_count: int
    population_scope: str
    window: str
    as_of: date | None = None

    def __post_init__(self) -> None:
        for name in (
            "source_key",
            "publisher",
            "name",
            "url",
            "local_path",
            "population_scope",
            "window",
        ):
            if not str(getattr(self, name)).strip():
                raise IntakeError(f"snapshot {self.source_key!r}: {name} cannot be blank")
        if not _SHA256.match(self.content_sha256):
            raise IntakeError(
                f"snapshot {self.source_key!r}: content_sha256 "
                f"{self.content_sha256!r} is not 64 lowercase hex characters"
            )
        if self.retrieved_at.tzinfo is None:
            raise IntakeError(
                f"snapshot {self.source_key!r}: retrieved_at is naive. An observation date "
                f"without a zone is ambiguous by up to a day at the boundary, and the day "
                f"is what lands in `assertions.observed_on`."
            )
        if self.record_count < 0:
            raise IntakeError(f"snapshot {self.source_key!r}: record_count cannot be negative")

    @property
    def observed_on(self) -> Observation:
        """The date an assertion from this snapshot was observed on.

        The source's own `as_of` when it states one; otherwise **our retrieval date**.

        That fallback is the one date in this pipeline that does not come from the source,
        so it is worth being exact about what it claims. It claims that WE saw this content
        on this date — which is true, recorded in a committed manifest, and precisely what
        `REPORTED_MEMBER_OF` means ("was reported as a member of ... as of this
        observation"). It does NOT claim the roster was accurate on that date, that the
        person held the position on that date, or that anything began or ended then. The two
        dates stay separable in storage as SPEC §5.1 requires — `source_published_at` holds
        the source's `as_of`, `retrieved_at` holds ours — so a reader can always tell which
        one an observation rests on.

        The alternative, `temporal_kind = unknown`, would be LESS true: we do know when we
        looked, and discarding that would leave the claim ineligible for every temporal
        query while asserting nothing extra.
        """
        if self.as_of is not None:
            return Observation(observed_on=self.as_of)
        return Observation(observed_on=self.retrieved_at.date())


@dataclass(frozen=True, slots=True)
class EntityKey:
    """How a SOURCE identifies an entity: its own namespaced key.

    SPEC §3.1's `(source_system, namespace, value)`, minus the source system, which is
    constant across one batch. This is what identity resolution runs on — never a name.
    ADR-0018 §6: "use the circle's own key, never a name", and `congress-legislators`
    supplies one for every record in circle C0 (bioguide on 539 of 539 legislators,
    thomas_id on 49 of 49 committees).

    The URN is minted on FIRST SIGHT and found by this key on every subsequent pull, which
    is what makes re-ingest produce no new entity rows and what keeps a renamed
    organisation on one identifier (ADR-0005 §3: "a rename keeps one IRI").
    """

    entity_type: EntityType
    namespace: str
    value: str

    def __post_init__(self) -> None:
        for name in ("namespace", "value"):
            if not str(getattr(self, name)).strip():
                raise IntakeError(f"an entity key's {name} cannot be blank")


@dataclass(frozen=True, slots=True)
class ProposedExternalId:
    """One `external_identifiers` row.

    `identifies_entity` is DECLARED PER NAMESPACE by the adapter and never defaulted.
    SPEC §3.1: "Only enforce one-to-one mappings when the identifier actually identifies a
    single entity; source locators and process ordinals may identify records rather than
    people." Defaulting to `True` would let a record locator claim to identify a person;
    defaulting to `False` would silently drop the uniqueness guarantee that stops two
    people sharing a bioguide id.

    `cross_source_resolvable` is DECLARED PER NAMESPACE by the adapter and never defaulted
    either, and it answers the SECOND question SPEC §3.1 leaves open: not "does this key
    identify an entity?" but "does it identify the same entity NO MATTER WHICH SOURCE
    PUBLISHED IT?"

    The two questions are genuinely different, and conflating them cost a person URN.
    SPEC §3.1's identity triple is `(source_system, namespace, value)`, and
    `uq_external_identifiers_identifying` enforces exactly that triple — so two source
    systems may each own `('lis', 'S123')` pointing at DIFFERENT entities, and the
    source-scoped resolution lookup cannot see across them. A Senate adapter keyed on `lis`
    therefore did not find the `congress-legislators` row for the same senator, minted a
    SECOND person URN, and nothing objected: no constraint violation, no conflict row. Both
    URNs are immutable and both are hashed into `fact_id`s, so the split is unrecoverable
    without supersession.

    A `True` here narrows the triple to the PAIR `(namespace, value)` for that one
    namespace: resolution falls back to a cross-source lookup, and a genuine collision — two
    DIFFERENT entities claiming one key — becomes a LOUD unique-index violation instead of a
    silent duplicate. That is the whole trade: `True` converts a silent split into a refused
    write, and `False` keeps the old per-source behaviour exactly.

    So the failure modes are asymmetric and the default must be the withholding one.
    `True` on a namespace whose values are not globally unique MERGES TWO PEOPLE silently —
    the `catalyst-data` "John Smith" failure, arriving through an identifier instead of a
    name. `False` on a namespace that deserved `True` leaves the duplicate-URN bug in place
    for that namespace and nothing worse. There is no safe default, which is why there is no
    default: an adapter that has not thought about a namespace cannot construct this type.

    A cross-source-resolvable key MUST identify its entity. A source locator that identified
    a record rather than a person could not be resolvable across sources even in principle,
    and the `external_identifiers` CHECK `a_cross_source_key_identifies` says the same thing
    in the database.
    """

    namespace: str
    value: str
    identifies_entity: bool
    cross_source_resolvable: bool

    def __post_init__(self) -> None:
        for name in ("namespace", "value"):
            if not str(getattr(self, name)).strip():
                raise IntakeError(f"an external identifier's {name} cannot be blank")
        if self.cross_source_resolvable and not self.identifies_entity:
            raise IntakeError(
                f"{self.namespace}={self.value!r} is declared cross_source_resolvable but "
                f"not identifies_entity. A key that identifies a RECORD in one source "
                f"cannot identify the same ENTITY across sources — SPEC §3.1's 'source "
                f"locators and process ordinals may identify records rather than people'. "
                f"The narrower unique index covers `identifies_entity AND "
                f"cross_source_resolvable`, so this combination would also be a row no "
                f"index protects while claiming to be the strongest kind of key."
            )


@dataclass(frozen=True, slots=True)
class ProposedEntity:
    """An entity this batch needs to exist. Identity, not a claim.

    Creating an entity asserts nothing about it beyond "a source named this thing" — which
    is why `lifecycle_status` is a required argument with no default. ADR-0016 §2's
    precedent is the governing one: 24 referenced Seats stay `UNRESOLVED` "because the
    organic statute establishing each office was never retrieved", and an unresolved entity
    "is inspectable and is NOT published". A source that is not an establishing instrument
    mints `UNRESOLVED` entities, and the data is honest about it rather than invisible.
    """

    key: EntityKey
    canonical_name: str
    lifecycle_status: LifecycleStatus
    external_ids: tuple[ProposedExternalId, ...]
    #: `None` for a `PERSON` — the URN is an opaque UUID minted by infrastructure.
    slug: str | None = None

    #: The source record this entity's name and identifiers were read from.
    #:
    #: `None` only for the batch's own `source_system`, whose existence is established by
    #: the retrieval rather than by a record inside it.
    #:
    #: THE SPINE CANNOT LINK THE TWO. `entities` has no evidence column and there is no
    #: `entity_evidence` table — SPEC §3.1 treats an entity as IDENTITY and puts every
    #: claim in `assertions`, so `canonical_name` has nowhere to record its provenance.
    #: Carrying the record anyway means the evidence row still gets written and stays
    #: inspectable by `locator`; the missing foreign key is a schema gap, recorded here
    #: rather than papered over by dropping the provenance altogether.
    record: SourceRecord | None = None

    def __post_init__(self) -> None:
        if not self.canonical_name.strip():
            raise IntakeError(f"{self.key} has a blank canonical_name")
        if self.key.entity_type is EntityType.PERSON:
            if self.slug is not None:
                raise IntakeError(
                    f"{self.key} is a PERSON with slug {self.slug!r}. SPEC §3.1: 'For newly "
                    f"discovered people, use opaque generated IDs. Names, office titles, "
                    f"agency acronyms, URLs, and database-internal IDs are not canonical "
                    f"identity keys.' The bioguide id belongs in external_ids, which it is."
                )
        elif self.slug is None:
            raise IntakeError(
                f"{self.key} is a {self.key.entity_type.value} with no slug. Only a PERSON "
                f"gets an opaque identifier; everything else carries a readable one."
            )
        # The PAIR, not just the namespace. The namespace-only version was weaker than its
        # own error message — it admitted an entity resolved by `bioguide=X` that stored
        # only `bioguide=Y`, which is precisely the row a later pull cannot find. The pair
        # is also what makes `key_is_cross_source_resolvable` TOTAL: there is exactly one
        # declaration to read for the resolution key, so nothing has to be defaulted.
        identifying = {(e.namespace, e.value) for e in self.external_ids if e.identifies_entity}
        if (self.key.namespace, self.key.value) not in identifying:
            raise IntakeError(
                f"{self.key} is resolved by {self.key.namespace!r}={self.key.value!r}, "
                f"which is not among its identifying external ids "
                f"{sorted(f'{ns}={value}' for ns, value in identifying)}. The resolution "
                f"key must be stored, or a later pull cannot find this row and mints a "
                f"second identifier for the same thing."
            )

    @property
    def key_is_cross_source_resolvable(self) -> bool:
        """Whether this entity's RESOLUTION key may be looked up across source systems.

        Read off the declaration for the `(namespace, value)` pair the key resolves by —
        never inferred from the namespace alone, and never defaulted. `__post_init__`
        requires that pair to be among the identifying external ids, so this is total: there
        is always exactly one declaration, and a namespace an adapter has not classified
        cannot reach here because it cannot be constructed.

        `infrastructure` reads this to decide whether a missed source-scoped lookup gets a
        second, cross-source attempt. A property rather than a field so the two can never
        disagree: the stored row and the resolution decision come from the same declaration.
        """
        for external in self.external_ids:
            if (
                external.identifies_entity
                and external.namespace == self.key.namespace
                and external.value == self.key.value
            ):
                return external.cross_source_resolvable
        raise IntakeError(  # pragma: no cover - __post_init__ makes this unreachable
            f"{self.key} stores no identifying external id for its own resolution key"
        )

    def urn(self, *, scope: str) -> Urn:
        """The readable URN for a non-person entity. Raises for a `PERSON`, via `mint`."""
        if self.slug is None:  # pragma: no cover - __post_init__ makes this unreachable
            raise IntakeError(f"{self.key} has no slug to mint from")
        try:
            return mint(self.key.entity_type, scope, self.slug)
        except IdentifierError as exc:
            raise IntakeError(f"{self.key}: {exc}") from exc


@dataclass(frozen=True, slots=True)
class SourceRecord:
    """The one source record an observation rests on. SPEC §5.1's compact provenance.

    `source_version` is the digest of THIS RECORD's own subtree, not of the response that
    carried it — ADR-0008's design correction, and the reason unchanged records cost
    nothing on re-ingest: `uq_evidence_records_source_record_version` is
    `(dataset, source_system, source_record_id, source_version)`, so a record whose content
    has not changed finds its own row already present.

    `source_record_id` is LOGICAL, not positional. A membership row's id is
    `(committee code, bioguide)`, never its array index: ADR-0014 verified that 20 of 41
    row-level differences over a 49-day window were `rank` shifts "caused by other people's
    movements", and a positional id would have made every one of them a new record.
    """

    source_record_id: str
    source_version: str
    excerpt: str
    locator: Mapping[str, Any]

    def __post_init__(self) -> None:
        for name in ("source_record_id", "source_version", "excerpt"):
            if not str(getattr(self, name)).strip():
                raise IntakeError(f"a source record's {name} cannot be blank")
        if not _SHA256.match(self.source_version):
            raise IntakeError(
                f"source record {self.source_record_id!r}: source_version "
                f"{self.source_version!r} is not 64 lowercase hex characters"
            )


@dataclass(frozen=True, slots=True)
class ProposedObservation:
    """One `observed_on` claim, backed by exactly one source record.

    `qualifiers` is validated against the predicate registry and is usually EMPTY for this
    source. That is not laziness: qualifiers are part of fact identity (SPEC §7.2), so a
    qualifier the source did not state would corrupt the identity of every fact derived
    from the claim. `congress-legislators`' committee rows carry `title`, `party` and
    `rank`; none is representable as a registered qualifier of `REPORTED_MEMBER_OF`, and
    `rank` must not be one at all — ADR-0014 found "Ranking Member" appears zero times in
    the Clerk's own feed and is synthesised upstream from `rank == 1`.
    """

    subject: EntityKey
    predicate: Predicate
    object: EntityKey
    record: SourceRecord
    qualifiers: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        entry = PREDICATES.get(self.predicate)
        if entry is None:  # pragma: no cover - the registry test makes this unreachable
            raise IntakeError(f"{self.predicate} has no registry entry")
        if self.predicate not in admissible_predicates():
            raise IntakeError(
                f"{self.predicate.value} is not admissible at intake. Its temporal forms are "
                f"{sorted(k.value for k in entry.temporal_forms)}, and intake may only "
                f"propose claims whose ONLY form is {TemporalKind.OBSERVED_ON.value}. SPEC "
                f"§6.1: a roster observation 'cannot establish the legal appointment date or "
                f"the beginning of the person's tenure.' Admissible today: "
                f"{sorted(p.value for p in admissible_predicates())}."
            )
        if entry.value_kind is not ValueKind.ENTITY:
            raise IntakeError(
                f"{self.predicate.value} is literal-valued; this type carries an entity object"
            )
        if self.subject.entity_type not in entry.subject_types:
            raise IntakeError(
                f"{self.predicate.value} does not accept a {self.subject.entity_type.value} subject"
            )
        if self.object.entity_type not in entry.object_types:
            raise IntakeError(
                f"{self.predicate.value} does not accept a {self.object.entity_type.value} object"
            )
        unknown = sorted(set(self.qualifiers) - entry.allowed_qualifiers)
        if unknown:
            raise IntakeError(
                f"{self.predicate.value} does not allow qualifiers {unknown}. The registry "
                f"allows {sorted(entry.allowed_qualifiers)}. Qualifiers are part of fact "
                f"identity (SPEC §7.2), so an unregistered key would re-identify every fact "
                f"derived from this claim."
            )
        missing = sorted(entry.required_qualifiers - set(self.qualifiers))
        if missing:
            raise IntakeError(f"{self.predicate.value} requires qualifiers {missing}")


@dataclass(frozen=True, slots=True)
class IntakeBatch:
    """One pull, validated as a whole. The unit `application/intake.py` writes.

    Cross-record rules live here rather than on the individual types, because they are
    properties of the BATCH: an observation naming an entity the batch does not supply
    would be a dangling foreign key, and the placement and acyclicity rules ADR-0016 §1
    requires "at seed `validate` and at command intake" are properties of an assertion
    SET.
    """

    source_system: ProposedEntity
    snapshots: tuple[SourceSnapshot, ...]
    entities: tuple[ProposedEntity, ...]
    observations: tuple[ProposedObservation, ...]
    findings: tuple[Finding, ...] = ()

    def __post_init__(self) -> None:
        if self.source_system.key.entity_type is not EntityType.SOURCE_SYSTEM:
            raise IntakeError(
                f"source_system is a {self.source_system.key.entity_type.value}; "
                f"`evidence_records.source_system_id` has a foreign key to an entity and "
                f"SPEC §3.2 types that entity `source_system`"
            )
        if not self.snapshots:
            raise IntakeError(
                "a batch with no snapshot has no provenance. Every assertion must trace to "
                "a fetched source record; a batch that names no source cannot."
            )
        if any(e.key.entity_type is EntityType.SOURCE_SYSTEM for e in self.entities):
            raise IntakeError(
                "a SOURCE_SYSTEM entity appears in `entities`. It belongs in "
                "`source_system`, which is written first because every evidence row "
                "references it."
            )

        keys = {e.key for e in self.entities}
        if len(keys) != len(self.entities):
            duplicated = sorted(
                f"{k.entity_type.value}:{k.namespace}:{k.value}"
                for k in keys
                if sum(1 for e in self.entities if e.key == k) > 1
            )
            raise IntakeError(f"two proposals share one entity key: {duplicated}")

        dangling = sorted(
            f"{k.entity_type.value}:{k.namespace}:{k.value}"
            for observation in self.observations
            for k in (observation.subject, observation.object)
            if k not in keys
        )
        if dangling:
            raise IntakeError(
                f"{len(dangling)} observation endpoints name entities this batch does not "
                f"supply: {dangling[:5]}. `assertions` has real foreign keys to `entities` "
                f"(SPEC §5.2: 'JSONB is not a substitute for referential integrity'), so "
                f"this would be a refused write rather than a partial import."
            )

        versions = {(s.source_key, s.content_sha256) for s in self.snapshots}
        if len(versions) != len(self.snapshots):
            raise IntakeError("two snapshots share one (source_key, content_sha256)")

        # One `source_record_id`, one record — forces the records() view to be total.
        self.records()

    def records(self) -> dict[str, SourceRecord]:
        """Every source record this batch cites, by `source_record_id`.

        ONE EVIDENCE ROW PER SOURCE RECORD, however many proposals cite it. A legislator's
        roster row backs both the Person it mints and the membership claim it supports, and
        `evidence_records` is unique on `(dataset, source_system, source_record_id,
        source_version)` — so two differing records under one id could not both be stored,
        and storing one of them would silently drop the other's version.

        Raises rather than picking a winner. ADR-0008 §2's reject list has the precedent:
        upstream's first-seen-wins dedupe "silently discards the later observation", and a
        correction adding a recorded vote hashed identically to the row it corrected.
        """
        found: dict[str, SourceRecord] = {}
        for record in self._cited_records():
            existing = found.get(record.source_record_id)
            if existing is None:
                found[record.source_record_id] = record
                continue
            if existing != record:
                raise IntakeError(
                    f"source_record_id {record.source_record_id!r} is cited twice with "
                    f"DIFFERENT content (versions {existing.source_version[:12]} and "
                    f"{record.source_version[:12]}). `evidence_records` is unique on the "
                    f"(record, version) pair, so one of the two would be silently dropped."
                )
        return found

    def _cited_records(self) -> Iterable[SourceRecord]:
        for entity in self.entities:
            if entity.record is not None:
                yield entity.record
        for observation in self.observations:
            yield observation.record

    @property
    def batch_digest(self) -> str:
        """The content identity of this pull's INPUTS — every snapshot's digest, ordered.

        SPEC §12.3: "Batch idempotency is based on stable source/snapshot/partition/
        binding/interpretation identity and canonical payload — **not a newly generated
        Dagster retry run ID**." This is that identity, and it is what the command envelope
        derives its `command_id` from, so re-running over unchanged bytes replays the
        original receipt instead of writing anything.
        """
        return payload_hash(
            {
                "id_kind": "intake_batch/1",
                "source_system": self.source_system.key.value,
                "snapshots": sorted([s.source_key, s.content_sha256] for s in self.snapshots),
            }
        )

    def structural_findings(self) -> tuple[Finding, ...]:
        """ADR-0016 §1's two intake checks, run over this batch's assertion set.

        Both REPORT rather than raise — `domain/validation.py` has a test pinning that
        contract, and ADR-0016 §1 states the reason: refusing the write would trade honest
        gaps for zero data.

        Neither check can fire for a batch of `REPORTED_MEMBER_OF` claims, and they are run
        anyway. A check wired in only once something can trip it is a check nobody notices
        is missing: the first adapter that proposes a `REPORTED_OCCUPANT` introduces Seats,
        and `unplaced_seats` has to be already in the path at that point rather than
        remembered. `tests/test_intake.py` feeds both a batch that DOES trip them, so the
        wiring is known to work rather than assumed.
        """
        refs = tuple(
            AssertionRef(
                subject_id=self._reference(o.subject),
                predicate=o.predicate,
                object_id=self._reference(o.object),
                qualifiers=dict(o.qualifiers),
            )
            for o in self.observations
        )
        types = {self._reference(e.key): e.key.entity_type for e in self.entities}
        found = [
            Finding(
                kind="unplaced_seat",
                detail=(
                    f"Seat referenced by {', '.join(seat.referenced_by)} with neither a "
                    f"SEAT_OF nor an IN_SCOPE (ADR-0016 §1)"
                ),
                locator=seat.seat_id,
            )
            for seat in unplaced_seats(refs, types)
        ]
        found.extend(
            Finding(
                kind="predicate_cycle",
                detail=(
                    f"{cycle.predicate.value} is acyclic but this batch closes a cycle in "
                    f"partition {cycle.partition}: {' -> '.join(cycle.path)}"
                ),
                locator=cycle.members[0] if cycle.members else cycle.path[0],
            )
            for cycle in predicate_cycles(refs)
        )
        return tuple(found)

    @staticmethod
    def _reference(key: EntityKey) -> str:
        """A batch-local stand-in for an entity id, for the pure structural checks.

        The real URNs are not known until infrastructure resolves or mints them, and these
        two rules only care about which references are the SAME reference. Deliberately not
        a URN: a string that looked like one could be mistaken for a resolved identifier.
        """
        return f"{key.entity_type.value}/{key.namespace}/{key.value}"


def sorted_entities(entities: Sequence[ProposedEntity]) -> tuple[ProposedEntity, ...]:
    """Entities in a deterministic order, so two runs write rows in the same sequence.

    Not cosmetic: a `uuid4()` Person URN is allocated in iteration order, so an unordered
    pass makes a fresh database's identifiers depend on dict ordering. The URNs are opaque
    either way, but a reproducible seed is worth more than the alternative is worth saving.
    """
    return tuple(
        sorted(entities, key=lambda e: (e.key.entity_type.value, e.key.namespace, e.key.value))
    )
