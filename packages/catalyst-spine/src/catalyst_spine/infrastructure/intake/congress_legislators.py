"""`unitedstates/congress-legislators` → committee-membership observations.

The first source. Three files, one claim shape, nothing inferred:

    committees-current.yaml            49 parent committees   -> Organization entities
    legislators-current.yaml           539 current members    -> Person entities
    committee-membership-current.yaml  1,340 rows under the
                                       49 parent codes        -> REPORTED_MEMBER_OF

Every organisation name is the source's `name` string verbatim. Every membership row is one
source record. The only date in the output is the snapshot's observation date. See
`docs/design/ingestion-first-source.md` for the field-by-field mapping and the reasoning.

THE THREE THINGS THIS ADAPTER REFUSES TO DO
───────────────────────────────────────────

1. **It does not turn `terms[].start`/`end` into a tenure.** The file states dated terms —
   2,787 of them — and `OCCUPIES` / `SERVES_ON` would carry them. Neither is admissible at
   intake (`domain/intake.admissible_predicates`), and `SERVES_ON`'s registry entry
   independently requires `CONGRESSIONAL_RECORD` or `OFFICIAL_PUBLICATION` evidence, which a
   community-maintained dataset is not. The dates are retained in the evidence excerpt and
   promoted by nobody.

2. **It does not map `terms[].type` to a chamber.** `rep` and `sen` are documented in the
   publisher's README as "representative/delegate" and "senator", but the file never names
   the House or the Senate, and minting those two organisations from a two-letter code is an
   inference this source does not support. Committee membership needs no such mapping: the
   committee's own `name` is in the file.

3. **It does not read `title`, `party` or `rank` into a claim.** `REPORTED_MEMBER_OF`'s
   registered qualifiers are `scope`, `authority_ref` and `condition`; none of the three
   fits, and qualifiers are part of fact identity (SPEC §7.2). `rank` is excluded from the
   record version as well — ADR-0014 established it is "a SOURCE LOCATOR, not a fact", so
   it lands in `evidence_records.locator`, which is the column for exactly that.

WHAT IS DEFERRED, NAMED SO IT IS NOT MISTAKEN FOR COVERAGE
──────────────────────────────────────────────────────────

The 181 subcommittees. Their `thomas_id` is a two-digit LOCAL suffix, so joining them
requires reconstructing `parent code + suffix` — one added assumption, which ADR-0008 §2
says belongs to a named layer step rather than to an adapter's convenience. They also need
`COMPONENT_OF`, whose `scope` qualifier is required and which the registry marks acyclic.
Two of the 230 rosters (`SSCM39`, `SSJU27`) are EMPTY LISTS rather than absent keys, and
ADR-0014 requires those render `unknown` — a distinction worth building deliberately rather
than inheriting.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any, Final

import yaml

from catalyst_spine.domain.commands import canonical_payload
from catalyst_spine.domain.enums import EntityType, LifecycleStatus, Predicate
from catalyst_spine.domain.intake import (
    EntityKey,
    Finding,
    IntakeBatch,
    IntakeError,
    ProposedEntity,
    ProposedExternalId,
    ProposedObservation,
    SourceRecord,
    slug,
    sorted_entities,
)
from catalyst_spine.infrastructure.intake.snapshot import LoadedSnapshot

#: This adapter's name in the registry and in `evidence_records.locator`.
SOURCE_ID: Final = "congress-legislators"

#: The `source_key`s the sidecar must declare. Named, not discovered: an adapter that read
#: whatever files happened to be present would silently produce a smaller batch when one was
#: missing, and a smaller batch is indistinguishable from a smaller government.
COMMITTEES_KEY: Final = "congress-committees-current"
MEMBERSHIP_KEY: Final = "congress-committee-membership-current"
LEGISLATORS_KEY: Final = "congress-legislators-current"
REQUIRED_SNAPSHOTS: Final = (COMMITTEES_KEY, MEMBERSHIP_KEY, LEGISLATORS_KEY)

#: The source system's own identity. `congress-legislators` is a repository slug, which is
#: what the manifest's `url` resolves to and what the publisher calls itself.
SOURCE_SYSTEM_SLUG: Final = "congress-legislators"
SOURCE_SYSTEM_NAME: Final = "unitedstates/congress-legislators"

#: The namespace a committee is resolved by. `thomas_id` is on 49 of 49 parent committees
#: and is the join key the membership file's own top-level keys are built from.
COMMITTEE_NAMESPACE: Final = "thomas_id"

#: The namespace a person is resolved by. ADR-0018 §6: bioguide is on 539 of 539 current
#: legislators, so circle C0 needs no name matching at all — and SPEC §3.1 forbids it.
PERSON_NAMESPACE: Final = "bioguide"

#: A parent committee's `thomas_id` is four characters; a subcommittee's is a two-digit
#: local suffix. Verified across the retrieved snapshot: 49 of 49 parents are length 4.
_PARENT_CODE_LENGTH: Final = 4

#: Whether each `legislators-current.yaml` identifier namespace identifies the PERSON.
#:
#: DECLARED, never defaulted, and an unknown namespace is a finding rather than a guess.
#: SPEC §3.1: "Only enforce one-to-one mappings when the identifier actually identifies a
#: single entity; source locators and process ordinals may identify records rather than
#: people." The partial unique index on `external_identifiers` applies to the `True` rows
#: only, so a wrong answer here either lets two people share a key or drops the guarantee
#: that stops them.
#:
#: `fec` is the one `False`, and it is `False` for a substantive reason rather than for
#: safety: an FEC committee id identifies a CAMPAIGN COMMITTEE, not a candidate. It is the
#: only list-valued namespace in the file (537 of 539 records carry one, several carry two),
#: which is the shape a one-to-one person key cannot have.
IDENTIFIES_ENTITY: Final[Mapping[str, bool]] = {
    "bioguide": True,
    "thomas": True,
    "lis": True,
    "govtrack": True,
    "icpsr": True,
    "opensecrets": True,
    "votesmart": True,
    "cspan": True,
    "wikidata": True,
    "wikipedia": True,
    "ballotpedia": True,
    "house_history": True,
    "maplight": True,
    "pictorial": True,
    "google_entity_id": True,
    "fec": False,
}

#: Whether value-equality in each namespace implies PERSON-identity ACROSS SOURCE SYSTEMS.
#:
#: DECLARED, never defaulted, and a namespace missing from EITHER this map or
#: `IDENTIFIES_ENTITY` is a finding rather than a guess. Two different questions, and
#: conflating them cost a person URN: `identifies_entity` says this key names a person
#: rather than a row, and SPEC §3.1's triple `(source_system, namespace, value)` then keeps
#: each source's answer to itself. A `True` HERE narrows that triple to the pair
#: `(namespace, value)` — resolution falls back to a cross-source lookup, and two different
#: entities claiming one key become a LOUD unique violation on
#: `uq_external_identifiers_cross_source`.
#:
#: THE FAILURE MODES ARE ASYMMETRIC, SO THE DEFAULT IS THE WITHHOLDING ONE. A wrong `True`
#: MERGES TWO PEOPLE silently — `catalyst-data`'s two "John Smith"s, arriving through an
#: identifier instead of a name — and both URNs are immutable and already hashed into
#: `fact_id`s by the time anyone notices. A wrong `False` leaves the duplicate-URN bug in
#: place for that one namespace and costs nothing else. So the bar for `True` is: the id is
#: assigned by a government body with authority over the office, it is permanent and never
#: reassigned, it is one-to-one with a PERSON, and a second publisher using this namespace
#: string can only mean the same issuer's id space.
#:
#: Measured against the retrieved snapshot (counts below are over the committed 17-record
#: fixture; the full file holds 539):
#:
#: - `bioguide` — TRUE. Assigned by Congress's own Biographical Directory, 17 of 17 here and
#:   539 of 539 in the full file, never reassigned, and the join key congress.gov, the House
#:   Clerk and GPO all publish. Two sources agreeing on a bioguide id are naming one person.
#:
#: - `lis` — TRUE. The Senate's own Legislative Information System member id (`S287`),
#:   assigned by the Senate and published in its roll-call XML. Senators only — 8 of 17 here
#:   — which is coverage, not ambiguity. **This is the namespace the reported bug is about:**
#:   a Senate adapter keyed on `lis` could not see this adapter's row for the same senator.
#:
#: - `thomas` — FALSE. Government-assigned (Library of Congress) and person-scoped, but the
#:   issuing system was RETIRED and ids are no longer minted: 3 of 17 current members in the
#:   fixture already carry none, and congress.gov replaced it with bioguide. So any second
#:   source keyed on it would be a derivative copy of this one rather than an independent
#:   authority — the capability buys nothing — and the namespace string is one suffix away
#:   from this adapter's own `thomas_id`, which is a COMMITTEE code space.
#:
#: - `govtrack` — FALSE. GovTrack.us's internal row number (`300027`). SPEC §3.1 names
#:   "database-internal IDs" as not canonical identity keys, and a third party may renumber
#:   its own rows without telling anyone.
#:
#: - `icpsr` — FALSE. An academic consortium's number (ICPSR/Voteview), scoped to roll-call
#:   analysis rather than to the person's office, and not government-assigned.
#:
#: - `wikipedia`, `ballotpedia` — FALSE, emphatically. **Their values are PERSON NAMES**
#:   (`John Cornyn`), which SPEC §3.1 excludes from identity keys outright and which page
#:   renames change. Cross-source resolution on these would be name matching with extra
#:   steps — the exact `catalyst-data` failure.
#:
#: - `wikidata` — FALSE. A stable-looking `Q`-number, but community-curated: editors MERGE
#:   AND SPLIT items, so value-equality can change meaning after the fact, and a merge
#:   upstream would merge two of our people.
#:
#: - `house_history`, `pictorial` — FALSE. Both government-issued (House Historian; GPO's
#:   Pictorial Directory) and both withheld, because the retrieved data does not establish
#:   that either is permanent and never reassigned — `house_history` is on 11 of 17 and the
#:   Pictorial Directory is published per Congress. Government-assigned is necessary, not
#:   sufficient, and "unsure" resolves to `False`.
#:
#: - `opensecrets`, `votesmart`, `cspan`, `maplight`, `google_entity_id` — FALSE. Third-party
#:   or vendor keys; no issuer with authority over the office, nothing establishing
#:   permanence.
#:
#: - `fec` — FALSE, and necessarily so: it is `identifies_entity=False` above (an FEC id
#:   identifies a CAMPAIGN COMMITTEE, not a candidate), and
#:   `ck_external_identifiers_a_cross_source_key_identifies` makes `True` here unstorable.
CROSS_SOURCE_RESOLVABLE: Final[Mapping[str, bool]] = {
    "bioguide": True,
    "lis": True,
    "thomas": False,
    "govtrack": False,
    "icpsr": False,
    "opensecrets": False,
    "votesmart": False,
    "cspan": False,
    "wikidata": False,
    "wikipedia": False,
    "ballotpedia": False,
    "house_history": False,
    "maplight": False,
    "pictorial": False,
    "google_entity_id": False,
    "fec": False,
}

#: Fields excluded from a committee record's version digest.
#:
#: `subcommittees` because this adapter reads none of it, and because 31 of 49 committees
#: carry one — so including it would churn every parent committee's record version on an
#: edit to a body that is out of scope.
_COMMITTEE_VERSION_EXCLUDES: Final = frozenset({"subcommittees"})

#: Fields excluded from a membership record's version digest.
#:
#: `rank` only, and ADR-0014 supplies the whole argument: it is "an int ordering within
#: party" assigned by the upstream scraper, "a per-party counter in rough seniority order
#: that ignores party", and it "is never published". Measured over a real 49-day window,
#: 20 of 41 row-level differences were `rank` shifts caused by OTHER people's movements.
#: Digesting it would mint a new evidence row for each of those — a record version that
#: changed while nothing the spine stores about that member did.
_MEMBERSHIP_VERSION_EXCLUDES: Final = frozenset({"rank"})


def build(snapshots: Mapping[str, LoadedSnapshot]) -> IntakeBatch:
    """Parse one verified snapshot directory into a proposal. Pure given its input.

    Raises on a structurally impossible snapshot (a missing file, a top-level shape that is
    not what the source publishes). Reports a `Finding` for a record it cannot map —
    ADR-0016 §1's report-not-refuse contract, which exists so one unmappable row does not
    cost the other 1,339.
    """
    missing = [key for key in REQUIRED_SNAPSHOTS if key not in snapshots]
    if missing:
        raise IntakeError(
            f"snapshot directory does not declare {missing}. This adapter needs all three "
            f"files: committees for the organisations, legislators for the people, "
            f"membership for the claims. A partial read would propose a roster smaller than "
            f"the one published, which is the 'missing means departed' error one layer up."
        )

    committees = _committees(snapshots[COMMITTEES_KEY])
    legislators = _legislators(snapshots[LEGISLATORS_KEY])

    findings: list[Finding] = []
    entities: list[ProposedEntity] = []
    observations: list[ProposedObservation] = []

    organisation_by_code: dict[str, EntityKey] = {}
    for code, (position, record) in sorted(committees.items()):
        try:
            organisation = _organisation(code, record, position)
        except IntakeError as exc:
            findings.append(
                Finding(kind="unmappable_committee", detail=str(exc), locator=f"committee:{code}")
            )
            continue
        organisation_by_code[code] = organisation.key
        entities.append(organisation)

    rosters = _membership(snapshots[MEMBERSHIP_KEY])
    person_keys: dict[str, EntityKey] = {}
    for code in sorted(rosters):
        if len(code) != _PARENT_CODE_LENGTH:
            continue  # a subcommittee roster; see the module docstring
        organisation_key = organisation_by_code.get(code)
        if organisation_key is None:
            findings.append(
                Finding(
                    kind="roster_without_committee",
                    detail=(
                        f"the membership file has a roster for {code!r}, which "
                        f"committees-current.yaml does not declare. The roster is NOT "
                        f"ingested: an organisation minted from a bare code would carry no "
                        f"name the source stated."
                    ),
                    locator=f"membership:{code}",
                )
            )
            continue

        for position, row in enumerate(rosters[code]):
            bioguide = str(row.get(PERSON_NAMESPACE, "")).strip()
            if not bioguide:
                findings.append(
                    Finding(
                        kind="member_without_bioguide",
                        detail=(
                            "a membership row carries no bioguide id. SPEC §3.1 forbids "
                            "resolving a person by name, so this row cannot be ingested."
                        ),
                        locator=f"membership:{code}[{position}]",
                    )
                )
                continue

            if bioguide not in person_keys:
                person, finding = _person(bioguide, legislators.get(bioguide), row, code, position)
                if finding is not None:
                    findings.append(finding)
                if person is None:
                    continue
                person_keys[bioguide] = person.key
                entities.append(person)

            observations.append(
                ProposedObservation(
                    subject=person_keys[bioguide],
                    predicate=Predicate.REPORTED_MEMBER_OF,
                    object=organisation_key,
                    record=_membership_record(code, position, row),
                    # Empty, and the module docstring says why. The source states no scope,
                    # no authority reference and no condition; a qualifier it did not state
                    # would re-identify every fact derived from this claim (SPEC §7.2).
                    qualifiers={},
                )
            )

    source_system = ProposedEntity(
        key=EntityKey(
            entity_type=EntityType.SOURCE_SYSTEM,
            namespace="repository",
            value=SOURCE_SYSTEM_NAME,
        ),
        canonical_name=SOURCE_SYSTEM_NAME,
        # A source system's lifecycle records whether the SOURCE exists, and the retrieval
        # that produced these bytes establishes that it did. Nothing derives institutional
        # standing from it: a `source_system` is not an organ of government, and SPEC §12.2
        # is explicit that "a Dagster data asset is not a government entity".
        lifecycle_status=LifecycleStatus.ACTIVE,
        external_ids=(
            ProposedExternalId(
                namespace="repository",
                value=SOURCE_SYSTEM_NAME,
                identifies_entity=True,
                # NOT cross-source resolvable. The value is a GitHub `owner/name` path,
                # which a transfer or a rename reassigns to someone else — the opposite of
                # the permanence the capability requires. Nothing is lost: a source system's
                # URN is minted from its own slug deterministically, so it is found by id.
                cross_source_resolvable=False,
            ),
        ),
        slug=SOURCE_SYSTEM_SLUG,
    )

    batch = IntakeBatch(
        source_system=source_system,
        snapshots=tuple(snapshots[key].snapshot for key in REQUIRED_SNAPSHOTS),
        entities=sorted_entities(entities),
        observations=tuple(observations),
        findings=tuple(findings),
    )
    return IntakeBatch(
        source_system=batch.source_system,
        snapshots=batch.snapshots,
        entities=batch.entities,
        observations=batch.observations,
        findings=batch.findings + batch.structural_findings(),
    )


# ──────────────────────────────────────────────────────────────────────────────
# Parsing — each function refuses a shape the source does not publish
# ──────────────────────────────────────────────────────────────────────────────


def _load(loaded: LoadedSnapshot) -> Any:
    """`yaml.safe_load`, never `yaml.load`.

    `safe_load` cannot construct arbitrary Python objects, so a tampered snapshot is a
    parse error rather than code execution. The digest check in `snapshot.py` runs first and
    would already have failed, but a loader that is only safe because something upstream
    verified is one refactor from being unsafe.
    """
    return yaml.safe_load(loaded.content.decode("utf-8"))


def _committees(loaded: LoadedSnapshot) -> dict[str, tuple[int, dict[str, Any]]]:
    """The 49 parent committees, by `thomas_id`, each with its document position.

    The position is kept because the evidence row's `locator` carries an RFC 6901 JSON
    Pointer and a pointer into a sequence is an index. The pointer is provenance; the KEY is
    `thomas_id`, so a reordered file changes locators and no identities.
    """
    document = _load(loaded)
    if not isinstance(document, list):
        raise IntakeError(
            f"{loaded.path}: committees-current.yaml is a YAML SEQUENCE of committees; this "
            f"snapshot's top level is {type(document).__name__}"
        )
    committees: dict[str, tuple[int, dict[str, Any]]] = {}
    for index, record in enumerate(document):
        if not isinstance(record, Mapping):
            raise IntakeError(f"{loaded.path}: committees[{index}] is not a mapping")
        code = str(record.get(COMMITTEE_NAMESPACE, "")).strip()
        if not code:
            raise IntakeError(f"{loaded.path}: committees[{index}] has no {COMMITTEE_NAMESPACE}")
        if code in committees:
            raise IntakeError(f"{loaded.path}: {COMMITTEE_NAMESPACE} {code!r} appears twice")
        committees[code] = (index, dict(record))
    return committees


def _membership(loaded: LoadedSnapshot) -> dict[str, list[Mapping[str, Any]]]:
    """The rosters, by committee code. A MAPPING at the top level, unlike the other files."""
    document = _load(loaded)
    if not isinstance(document, Mapping):
        raise IntakeError(
            f"{loaded.path}: committee-membership-current.yaml is a YAML MAPPING of code -> "
            f"members; this snapshot's top level is {type(document).__name__}"
        )
    rosters: dict[str, list[Mapping[str, Any]]] = {}
    for code, rows in document.items():
        if not isinstance(rows, list):
            raise IntakeError(f"{loaded.path}: roster {code!r} is not a list")
        for position, row in enumerate(rows):
            if not isinstance(row, Mapping):
                raise IntakeError(f"{loaded.path}: {code}[{position}] is not a mapping")
        rosters[str(code)] = [dict(row) for row in rows]
    return rosters


def _legislators(loaded: LoadedSnapshot) -> dict[str, tuple[int, Mapping[str, Any]]]:
    """The current legislators, by bioguide id, each with its document position."""
    document = _load(loaded)
    if not isinstance(document, list):
        raise IntakeError(
            f"{loaded.path}: legislators-current.yaml is a YAML SEQUENCE of legislators; this "
            f"snapshot's top level is {type(document).__name__}"
        )
    legislators: dict[str, tuple[int, Mapping[str, Any]]] = {}
    for index, record in enumerate(document):
        if not isinstance(record, Mapping):
            raise IntakeError(f"{loaded.path}: legislators[{index}] is not a mapping")
        identifiers = record.get("id")
        if not isinstance(identifiers, Mapping):
            raise IntakeError(f"{loaded.path}: legislators[{index}] has no `id` mapping")
        bioguide = str(identifiers.get(PERSON_NAMESPACE, "")).strip()
        if not bioguide:
            raise IntakeError(
                f"{loaded.path}: legislators[{index}] has no {PERSON_NAMESPACE} id. It is on "
                f"539 of 539 records in the retrieved snapshot and is the only universal key; "
                f"a record without one cannot be resolved without matching on a name, which "
                f"SPEC §3.1 forbids."
            )
        legislators[bioguide] = (index, dict(record))
    return legislators


# ──────────────────────────────────────────────────────────────────────────────
# Mapping
# ──────────────────────────────────────────────────────────────────────────────


def _organisation(code: str, record: Mapping[str, Any], position: int) -> ProposedEntity:
    """One parent committee as an `UNRESOLVED` Organization.

    `UNRESOLVED`, not `ACTIVE`, and this is the load-bearing choice in the whole adapter.
    `LifecycleStatus` answers "whether the institution itself exists, independent of who
    occupies it", and a community-maintained YAML file is not the instrument that
    establishes a congressional committee — a chamber rule or a statute is, and none has
    been retrieved. ADR-0016 §2 set the precedent by leaving 24 referenced Seats unresolved
    "because the organic statute establishing each office was never retrieved", and SPEC
    §11.2 requires an unresolved entity to stay inspectable and unpublished.

    So the committee is in the database, nameable, joinable, and NOT published. Marking it
    `ACTIVE` would be the one-line version of exactly the mistake ADR-0011 records as the
    source of 35 HIGH findings in chart 05: "asserting statutory existence out of
    publication presence".
    """
    name = str(record.get("name", "")).strip()
    if not name:
        raise IntakeError(f"committee {code!r} has no `name`; nothing else states one")
    return ProposedEntity(
        key=EntityKey(
            entity_type=EntityType.ORGANIZATION, namespace=COMMITTEE_NAMESPACE, value=code
        ),
        canonical_name=name,
        lifecycle_status=LifecycleStatus.UNRESOLVED,
        external_ids=(
            ProposedExternalId(
                namespace=COMMITTEE_NAMESPACE,
                value=code,
                identifies_entity=True,
                # NOT cross-source resolvable, and the reason is in this module's own
                # docstring: a SUBCOMMITTEE's `thomas_id` is a two-digit LOCAL suffix,
                # unique only under its parent code. A key on `(namespace, value)` alone
                # would merge subcommittee `27` of one committee with subcommittee `27` of
                # another the day a subcommittee adapter lands — a silent merge of two
                # organisations, set up now and sprung later.
                cross_source_resolvable=False,
            ),
        ),
        slug=slug(name),
        record=committee_record(code, record, position),
    )


def _person(
    bioguide: str,
    legislator: tuple[int, Mapping[str, Any]] | None,
    row: Mapping[str, Any],
    code: str,
    position: int,
) -> tuple[ProposedEntity | None, Finding | None]:
    """One legislator as a Person with an opaque identifier and its crosswalk ids.

    `canonical_name` is `name.official_full` verbatim. When the legislator record is absent
    from `legislators-current.yaml`, or carries no `official_full` (one of 539 does not),
    the fallback is the membership row's OWN `name` string — also verbatim, also from the
    source. Composing `first + " " + last` was rejected: it would be the adapter's string
    rather than the source's, and a composed display name is the kind of value that later
    reads as what a source said.

    Both fallbacks produce a `Finding`, because a member present in a roster but absent from
    the current-member roster is exactly the kind of disagreement a reviewer should see
    rather than have smoothed over.
    """
    finding: Final[Finding | None] = (
        None
        if legislator is not None
        else Finding(
            kind="member_absent_from_legislator_roster",
            detail=(
                f"bioguide {bioguide!r} appears in a committee roster but not in "
                f"legislators-current.yaml. The Person is created from the roster row's own "
                f"name and carries only its bioguide id; no crosswalk identifiers are "
                f"available for it."
            ),
            locator=f"membership:{code}[{position}]",
        )
    )

    if legislator is None:
        display = str(row.get("name", "")).strip()
        if not display:
            return None, Finding(
                kind="member_without_name",
                detail=(
                    f"bioguide {bioguide!r} is in neither file with a usable name. A Person "
                    f"row needs a non-blank `canonical_name` (the column has a CHECK), and "
                    f"inventing one is not an option."
                ),
                locator=f"membership:{code}[{position}]",
            )
        return (
            ProposedEntity(
                key=EntityKey(
                    entity_type=EntityType.PERSON, namespace=PERSON_NAMESPACE, value=bioguide
                ),
                canonical_name=display,
                lifecycle_status=LifecycleStatus.ACTIVE,
                external_ids=(
                    ProposedExternalId(
                        namespace=PERSON_NAMESPACE,
                        value=bioguide,
                        identifies_entity=True,
                        # Read from the declaration, not written as a literal, so this
                        # branch and `_external_ids` can never disagree about bioguide.
                        cross_source_resolvable=CROSS_SOURCE_RESOLVABLE[PERSON_NAMESPACE],
                    ),
                ),
                record=_membership_record(code, position, row),
            ),
            finding,
        )

    legislator_position, legislator_record = legislator
    names = legislator_record.get("name")
    official = ""
    if isinstance(names, Mapping):
        official = str(names.get("official_full", "")).strip()
    canonical = official or str(row.get("name", "")).strip()
    if not canonical:
        return None, Finding(
            kind="member_without_name",
            detail=(
                f"bioguide {bioguide!r} has neither `name.official_full` in "
                f"legislators-current.yaml nor a `name` on its roster row."
            ),
            locator=f"membership:{code}[{position}]",
        )

    external_ids, unknown = _external_ids(legislator_record)
    reported = finding
    if unknown:
        reported = Finding(
            kind="unclassified_identifier_namespace",
            detail=(
                f"bioguide {bioguide!r} carries identifier namespaces {sorted(unknown)} that "
                f"`IDENTIFIES_ENTITY` and `CROSS_SOURCE_RESOLVABLE` do not both classify. "
                f"They are NOT stored: SPEC §3.1 makes 'does this key identify the entity or "
                f"a record?' a declared answer, and 'does it identify it across sources?' is "
                f"a second declared answer. Defaulting the first either lets a record locator "
                f"claim to identify a person or drops the uniqueness guarantee that stops two "
                f"people sharing a key; defaulting the second either merges two people on an "
                f"id that was never global or leaves one person split across two URNs."
            ),
            locator=f"legislator:{bioguide}",
        )

    return (
        ProposedEntity(
            key=EntityKey(
                entity_type=EntityType.PERSON, namespace=PERSON_NAMESPACE, value=bioguide
            ),
            # A Person's lifecycle records that the entity EXISTS in the map, nothing more.
            # It is not a vitality claim and no derivation may read it as one — ADR-0014's
            # Lindsey Graham case is the standing reminder that a roster naming someone is
            # not evidence they are alive, let alone in office.
            canonical_name=canonical,
            lifecycle_status=LifecycleStatus.ACTIVE,
            external_ids=external_ids,
            record=_legislator_record(bioguide, legislator_record, legislator_position),
        ),
        reported,
    )


def _legislator_record(bioguide: str, record: Mapping[str, Any], position: int) -> SourceRecord:
    """One legislator row as a versioned source record.

    `terms` IS in the digest and in the excerpt, and that is deliberate even though no
    claim is made from it. SPEC §5.1 requires the source's own text and "explicitly
    extracted dates" to be retained, and ADR-0005 says the same of an AMR graph: the
    original passage must always be kept. So the 2,787 term records with their `start` and
    `end` dates are stored, visible, and asserted by nothing — which is the state a
    reviewer needs in order to promote one to an `OCCUPIES` later, with its own evidence
    and its own decision.
    """
    return SourceRecord(
        source_record_id=f"legislator:{bioguide}",
        source_version=_version(dict(record), key=f"legislator:{bioguide}"),
        excerpt=canonical_payload(_plain(record)),
        locator={
            "snapshot": LEGISLATORS_KEY,
            "adapter": SOURCE_ID,
            "pointer": f"/{position}",
        },
    )


def _external_ids(
    legislator: Mapping[str, Any],
) -> tuple[tuple[ProposedExternalId, ...], frozenset[str]]:
    """The crosswalk, with BOTH of every namespace's declarations read from the maps above.

    A namespace absent from EITHER map is unclassified and is not stored. Requiring both
    is the point: a namespace someone added to `IDENTIFIES_ENTITY` and forgot in
    `CROSS_SOURCE_RESOLVABLE` would otherwise have to be given a value here, and the only
    values available are a guess in one direction or the other.

    A list-valued namespace becomes one row per value — `fec` is the only one in the
    retrieved snapshot, and 537 of 539 records carry at least one.
    """
    identifiers = legislator.get("id")
    if not isinstance(identifiers, Mapping):  # pragma: no cover - `_legislators` checks this
        raise IntakeError("legislator record has no `id` mapping")
    rows: list[ProposedExternalId] = []
    unknown: set[str] = set()
    for namespace in sorted(identifiers):
        classification = IDENTIFIES_ENTITY.get(str(namespace))
        cross_source = CROSS_SOURCE_RESOLVABLE.get(str(namespace))
        if classification is None or cross_source is None:
            unknown.add(str(namespace))
            continue
        raw = identifiers[namespace]
        values = raw if isinstance(raw, list) else [raw]
        for value in values:
            text = str(value).strip()
            if text:
                rows.append(
                    ProposedExternalId(
                        namespace=str(namespace),
                        value=text,
                        identifies_entity=classification,
                        cross_source_resolvable=cross_source,
                    )
                )
    return tuple(rows), frozenset(unknown)


def _membership_record(code: str, position: int, row: Mapping[str, Any]) -> SourceRecord:
    """One membership row as a versioned source record.

    `source_record_id` is `(committee code, bioguide)` — LOGICAL, so a member who moves from
    `rank` 7 to `rank` 6 is the same record. A positional id would have made each of
    ADR-0014's 20 measured rank shifts a brand-new record.

    `locator` carries the positional and ordering facts: an RFC 6901 JSON Pointer into the
    parsed document (ADR-0008 requires RFC 6901 locators), plus `rank`, which is where a
    source locator belongs.
    """
    bioguide = str(row[PERSON_NAMESPACE]).strip()
    return SourceRecord(
        source_record_id=f"committee-membership:{code}:{bioguide}",
        source_version=_version(
            {k: v for k, v in row.items() if k not in _MEMBERSHIP_VERSION_EXCLUDES},
            key=f"committee-membership:{code}:{bioguide}",
        ),
        # The WHOLE row, so a reviewer sees everything the source said — `title`, `party`
        # and `rank` included — even though none of the three becomes a claim.
        excerpt=canonical_payload({"committee": code, "member": _plain(row)}),
        locator={
            "snapshot": MEMBERSHIP_KEY,
            "adapter": SOURCE_ID,
            "pointer": f"/{_escape(code)}/{position}",
            "source_rank": row.get("rank"),
        },
    )


def committee_record(code: str, record: Mapping[str, Any], position: int) -> SourceRecord:
    """One committee row as a versioned source record.

    Public because the writer needs an evidence row for the ORGANISATION's name as well as
    for each membership claim: `canonical_name` is a source statement, and a name with no
    evidence row behind it is a fact with no provenance.
    """
    return SourceRecord(
        source_record_id=f"committee:{code}",
        source_version=_version(
            {k: v for k, v in record.items() if k not in _COMMITTEE_VERSION_EXCLUDES},
            key=f"committee:{code}",
        ),
        excerpt=canonical_payload(
            _plain({k: v for k, v in record.items() if k not in _COMMITTEE_VERSION_EXCLUDES})
        ),
        locator={
            "snapshot": COMMITTEES_KEY,
            "adapter": SOURCE_ID,
            "pointer": f"/{position}",
        },
    )


def _version(fields: Mapping[str, Any], *, key: str) -> str:
    """A record's own subtree digest. ADR-0008: per-RECORD, never per-response.

    `canonical_payload` is reused rather than `json.dumps` so the digest inherits the one
    serialisation discipline in the project — sorted keys at every level, `null` distinct
    from absent, floats refused. The logical key is inside the payload so two records with
    identical content under different keys get different versions.
    """
    return hashlib.sha256(
        canonical_payload({"key": key, "fields": _plain(fields)}).encode("utf-8")
    ).hexdigest()


def _plain(value: Any) -> Any:
    """YAML's loaded types, reduced to what `canonical_payload` accepts.

    Dates arrive as `datetime.date` from `yaml.safe_load` when unquoted, and the source
    quotes them — but relying on the source's quoting would make the digest depend on YAML
    scalar style. ISO strings either way.
    """
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, str | bool | int) or value is None:
        return value
    if isinstance(value, Sequence):
        return [_plain(v) for v in value]
    return str(value)


def _escape(token: str) -> str:
    """RFC 6901 §3: `~` becomes `~0` and `/` becomes `~1`, in that order."""
    return token.replace("~", "~0").replace("/", "~1")
