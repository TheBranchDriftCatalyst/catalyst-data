"""`unitedstates/congress-legislators` → committee-membership observations.

The first source. Three files, two claim shapes, nothing inferred:

    committees-current.yaml            49 parent committees   -> Organization entities
                                       181 nested
                                       subcommittees          -> Organization entities
                                                              -> REPORTED_COMPONENT_OF
    legislators-current.yaml           539 current members    -> Person entities
    committee-membership-current.yaml  1,340 rows under the
                                       49 four-character
                                       parent codes           -> REPORTED_MEMBER_OF
                                       2,555 rows under the
                                       181 six-character
                                       composite codes        -> REPORTED_MEMBER_OF

Every organisation name is the source's `name` string verbatim. Every membership row is one
source record. The only date in the output is the snapshot's observation date. See
`docs/design/ingestion-first-source.md` for the field-by-field mapping and the reasoning.

THE SUBCOMMITTEE IDENTITY TRAP, AND THE KEY THAT AVOIDS IT
──────────────────────────────────────────────────────────

A subcommittee's `thomas_id` is a TWO-DIGIT LOCAL SUFFIX, unique only under its parent.
Measured over the committed snapshot: 36 distinct suffixes across 181 subcommittees, and **31
of the 36 are reused across parents**. Suffix `15` alone belongs to eight committees — HSAG,
HSAP, HSII, HSSY, SSAF, SSAS, SSEV, SSFR — so keying on the bare `thomas_id` would merge eight
unrelated bodies into one entity.

**The publisher already solved it and this adapter uses the publisher's key.**
`committee-membership-current.yaml` keys each subcommittee roster by the six-character
composite of parent code and local suffix — `HSAG` + `15` = `HSAG15` — and all 181 of those
keys match a subcommittee nested in `committees-current.yaml` exactly, in both directions. So
the composite is not this adapter's invention; it is read back off the source's own key space,
and `composite_code` is the one named step that builds it (ADR-0008 §2's requirement that an
added assumption belong to a named layer step rather than to an adapter's convenience).

THE SECOND COLLISION, ONE LEVEL UP, WHICH THE COMPOSITE KEY ALONE DOES NOT FIX
──────────────────────────────────────────────────────────────────────────────

A non-person URN is minted from `slug(canonical_name)`, and **subcommittee names are not
unique**: 12 name groups cover 29 subcommittees, with "Oversight and Investigations" appearing
five times (HSBA09, HSIF02, HSII15, HLIG09, HSVR08) and "Defense"-style appropriations
subcommittee names appearing once per chamber. `entities` is inserted with
`ON CONFLICT (id) DO NOTHING`, so two subcommittees minting one slug would SILENTLY ADOPT ONE
ROW — five bodies becoming one, with all five composite identifiers attached to it and nothing
raised. The slug therefore carries the composite code (`hsag15-forestry-and-horticulture`),
which is the only part of a subcommittee that is unique. Parent committee names ARE unique
across the 49, so their slugs are unchanged.

THE FIVE THINGS THIS ADAPTER REFUSES TO DO
──────────────────────────────────────────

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

4. **The hierarchy is an OBSERVATION, not a structural fact.** The nesting enters as
   `REPORTED_COMPONENT_OF` — admissible at intake because its only temporal form is
   `observed_on` — and nothing here derives `COMPONENT_OF` from it. This is the same
   withholding as `REPORTED_MEMBER_OF` → `SERVES_ON`: a file that lists subcommittee `15`
   under `HSAG` states that it listed it there, not that the committee's rules constituted
   it. COMPONENT_OF additionally REQUIRES a `scope` qualifier, which this source does not
   state and which qualifies fact identity (SPEC §7.2) — so the promotion waits for an
   instrument (committee rules, a chamber resolution) that names the scope, exactly as a
   roster waits to become a tenure.

5. **Subcommittee lifecycle.** All 181 are minted `UNRESOLVED`, like their parents, and no
   `LIFECYCLE_STATUS` is asserted. The file CANNOT support one in either direction: a
   subcommittee present today is not thereby established, and a subcommittee missing from a
   later snapshot is not thereby abolished — it may have been renamed, merged or
   restructured, and ADR-0014's roster-diff finding (the Clerk's own feed missing 11
   subcommittee seats for three named representatives) is the standing evidence that absence
   in this publisher's data is not departure.

Two of the 230 rosters (`SSCM39`, `SSJU27`) are EMPTY LISTS rather than absent keys. They
produce zero observations and an `empty_roster` finding, which is the honest difference
between "the publisher listed nobody" and "the publisher did not publish this roster" —
ADR-0014 requires the first render `unknown` rather than `nobody`, and that render is a
read-side decision this adapter only has to keep distinguishable.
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

#: The namespace a SUBCOMMITTEE is resolved by. Values are the six-character composites the
#: membership file uses as its own top-level keys — `HSAG15`, not `15`.
#:
#: A SEPARATE NAMESPACE RATHER THAN A SECOND VALUE SHAPE UNDER `thomas_id`, for two reasons
#: that are both about not making one declaration carry two arguments:
#:
#: 1. The value is NOT what the record's `thomas_id` field says. That field holds `15`; the
#:    composite is `15` joined to a code the parent record carries. Storing it under
#:    `thomas_id` would claim a field read that did not happen, and would hide the composite's
#:    construction inside a value that looks like one.
#: 2. `IDENTIFIES_ENTITY` and `CROSS_SOURCE_RESOLVABLE` are declared PER NAMESPACE, and the
#:    uniqueness arguments for a four-character chamber-level code and a six-character
#:    composite are different arguments. One namespace holding both would need a single
#:    sentence to justify both, which is how a declaration stops being read.
#:
#: Both populations are also then queryable apart without parsing string lengths: the length
#: arithmetic stays in the parser, where `_PARENT_CODE_LENGTH` already lives.
SUBCOMMITTEE_NAMESPACE: Final = "thomas_subcommittee_id"

#: The namespace a person is resolved by. ADR-0018 §6: bioguide is on 539 of 539 current
#: legislators, so circle C0 needs no name matching at all — and SPEC §3.1 forbids it.
PERSON_NAMESPACE: Final = "bioguide"

#: A parent committee's `thomas_id` is four characters; a subcommittee's is a two-digit
#: local suffix. Verified across the retrieved snapshot: 49 of 49 parents are length 4.
_PARENT_CODE_LENGTH: Final = 4

#: A subcommittee's own `thomas_id`, the LOCAL suffix. Verified: 181 of 181 are length 2, and
#: a suffix of any other length is a finding rather than a composite built anyway — a
#: five-character key would match no roster, and a seven-character one could in principle
#: match the wrong one.
_LOCAL_SUFFIX_LENGTH: Final = 2

#: `_PARENT_CODE_LENGTH + _LOCAL_SUFFIX_LENGTH`, named so the roster dispatch reads as a
#: statement about the key space rather than as arithmetic. Verified: all 230 top-level keys
#: in the membership file are length 4 or length 6, and nothing else.
_COMPOSITE_CODE_LENGTH: Final = _PARENT_CODE_LENGTH + _LOCAL_SUFFIX_LENGTH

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
#: STILL `subcommittees`, and the reason has CHANGED rather than lapsed. It used to be "this
#: adapter reads none of it". It now reads all of it — but each subcommittee gets its OWN
#: source record with its own version (`_subcommittee_record`), so digesting the subtree into
#: the parent as well would mint a new parent evidence row every time a subcommittee's phone
#: number changed: one edit, two record versions, and the parent's saying that something
#: about the parent had changed when nothing had. 31 of 49 committees carry subcommittees, so
#: that is most of the file.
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

    # The subcommittees, in a SECOND pass over the same parsed committees, because every
    # parentage observation needs its parent's EntityKey and the parent may have been
    # refused above. A subcommittee whose parent was unmappable is skipped with its own
    # finding rather than minted parentless: an organisation with nothing containing it is
    # the shape that makes a 230-row flat list look like 230 independent committees.
    subcommittee_by_code: dict[str, EntityKey] = {}
    for code, (position, record) in sorted(committees.items()):
        parent_key = organisation_by_code.get(code)
        for index, nested in enumerate(_subcommittees(code, record)):
            locator = f"committee:{code}/subcommittees/{index}"
            try:
                composite = composite_code(code, nested)
            except IntakeError as exc:
                findings.append(
                    Finding(kind="unmappable_subcommittee", detail=str(exc), locator=locator)
                )
                continue
            if parent_key is None:
                findings.append(
                    Finding(
                        kind="subcommittee_without_parent",
                        detail=(
                            f"subcommittee {composite!r} is nested under committee {code!r}, "
                            f"which this batch could not map. Minting it anyway would "
                            f"produce a body with nothing containing it, and the hierarchy "
                            f"is the only thing distinguishing a subcommittee from a "
                            f"committee in this source."
                        ),
                        locator=locator,
                    )
                )
                continue
            # ONE record object, cited by the entity AND by the parentage observation,
            # because it is literally one source record: the subtree that states the name
            # is the subtree that states the nesting. `IntakeBatch.records()` would refuse
            # two differing records under one `source_record_id`, and two EQUAL ones
            # collapse to the single evidence row the schema's uniqueness demands.
            source_record = _subcommittee_record(composite, code, nested, position, index)
            try:
                subcommittee = _subcommittee(composite, nested, source_record)
            except IntakeError as exc:
                findings.append(
                    Finding(kind="unmappable_subcommittee", detail=str(exc), locator=locator)
                )
                continue
            subcommittee_by_code[composite] = subcommittee.key
            entities.append(subcommittee)
            observations.append(
                ProposedObservation(
                    subject=subcommittee.key,
                    # THE FILE'S NESTING IS THE EVIDENCE, and that is all it is. The source
                    # record behind this observation is the same one the entity's name came
                    # from — `committees-current.yaml` placing this subtree under `HSAG` —
                    # so the claim says "this snapshot reported body X inside body Y on this
                    # date" and nothing about which instrument constituted it. The
                    # institutional `COMPONENT_OF` is derived later, with authority and with
                    # the `scope` qualifier it requires; see refusal 4 in the module
                    # docstring.
                    predicate=Predicate.REPORTED_COMPONENT_OF,
                    object=parent_key,
                    record=source_record,
                    # Empty for `REPORTED_MEMBER_OF`'s reason, and `scope` in particular is
                    # absent because the file states none. COMPONENT_OF requires one; that
                    # requirement is part of what the derivation has to satisfy, and
                    # inventing a value here would re-identify every fact derived from this
                    # claim (SPEC §7.2).
                    qualifiers={},
                )
            )

    rosters = _membership(snapshots[MEMBERSHIP_KEY])
    person_keys: dict[str, EntityKey] = {}
    for code in sorted(rosters):
        # THE DISPATCH IS ON THE KEY SPACE, not on a length test that falls through. All 230
        # top-level keys are length 4 (a parent) or length 6 (a composite); a key of any
        # other length resolves in neither map and becomes a `roster_without_committee`
        # finding, which is what the previous `continue` silently did to 181 real rosters.
        organisation_key = (
            organisation_by_code.get(code)
            if len(code) == _PARENT_CODE_LENGTH
            else subcommittee_by_code.get(code)
        )
        if organisation_key is None:
            findings.append(
                Finding(
                    kind="roster_without_committee",
                    detail=(
                        f"the membership file has a roster for {code!r}, which "
                        f"committees-current.yaml does not declare — as a parent committee "
                        f"if the code is {_PARENT_CODE_LENGTH} characters, or as a nested "
                        f"subcommittee if it is {_COMPOSITE_CODE_LENGTH}. The roster is NOT "
                        f"ingested: an organisation minted from a bare code would carry no "
                        f"name the source stated."
                    ),
                    locator=f"membership:{code}",
                )
            )
            continue

        if not rosters[code]:
            findings.append(
                Finding(
                    kind="empty_roster",
                    detail=(
                        f"the membership file publishes roster {code!r} as an EMPTY LIST, "
                        f"not as an absent key. No observation is proposed, and the "
                        f"difference matters on the read side: a published empty roster is "
                        f"'the publisher listed nobody', which ADR-0014 requires render as "
                        f"unknown rather than as a body with no members."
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


def _subcommittees(code: str, record: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """One committee's nested subcommittee subtrees, in document order.

    Absent is NORMAL — 18 of 49 committees carry no `subcommittees` key, and a joint
    committee having none is a fact about the committee rather than a defect. A key present
    but not a list is NOT normal: it is a shape the publisher does not produce, and reading
    it as empty would report "this committee has no subcommittees" from data that says
    something else entirely.
    """
    nested = record.get("subcommittees")
    if nested is None:
        return []
    if not isinstance(nested, list):
        raise IntakeError(
            f"committee {code!r}: `subcommittees` is "
            f"{type(nested).__name__}, not a list. Treating it as empty would propose a "
            f"committee with no components from a snapshot that states otherwise."
        )
    for index, item in enumerate(nested):
        if not isinstance(item, Mapping):
            raise IntakeError(f"committee {code!r}: subcommittees[{index}] is not a mapping")
    return [dict(item) for item in nested]


def composite_code(parent_code: str, record: Mapping[str, Any]) -> str:
    """The publisher's own six-character key for a subcommittee: parent code + local suffix.

    **THE ONE NAMED STEP THAT JOINS THE TWO FILES.** `committees-current.yaml` gives a
    subcommittee `thomas_id` of `15`; `committee-membership-current.yaml` keys that
    subcommittee's roster `HSAG15`. This function is the join, and ADR-0008 §2 is why it is
    a named function with its own tests rather than an inline f-string: it is an added
    assumption, and an added assumption belongs to a layer step someone can review.

    REFUSES RATHER THAN BUILDING A KEY IT CANNOT VOUCH FOR. Both lengths are checked, and
    the asymmetry is deliberate — a composite of the wrong length does not merely fail to
    match a roster, it could in principle match the WRONG one (a three-character suffix on
    a four-character parent produces a seven-character string, but a one-character suffix
    on a five-character parent produces a six-character string that is some other
    subcommittee's key). A wrong roster attached to a real body is worse than no roster.

    The suffix is used EXACTLY AS PUBLISHED, with no zero-padding and no case folding.
    `'03'` is `03`, never `3`: the publisher quotes these values precisely because they are
    opaque strings, and normalising one would silently stop matching its own roster.
    """
    if len(parent_code) != _PARENT_CODE_LENGTH:
        raise IntakeError(
            f"committee code {parent_code!r} is {len(parent_code)} characters, not "
            f"{_PARENT_CODE_LENGTH}. A composite built on it would not be a key the "
            f"membership file uses, so its roster could not be found — or could be found "
            f"under some other subcommittee's key."
        )
    suffix = str(record.get(COMMITTEE_NAMESPACE, "")).strip()
    if len(suffix) != _LOCAL_SUFFIX_LENGTH:
        raise IntakeError(
            f"subcommittee of {parent_code!r} has {COMMITTEE_NAMESPACE} {suffix!r}, which is "
            f"{len(suffix)} characters rather than {_LOCAL_SUFFIX_LENGTH}. Verified across "
            f"the retrieved snapshot: 181 of 181 local suffixes are two characters, and the "
            f"membership file's keys are all {_COMPOSITE_CODE_LENGTH}. A composite of any "
            f"other length is a source change this adapter has not been shown, not a value "
            f"to pad or truncate."
        )
    return f"{parent_code}{suffix}"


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
                # NOT cross-source resolvable. `thomas_id` is a Library of Congress code
                # space whose issuing system was RETIRED — the same argument that makes the
                # legislators file's `thomas` namespace `False` — so a second publisher
                # using the string would be copying this one rather than speaking as an
                # independent authority, and the capability would buy nothing.
                #
                # It is NO LONGER the subcommittee argument, which used to be stated here:
                # a bare two-digit suffix merging subcommittee `27` of one committee with
                # subcommittee `27` of another. That hazard was real and is now closed by
                # CONSTRUCTION rather than by abstention — subcommittees never enter this
                # namespace at all. They are keyed in `SUBCOMMITTEE_NAMESPACE` on the
                # publisher's own six-character composite, which is unique across all 181.
                cross_source_resolvable=False,
            ),
        ),
        slug=slug(name),
        record=committee_record(code, record, position),
    )


def _subcommittee(
    composite: str, record: Mapping[str, Any], source_record: SourceRecord
) -> ProposedEntity:
    """One subcommittee as an `UNRESOLVED` Organization, keyed on the composite.

    `UNRESOLVED` for the same reason its parent is, and the reason is if anything stronger
    here: a subcommittee exists because the parent committee's rules constitute it at the
    start of a Congress, and no committee rule has been retrieved. A community-maintained
    YAML file listing it establishes that the file listed it. ADR-0016 §2's 24 unresolved
    Seats are the precedent, and SPEC §11.2 keeps an unresolved entity inspectable and
    unpublished — so these 181 bodies are in the database, nameable, joinable, and not
    published.

    `canonical_name` is the source's own `name` string VERBATIM — "Forestry and
    Horticulture", not "House Committee on Agriculture Subcommittee on Forestry and
    Horticulture". The composed form would be this adapter's sentence rather than the
    publisher's, and a composed display name is exactly the value that later reads as
    something a source said. A consequence worth naming because it lands on the read side:
    29 of 181 subcommittee names are shared with at least one other subcommittee, so a flat
    list of `canonical_name` is genuinely ambiguous and a reader has to render the parent
    alongside it. That is a display decision, and it is not this adapter's to make.

    THE SLUG IS THE ONE PLACE THE COMPOSITE APPEARS IN A READABLE IDENTIFIER, and it has to.
    A non-person URN is minted from the slug; `entities` inserts with
    `ON CONFLICT (id) DO NOTHING`; and "Oversight and Investigations" is the name of five
    different subcommittees. Without the code in the slug, those five would resolve to ONE
    entity row with five composite identifiers attached and nothing raised — a silent merge
    of five unrelated bodies, which is the same failure as the bare-suffix key one level up.
    """
    name = str(record.get("name", "")).strip()
    if not name:
        raise IntakeError(
            f"subcommittee {composite!r} has no `name`; nothing else states one, and a body "
            f"named only by its code would carry no name the source stated"
        )
    return ProposedEntity(
        key=EntityKey(
            entity_type=EntityType.ORGANIZATION,
            namespace=SUBCOMMITTEE_NAMESPACE,
            value=composite,
        ),
        canonical_name=name,
        lifecycle_status=LifecycleStatus.UNRESOLVED,
        external_ids=(
            ProposedExternalId(
                namespace=SUBCOMMITTEE_NAMESPACE,
                value=composite,
                identifies_entity=True,
                # NOT cross-source resolvable. The composite is unique across all 181 — so
                # the merge hazard that kills a bare suffix does not apply — but it is
                # BUILT BY THIS ADAPTER out of two fields, and `cross_source_resolvable`
                # narrows the identity triple to `(namespace, value)` for EVERY source. A
                # second publisher using the string `thomas_subcommittee_id` would have to
                # mean this same construction over this same retired code space, and
                # nothing establishes that. SPEC §3.1's bar for `True` is a permanent
                # government-assigned id, and "unsure" resolves to `False` — the direction
                # whose failure mode is a duplicate URN rather than two bodies merged.
                cross_source_resolvable=False,
            ),
        ),
        slug=slug(f"{composite} {name}"),
        record=source_record,
    )


def _subcommittee_record(
    composite: str,
    parent_code: str,
    record: Mapping[str, Any],
    parent_position: int,
    position: int,
) -> SourceRecord:
    """One nested subcommittee subtree as a versioned source record.

    `source_record_id` is `subcommittee:HSAG15` — LOGICAL, keyed on the composite, so a
    subcommittee that moves from the third position in its parent's list to the first is the
    same record. A positional id would mint a new record for every reordering of a list the
    publisher keeps in no particular order.

    THE EXCERPT CARRIES THE PARENT CODE, which is what makes this record evidence for the
    PARENTAGE and not only for the name. `{"committee": ..., "subcommittee": ...}` mirrors
    `_membership_record`'s shape deliberately: a reviewer opening either sees the containing
    body named alongside the contained thing, rather than a subtree whose context is only
    recoverable from an RFC 6901 pointer.

    `address`, `phone` and `wikipedia` are digested and retained with everything else. None
    becomes a claim — there is no predicate for a committee's room number — and SPEC §5.1
    requires the source's own text be kept regardless, so they stay inspectable and asserted
    by nobody.
    """
    return SourceRecord(
        source_record_id=f"subcommittee:{composite}",
        source_version=_version(
            {"committee": parent_code, "subcommittee": dict(record)},
            key=f"subcommittee:{composite}",
        ),
        excerpt=canonical_payload(_plain({"committee": parent_code, "subcommittee": record})),
        locator={
            "snapshot": COMMITTEES_KEY,
            "adapter": SOURCE_ID,
            # RFC 6901 into the parsed committees document: the parent's index, the field
            # name, the subtree's index. ADR-0008 requires RFC 6901 locators, and a pointer
            # into a sequence is an index — so this one moves when the file is reordered
            # and the identity above does not.
            "pointer": f"/{parent_position}/subcommittees/{position}",
        },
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
