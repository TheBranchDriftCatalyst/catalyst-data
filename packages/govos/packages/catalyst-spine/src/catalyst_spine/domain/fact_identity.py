"""Content-derived identifiers — SPEC §7.2, POSTGRES_PROJECTION.md §2.

Eight identifiers are minted here. The first four — `fact_id`, `publication_id`,
`derivation_id` and `conflict_id` — are **permanent**. `fact_versions`
is append-only, `published_facts` holds exactly one pointer per `fact_id`, and a graph
edge carries both `fact_id` and `publication_id` so that SPEC §7.2's guarantee — "an old
graph edge can still be explained by its original immutable PostgreSQL records" — can be
honoured. There is therefore no migration that fixes a wrong identity: a changed field
list re-identifies every proposition ever published, and the old rows keep their old ids
forever. That is why this module is longer in comment than in code, and why
`test_fact_identity.py` pins golden digests literally.

`finding_id` and `tenure_id` identify rows in MUTABLE current-state
projections (`publication_findings`, `published_tenures`), which a publication pass
recomputes and may delete. They are derived for a different reason: a pass must be able to
recognise the row it already wrote, or re-detection inserts a duplicate and the projection
grows by its own length every time anything is written.

`evidence_id` and `assertion_id` identify rows that SOURCE INTAKE writes into two
append-only tables. Same reason as `finding_id`, with a different trigger: re-running an
intake over unchanged upstream bytes must insert nothing, and `assertions` has no natural
key for a writer to check against. Unlike the first four they are not promises to an
external consumer — nothing outside the spine holds one — so a field-list change here
re-identifies un-published claims rather than published facts.

    SPEC §7.2: "Separate stable semantic `fact_id` from immutable `publication_id`. A
    fact's identity covers dataset, subject, predicate, object/literal, qualifiers, and
    temporal extent. ... Use canonical serialization and stable hashes/IDs. Run
    timestamps are provenance, not semantic identity."

PURE. No clock, no entropy source, no connection. `identifiers.mint_person` takes its
UUID as an argument for exactly this reason, and an import-linter contract ("The domain
layer has no I/O") makes it mechanical. These functions are total functions of their
arguments, which is what lets the golden vectors be golden.

THE SERIALISATION IS NOT REIMPLEMENTED HERE. `commands.canonical_payload` already owns
the discipline — sorted keys, `(",", ":")` separators, explicit `null` distinct from an
absent key, floats refused — and a second implementation of it would be a second thing
to drift. `_content_id` calls `commands.payload_hash`, which is literally
`sha256(canonical_payload(payload))`.


────────────────────────────────────────────────────────────────────────────────
THE FOUR COLLISION ROUTES THIS MODULE EXISTS TO CLOSE  (gov_os-m2y.6.5)
────────────────────────────────────────────────────────────────────────────────

Each was reachable from a naive reading of SPEC §7.2, each would have produced TWO
propositions sharing ONE `fact_id`, and `published_facts`' one-pointer-per-fact then
makes the second publication silently clobber the first. A clobbered publication is the
worst failure this project recognises: the row is gone and nothing reports it.

1. **`object_id` versus `literal_value`, untagged.** `fact_versions` enforces
   `(object_id IS NULL) != (literal_value IS NULL)` — exactly one is set — but it has NO
   constraint tying the choice to the predicate. So `SEAT_OF` with
   `object_id = 'urn:catalyst:gov-os:organization:us-federal:doj'` and `SEAT_OF` with
   `literal_value = 'urn:catalyst:gov-os:organization:us-federal:doj'` are both storable,
   and a digest over "whichever one is set" cannot tell them apart. `ValueKind` is
   SPEC §5.2's "discriminated typed union for entity-valued versus literal-valued
   claims"; this module hashes the discriminator ALONGSIDE a single `value` field, so the
   tag is the only thing separating the two and cannot become decoration.

2. **`temporal_kind` and BOTH openness discriminators.** A digest over the three DATE
   columns alone collapses `end_openness = end_unknown` ("we have not established whether
   it ended") with `ended_date_unrecorded` ("it ended; the date is unrecorded"), which is
   the exact distinction ADR-0009's openness pattern exists to carry — only `CONTINUES`
   may support a current tenure, so collapsing these two publishes one state's conclusion
   under the other's id. The same digest also collapses a both-ends-open `dated_interval`
   with `temporal_kind = unknown`, because all three date columns are NULL in both.

3. **`via_seat_id`.** It was moved OUT of `qualifiers` into its own column (SPEC §10.1:
   "JSONB is not a substitute for referential integrity"), and that move silently removed
   it from any qualifiers digest. Two derived `HEADS` facts for one person, one
   organisation and one interval through DIFFERENT seats would then share a `fact_id`
   while their rows disagree on `via_seat_id` — defeating the column's own stated
   rationale, which is to answer "through which office, under what authority".

4. **JSONB reorders keys.** PostgreSQL's own documentation, on how `jsonb` differs from
   `json`: "jsonb does not preserve white space, does not preserve the order of object
   keys, and does not keep duplicate object keys. If duplicate keys are specified in the
   input, only the last value is kept." So a digest over a Python dict's INSERTION order
   at first publication and over the JSONB-normalised read-back at recomputation mints
   two ids for one proposition. `canonical_payload`'s `sort_keys=True` sorts at every
   nesting level, which is the fix; `_plain()` additionally flattens tuples to lists so a
   value that round-trips through JSONB as an array hashes the same either way.


────────────────────────────────────────────────────────────────────────────────
NULL VERSUS ABSENT — the rule, stated once
────────────────────────────────────────────────────────────────────────────────

POSTGRES_PROJECTION.md §2: "An explicit JSON null literal is not confused with SQL NULL
or an omitted object field."

- **In the identity payload itself**, every field is ALWAYS present. An absent value is
  written as an explicit `null`. A payload that omitted its nulls would make
  `{"valid_to": null}` and `{}` indistinguishable only if they hashed the same — they do
  not, so omitting would make the id depend on which optional arguments the caller
  happened to pass rather than on the proposition. Always-present is the invariant.
- **Inside `qualifiers`**, an explicit `null` is a DISTINCT value from an absent key, and
  both survive a JSONB round-trip unchanged. `{"condition": null}` says the condition was
  considered and left empty; `{}` says nothing was recorded. In this domain that is the
  difference between a recorded unknown and an omission, so they hash differently.


────────────────────────────────────────────────────────────────────────────────
WHAT THIS IS NOT: RFC 8785
────────────────────────────────────────────────────────────────────────────────

Recorded honestly, because an implementer later would otherwise assume it. This
canonicalisation is JCS-ADJACENT, not JCS-conformant, and the differences are deliberate:

- **Sort order.** RFC 8785 §3.2.3: "Property name strings to be sorted are formatted as
  arrays of UTF-16 code units. The sorting is based on pure value comparisons, where code
  units are treated as unsigned integers". Python's `sort_keys=True` compares CODE
  POINTS. The two orders differ for keys containing characters above U+FFFF (UTF-16
  encodes them as surrogates in D800–DFFF, which sort BELOW the BMP range E000–FFFF). An
  independent JCS reimplementation would therefore disagree with us on such keys. It does
  not matter here — qualifier keys are drawn from the predicate registry's
  `allowed_qualifiers`, which are ASCII — and we are self-consistent, which is what a
  content-derived id requires. It would matter the moment anyone claims JCS conformance.
- **Numbers.** RFC 8785 §3.2.2.3 mandates IEEE 754 double serialisation. We REFUSE
  floats outright (`canonical_payload`), which is strictly narrower and right for this
  domain: `jsonb` prints numbers "according to the behavior of the underlying numeric
  type", so `1.230e-5` reads back as `0.00001230` — a float written here would not
  survive its own round trip.
- **Unicode normalisation.** Neither JCS nor this module normalises. RFC 8785 §3.1: "all
  components involved in a scheme depending on JCS MUST preserve Unicode string data 'as
  is'." PostgreSQL does not normalise `jsonb` strings either, so NOT normalising is what
  makes the round trip stable. Two spellings of one name stay two strings — the same
  refusal `identifiers.parse()` makes when it declines to case-fold.


────────────────────────────────────────────────────────────────────────────────
THE FORM, AND WHY IT CANNOT TRIP THE DATABASE'S OWN TRIPWIRE
────────────────────────────────────────────────────────────────────────────────

    urn:catalyst:gov-os:fact:sha256:<64 lowercase hex>

`fact_versions` carries, as a structural guarantee that a `fact_id` is semantic rather
than positional:

    CHECK (fact_id !~ '(^|:)r?[0-9]{4}-[0-9]{2}-[0-9]{2}'
       AND fact_id !~ '(^|[^a-z0-9])rev[0-9]+')

Neither pattern can match this form, and the reason is structural rather than lucky:

- The date pattern needs two `-` separating runs of digits. The digest alphabet is
  `[0-9a-f]`, which contains no `-` at all, and the only hyphen in the whole string is in
  the constant `gov-os`, which has no digit anywhere near it.
- The revision pattern needs the letters `r`, `e`, `v` adjacent. `r` and `v` are not hex
  digits, and no prefix segment contains the substring `rev` (`urn` has an `r`, followed
  by `n`). It cannot straddle the boundary either: the prefix ends `sha256:` and the
  digest can supply an `e` but never an `r`.

`test_fact_identity.py` proves this against the regexes EXTRACTED FROM THE LIVE MODEL
rather than against copies, because this repo has a recorded lesson about exactly that:
the constraint was once written `fact_id !~ ':rev[0-9]+'`, SQLAlchemy consumed `:rev` as
a BIND PARAMETER, and the deployed CHECK read `'NULL[0-9]+'` — so it accepted
`urn:fact:x:rev42`, the one string it existed to forbid, for the whole of Milestone B. A
test that compares against a copied pattern would have agreed with the broken one.

**The dataset id, the subject, the dates and the literal are HASHED, never embedded.**
An id that spelled its dataset or its dates out in the clear could trip the date tripwire
on a dataset named for a date, and — worse — would leak an officeholder's display name
into an identifier, which POSTGRES_PROJECTION.md §2 forbids in those words: the id "does
not contain an officeholder's display name, a model-run timestamp, or a graph's current
revision."

**`sha256` is named in the identifier.** The same shape ADR-0013 uses for stone
addressing (`eco://sha256/<hex>`). A digest that did not name its algorithm would have to
be reinterpreted silently if the algorithm ever changed, and these ids are immutable — so
a second algorithm has to mint visibly different ids rather than inherit old ones.

**`identifiers.parse()` REFUSES all four.** A fact is not an institutional entity and
must not be resolvable as one — the property `command_boundary.event_id` has for the same
reason. `fact` / `publication` / `derivation` / `conflict` are not `EntityType` members,
so `parse()` fails with the honest message ("'fact' is not an entity type ... an
identifier cannot name a type the system has no table for") rather than on a segment
count. A test asserts the refusal AND the message.


────────────────────────────────────────────────────────────────────────────────
WHEN THIS MODULE REFUSES, AND WHEN IT MUST NOT
────────────────────────────────────────────────────────────────────────────────

A content-derived identifier over an APPEND-ONLY table has to be recomputable from any
row the table can hold — recomputing an id and comparing it to the stored one is the
audit this module makes possible. A validation that refuses a STORABLE shape makes such a
row permanently unaddressable, which is a worse defect than the one it guards.

So the refusals here are exactly two kinds:

1. **Shapes the database already makes impossible**, so no storable row is excluded. The
   `HEADS` / `via_seat_id` biconditional (`only_heads_names_a_via_seat`) and the
   withdrawal biconditionals (`only_a_live_version_has_a_publication_mode`,
   `a_withdrawal_states_its_reason`, `a_withdrawal_reason_is_not_empty`) are mirrored
   here so a caller fails at mint time instead of at INSERT, with a message that names
   the constraint.
2. **Inputs that cannot identify anything**: a blank id, an empty premise set, a conflict
   with fewer than two distinct members.

And the one validation DELIBERATELY ABSENT: the predicate's registry `value_kind` is NOT
checked against the supplied `value_kind`. `fact_versions` has no constraint tying them,
so a mismatched row IS storable and must stay addressable — and route 1 above is only
reachable because of that gap. Hashing the tag is what closes it; refusing the mismatch
would instead strand the rows. The registry check belongs to validation, not to identity.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any, Final, assert_never

from catalyst_spine.domain.commands import canonical_payload, payload_hash
from catalyst_spine.domain.enums import (
    ActorKind,
    ConflictKind,
    DecisionKind,
    Predicate,
    PublicationMode,
    TemporalKind,
)
from catalyst_spine.domain.identifiers import PREFIX
from catalyst_spine.domain.predicates import ValueKind
from catalyst_spine.domain.temporal import (
    DatedInterval,
    Observation,
    TemporalExtent,
    UnknownTime,
)

# ──────────────────────────────────────────────────────────────────────────────
# The form
# ──────────────────────────────────────────────────────────────────────────────

#: The digest algorithm, NAMED IN THE IDENTIFIER. See the module docstring: a bare hex
#: string would have to be silently reinterpreted if the algorithm ever changed, and
#: these ids are immutable, so a new algorithm must mint visibly different ids.
DIGEST_ALGORITHM: Final = "sha256"

#: 64 lowercase hex characters. Asserted rather than assumed, because the whole
#: "cannot match the date or revision tripwire" argument rests on the digest alphabet
#: being `[0-9a-f]` with no `-`.
DIGEST_LENGTH: Final = 64

#: The URN type segments. NOT in `domain/enums.py` on purpose: that module is "the single
#: source of truth for every finite discriminator in the system" and its enums GENERATE
#: CHECK constraints from their members. None of these is a stored discriminator column
#: value, so an enum there would add a vocabulary the database never checks.
FACT_SEGMENT: Final = "fact"
PUBLICATION_SEGMENT: Final = "publication"
DERIVATION_SEGMENT: Final = "derivation"
CONFLICT_SEGMENT: Final = "conflict"
FINDING_SEGMENT: Final = "finding"

#: `published_tenures.id`. A SURROGATE key for a current-state projection row rather than a
#: semantic identity — see `canonical_tenure_payload` for why it is derived anyway.
TENURE_SEGMENT: Final = "tenure"

#: `evidence_records.id` and `assertions.id`, for rows produced by SOURCE INTAKE.
#:
#: Both tables are append-only with no natural key on `assertions` at all, so a random id
#: makes re-running an intake over unchanged upstream bytes insert a duplicate claim that
#: nothing reports — the same defect `finding_id` exists to prevent one table over, and the
#: same defect ADR-0013 §3 records upstream, where `AppendIOManager`'s dedupe key dropped
#: records whose model had no `id` field. A content-derived id turns "already ingested" into
#: a primary-key conflict the writer can skip, instead of a judgement it has to make.
#:
#: They are NOT required of every writer. A human-entered claim and a derivation have other
#: identity rules; these two are the forms whose identity is wholly determined by what a
#: source said, which is exactly when a digest is the right key.
EVIDENCE_SEGMENT: Final = "evidence"
ASSERTION_SEGMENT: Final = "assertion"

#: `review_decisions.id`. The same argument as the two above, and the same table shape:
#: append-only, no natural key. A random id makes recording one decision twice insert a
#: second row that nothing reports — and because assessment is DERIVED from the standing
#: set (SPEC §5.4), a duplicate accept is not harmless noise: it is a second standing
#: decision that `assessment._candidate_accept` then has to choose a witness from.
DECISION_SEGMENT: Final = "decision"

#: Domain separation AND a version, in one field, hashed INSIDE every payload.
#:
#: Separation: without it, two identifier kinds whose payloads happened to coincide would
#: produce the same digest. The distinct URN segments would still keep the final ids
#: apart, but relying on "the field names happen to differ" is not a guarantee.
#:
#: Version: SPEC §6.1's three temporal forms and SPEC §4's predicate set are closed
#: TODAY. If a field list here ever legitimately changes, the version makes the old and
#: new id spaces provably disjoint instead of leaving disjointness to the accident that
#: the changed field produced a different digest.
_FACT_SCHEMA: Final = "fact_id/1"
_PUBLICATION_SCHEMA: Final = "publication_id/1"
_DERIVATION_SCHEMA: Final = "derivation_id/1"
_CONFLICT_SCHEMA: Final = "conflict_id/1"
_EVIDENCE_SCHEMA: Final = "evidence_id/1"
_ASSERTION_SCHEMA: Final = "assertion_id/1"
_TENURE_SCHEMA: Final = "tenure_id/1"
_DECISION_SCHEMA: Final = "decision_id/1"


class FactIdentityError(ValueError):
    """An input that cannot be given a content-derived identity. Raised at mint time.

    A subclass of `ValueError` to match `IdentifierError` and `TemporalError`; a distinct
    type so a caller can tell "this proposition is malformed" from `PayloadError`'s "this
    value has no canonical JSON form", which `canonical_payload` raises underneath.
    """


class HeadsSeatMissing(FactIdentityError):
    """A HEADS proposition reached mint time with no `via_seat_id`. STILL A REFUSAL.

    A SUBCLASS, not a relaxation: the guard below raises exactly as before, with the same
    message, and every `pytest.raises(FactIdentityError, ...)` still catches it. The type
    exists so one caller can catch THIS condition and nothing else.

    That caller is `domain/publication.py::plan`, and it needs the distinction because the
    condition is reachable from STORED DATA. `assertions` has no `via_seat_id` column, its
    `predicate` CHECK admits `HEADS`, and `PREDICATES[HEADS].required_qualifiers` is
    enforced on the intake and validation paths only — never on the assertion write path.
    So a stored HEADS assertion with no `via_seat` qualifier is a row the database happily
    holds, and R1's read set is the whole dataset (SPEC §7.4): an uncaught raise makes one
    such row a TOTAL WRITE OUTAGE, the same failure class as `AmbiguousDecisionSet`.

    Withholding one fact and recording a finding is the correct outcome, and it requires a
    NARROW catch. `except FactIdentityError` would also swallow a float qualifier, a
    non-mapping `qualifiers`, a blank subject and an unknown predicate — turning the next
    unrelated defect into a silent finding, which is this project's named worst failure
    mode arriving by a slower route.
    """


# ──────────────────────────────────────────────────────────────────────────────
# Shared machinery
# ──────────────────────────────────────────────────────────────────────────────


def _content_id(segment: str, payload: Mapping[str, Any]) -> str:
    """Mint one identifier. The ONLY place a digest is taken.

    `payload_hash` is reused rather than reimplemented — it is exactly
    `sha256(canonical_payload(payload).encode("utf-8")).hexdigest()`, and a second copy
    of that line is a second thing to drift from the serialisation discipline it depends
    on.
    """
    return f"{PREFIX}{segment}:{DIGEST_ALGORITHM}:{payload_hash(payload)}"


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    """The exact bytes a digest is taken over. Exposed for auditing, not for storage.

    A golden vector whose expected digest can only be checked by running the code it
    pins is a tautology dressed as a test. `test_fact_identity.py` pins these bytes
    literally alongside each digest, so a reader can verify the pair with `sha256sum` and
    nothing else.
    """
    return canonical_payload(payload).encode("utf-8")


def _plain(value: Any) -> Any:
    """Flatten Mappings to dicts and tuples to lists, recursively.

    Two jobs, both about route 4:

    - `json.dumps` serialises a `dict` but raises `TypeError` on any other `Mapping` —
      `MappingProxyType`, for instance, which this package uses for its registries. The
      validator inside `canonical_payload` accepts any `Mapping`, so without this a
      caller would get a bare `TypeError` from the json encoder instead of a domain
      error. (Reported upstream: `commands._reject_unhashable` admits Mappings that
      `json.dumps` then refuses.)
    - A tuple and a list serialise identically as a JSON array and read back from JSONB
      as a list, so they must hash identically. Converting here makes that true by
      construction rather than by the json encoder happening to agree.
    """
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    return value


def _required(value: str, field: str) -> str:
    """A non-blank identifier component.

    Whitespace-only is refused as well as empty: `"  "` is not a subject, and an
    identifier minted over it would be an id for nothing that nonetheless looks valid.
    """
    if not isinstance(value, str) or not value.strip():
        raise FactIdentityError(
            f"{field} is required and must be a non-blank string, got {value!r}. "
            f"These identifiers are immutable once published; an id minted over a blank "
            f"component can never be corrected, only superseded."
        )
    return value


def _member(enum_class: type[Any], value: Any, field: str) -> str:
    """Coerce to a closed-vocabulary member and return its value.

    Accepts the raw column string as well as the enum member, because the publication
    layer reads these back out of PostgreSQL as text — and refuses anything that is not a
    member, so an id cannot be minted for a predicate or kind the system has no entry
    for. `StrEnum` members serialise as their own value, so both spellings of a legal
    input produce the same digest.
    """
    try:
        return str(enum_class(value).value)
    except ValueError:
        raise FactIdentityError(
            f"{field} {value!r} is not a {enum_class.__name__} member. The vocabulary is "
            f"CLOSED (domain/enums.py): {[m.value for m in enum_class]}"
        ) from None


def _iso(day: date | None) -> str | None:
    """A civil date as `YYYY-MM-DD`, or an explicit null.

    `datetime.date`, never `datetime`. SPEC §6.1: "A date must not be fabricated into an
    exact midnight timestamp." `date.isoformat()` zero-pads the year, so the rendering is
    fixed-width and has no locale or platform sensitivity — unlike `str(float)`, which is
    why `canonical_payload` refuses floats.
    """
    if day is None:
        return None
    if not isinstance(day, date):  # pragma: no cover - mypy forbids it; data may not
        raise FactIdentityError(f"expected a date, got {type(day).__name__}: {day!r}")
    return day.isoformat()


def _canonical_id_list(
    ids: Iterable[str],
    *,
    field: str,
    minimum: int = 0,
    rationale: str = "",
) -> list[str]:
    """A sorted, deduplicated list of identifiers — the canonical form of a SET.

    SORTED because the caller's order is a query artefact. `assessment.ReadSet` sorts for
    the same reason and says so: "two readers of one unchanged dataset — a command
    transaction and a GET handler whose `conflicts` scan came back in a different heap
    order — would derive different publication ids for the same facts, which is the
    spurious-`fact_version` failure POSTGRES_PROJECTION.md §3's idempotence requirement
    exists to prevent."

    DEDUPLICATED because the target tables key on the member: `derivation_premises` and
    `conflict_members` both have composite primary keys ending in the member id, so a
    repeated member is unrepresentable in storage. A digest over a MULTISET would mint a
    different id for an input the database stores identically — route 4 one layer up.

    Sorted by `sorted()`, i.e. Python's code-point order. Not RFC 8785's UTF-16 code-unit
    order; see the module docstring. Both are total orders over these values, which are
    ASCII URNs, and self-consistency is what a content-derived id needs.
    """
    seen = {_required(member, f"{field} member") for member in ids}
    if len(seen) < minimum:
        raise FactIdentityError(
            f"{field} needs at least {minimum} distinct member(s), got {len(seen)}. {rationale}"
        )
    return sorted(seen)


# ──────────────────────────────────────────────────────────────────────────────
# 1. fact_id — the semantic proposition
# ──────────────────────────────────────────────────────────────────────────────


def _temporal_fields(temporal: TemporalExtent) -> dict[str, Any]:
    """The six temporal columns, from the three-form union. Closes collision route 2.

    `domain/temporal.py`'s three TYPES are used instead of six loose column arguments,
    and that is a deliberate reuse rather than a convenience: the openness
    biconditionals, the "no empty interval" rule and the sentinel-date refusal are all
    enforced in `DatedInterval.__post_init__`, so a self-contradictory extent cannot
    reach this function and no copy of `_temporal_columns_check`'s SQL has to live in the
    domain to keep it out. An extent that cannot be constructed cannot be minted an id.

    **`temporal_kind` is redundant given the other five, and is hashed anyway.** Under
    the three-form shape rule it is derivable: an `Observation` is the only form with
    `observed_on` set, a `DatedInterval` always has at least one of
    {`valid_from`, `start_openness`} and one of {`valid_to`, `end_openness`}, and
    `UnknownTime` has none of the five. Hashing it is not decoration, because identity
    must not depend on that rule staying true: SPEC §6.1's three forms are closed TODAY,
    and a fourth form added later must mint different ids rather than inherit the digest
    of whichever existing shape it happens to resemble.

    `observed_on` is ALWAYS present as an explicit null for the interval forms, and the
    openness fields are always present as explicit nulls for an observation — see the
    module docstring's always-present invariant. A payload that dropped its nulls would
    make the id depend on which form the caller passed rather than on the extent.
    """
    if isinstance(temporal, DatedInterval):
        return {
            "temporal_kind": TemporalKind.DATED_INTERVAL.value,
            "valid_from": _iso(temporal.valid_from),
            "valid_to": _iso(temporal.valid_to),
            # BOTH openness discriminators. ADR-0009: "when a value can be absent, the
            # absence carries its own discriminator saying WHY." Omitting `end_openness`
            # collapses `end_unknown` ("may still hold") with `ended_date_unrecorded`
            # ("definitely ended") — and only `CONTINUES` may support a current tenure,
            # so the collapse publishes one state's conclusion under the other's id.
            # Omitting `start_openness` collapses `start_contingent` (a statute whose
            # effective date is defined but not yet determined) with
            # `started_date_unrecorded` (a roster observation whose start was never
            # observed), which a derivation needing an interval start must tell apart.
            "end_openness": None if temporal.end_openness is None else temporal.end_openness.value,
            "start_openness": (
                None if temporal.start_openness is None else temporal.start_openness.value
            ),
            "observed_on": None,
        }
    if isinstance(temporal, Observation):
        return {
            "temporal_kind": TemporalKind.OBSERVED_ON.value,
            "valid_from": None,
            "valid_to": None,
            "end_openness": None,
            "start_openness": None,
            "observed_on": _iso(temporal.observed_on),
        }
    if isinstance(temporal, UnknownTime):
        return {
            "temporal_kind": TemporalKind.UNKNOWN.value,
            "valid_from": None,
            "valid_to": None,
            "end_openness": None,
            "start_openness": None,
            "observed_on": None,
        }
    assert_never(temporal)


def canonical_fact_payload(
    *,
    dataset_id: str,
    subject_id: str,
    predicate: Predicate | str,
    value_kind: ValueKind | str,
    value: str,
    qualifiers: Mapping[str, Any],
    temporal: TemporalExtent,
    via_seat_id: str | None = None,
) -> dict[str, Any]:
    """The payload a `fact_id` is the digest of. SPEC §7.2's six dimensions, plus two.

    SPEC §7.2: "A fact's identity covers dataset, subject, predicate, object/literal,
    qualifiers, and temporal extent." The two additions are the two collision routes the
    spec sentence does not mention, both verified against the live schema:

    - `value_kind`, because `fact_versions` constrains only that exactly ONE of
      `object_id` / `literal_value` is set, never WHICH — route 1.
    - `via_seat_id`, because it is a column rather than a qualifier — route 3.

    Mapping from a `fact_versions` row:

        value_kind, value = (
            (ValueKind.ENTITY, row.object_id) if row.object_id is not None
            else (ValueKind.LITERAL, row.literal_value)
        )

    `qualifiers` has NO DEFAULT, deliberately. The column defaults to `{}`, so a default
    here would be harmless-looking and is not: a caller who forgot the argument would
    silently mint the id of the no-qualifier proposition, and `HEADS` requires `via_seat`
    while `OCCUPIES` requires `capacity` (SPEC §4) — so the forgotten case is a real,
    different proposition. `via_seat_id` DOES default, because the biconditional below
    makes forgetting it for `HEADS` loud.

    `withdrawn` is NOT here, and must not be. A withdrawal appends a terminal
    `fact_versions` row that RESTATES the proposition under the SAME `fact_id` with a new
    `publication_id` (SPEC §7.4) — withdrawal is a fact about a publication, not about
    the proposition.
    """
    predicate_value = _member(Predicate, predicate, "predicate")
    value_kind_value = _member(ValueKind, value_kind, "value_kind")

    # ── The HEADS biconditional, mirrored from `only_heads_names_a_via_seat` ──────
    #
    # `CHECK ((predicate = 'HEADS') = (via_seat_id IS NOT NULL))`. Mirrored rather than
    # trusted because minting the id is the FIRST step: a caller that forgot
    # `via_seat_id` would otherwise get a plausible id, use it to build a row, and only
    # discover the problem at INSERT — by which time the id has been logged, returned in
    # a receipt, or compared against a `published_facts` pointer. The failure mode this
    # prevents is the one `fact_versions`' own comment names: the table is APPEND-ONLY,
    # "a HEADS row published without it could never be corrected, only superseded, and
    # every later fact_id for the same proposition would differ from it."
    is_heads = predicate_value == Predicate.HEADS.value
    if is_heads and via_seat_id is None:
        # `HeadsSeatMissing`, not the base class, and the message is unchanged. See the
        # class docstring: the narrowing is for the planner's catch, not a softening.
        raise HeadsSeatMissing(
            "a HEADS fact must name its via_seat_id. SPEC §7.1 R2's own output signature "
            "is `HEADS(person, organization, intersection(...), via_seat=seat, ...)`, and "
            "`fact_versions` enforces the biconditional "
            "`only_heads_names_a_via_seat`. Without it, two derivations through DIFFERENT "
            "seats collapse into one fact_id and `published_facts`' one-pointer-per-fact "
            "lets one seat's publication clobber the other's."
        )
    if via_seat_id is not None and not is_heads:
        raise FactIdentityError(
            f"{predicate_value} must not name a via_seat_id — `only_heads_names_a_via_seat` "
            f"is a BICONDITIONAL, so no predicate other than HEADS may carry one. Neither "
            f"half can drift: a non-HEADS fact with a seat would be storable only if the "
            f"constraint were weakened to an implication."
        )
    if via_seat_id is not None:
        _required(via_seat_id, "via_seat_id")

    # ── Two spellings of one seat cannot disagree ────────────────────────────────
    #
    # `PREDICATES[HEADS].required_qualifiers` still contains `via_seat` while
    # `fact_versions.via_seat_id` is now a real foreign key, so the seat can be written
    # TWICE for one fact. Nothing in the schema ties the two together. The house pattern
    # for exactly this is `published_tenures`' "the flag cannot lie about the number it
    # came from" (`exclusivity_follows_cardinality`): where one value is recorded twice,
    # a constraint keeps the copies from disagreeing. Checked only when both are present,
    # so a layer that chooses not to duplicate is unaffected.
    if not isinstance(qualifiers, Mapping):
        raise FactIdentityError(
            f"qualifiers must be a mapping (the JSONB column's shape), got "
            f"{type(qualifiers).__name__}"
        )
    duplicated_seat = qualifiers.get("via_seat")
    if duplicated_seat is not None and via_seat_id is not None and duplicated_seat != via_seat_id:
        raise FactIdentityError(
            f"the via_seat qualifier ({duplicated_seat!r}) and via_seat_id "
            f"({via_seat_id!r}) name different seats. One seat recorded twice must not "
            f"disagree with itself — the id would be minted over one spelling and the row "
            f"stored with the other."
        )

    payload: dict[str, Any] = {
        "id_kind": _FACT_SCHEMA,
        # SPEC §7.2 names the dataset first. HASHED rather than embedded: a dataset named
        # for a date would otherwise put `2024-01-01` into the id in the clear and trip
        # `fact_id_embeds_no_date_or_revision`, which has nothing to do with the dataset.
        "dataset_id": _required(dataset_id, "dataset_id"),
        "subject_id": _required(subject_id, "subject_id"),
        "predicate": predicate_value,
        # Route 1. The TAG and a SINGLE value field, never two columns with one null:
        # with two keys the kinds would be distinguishable without the tag, which would
        # make `ValueKind` decoration here. One value plus a tag means the tag is the
        # only thing doing the work, and `test_a_type_tag_separates_an_entity_reference_
        # from_a_lookalike_literal` asserts the two payloads differ in `value_kind` and
        # in nothing else.
        "value_kind": value_kind_value,
        "value": _required(value, "value"),
        # Hashed AS STORED, including a duplicated `via_seat`, so an id recomputed from a
        # row reproduces the stored one. Key order is irrelevant: `sort_keys=True` sorts
        # at every nesting level (route 4).
        "qualifiers": _plain(qualifiers),
        # Route 3.
        "via_seat_id": via_seat_id,
    }
    # Route 2.
    payload.update(_temporal_fields(temporal))
    return payload


def fact_id(
    *,
    dataset_id: str,
    subject_id: str,
    predicate: Predicate | str,
    value_kind: ValueKind | str,
    value: str,
    qualifiers: Mapping[str, Any],
    temporal: TemporalExtent,
    via_seat_id: str | None = None,
) -> str:
    """The stable semantic identity of one proposition. IMMUTABLE AFTER PUBLICATION.

    POSTGRES_PROJECTION.md §2: "`fact_id` identifies a semantic proposition, including
    its temporal extent and qualifiers. It does not contain an officeholder's display
    name, a model-run timestamp, or a graph's current revision."

    None of those three is a parameter, which is the only way to guarantee none of them
    is hashed — a value that cannot be passed cannot be included.
    `test_fact_id_takes_no_revision_name_or_timestamp` pins the parameter set, because a
    new parameter is how one of them would arrive.
    """
    return _content_id(
        FACT_SEGMENT,
        canonical_fact_payload(
            dataset_id=dataset_id,
            subject_id=subject_id,
            predicate=predicate,
            value_kind=value_kind,
            value=value,
            qualifiers=qualifiers,
            temporal=temporal,
            via_seat_id=via_seat_id,
        ),
    )


# ──────────────────────────────────────────────────────────────────────────────
# 2. publication_id — the immutable explanation snapshot
# ──────────────────────────────────────────────────────────────────────────────


def canonical_publication_payload(
    *,
    dataset_id: str,
    fact_id: str,
    publication_mode: PublicationMode | str | None,
    eligible_derivation_ids: Iterable[str],
    rule_versions: Iterable[tuple[str, str]],
    decision_ids: Iterable[str],
    disputing_conflict_ids: Iterable[str] = (),
    withdrawal_reason: str | None = None,
) -> dict[str, Any]:
    """The payload a `publication_id` is the digest of.

    POSTGRES_PROJECTION.md §2: "`publication_id` identifies an immutable explanation
    snapshot: semantic fact, eligibility/mode, eligible derivations/support, rule
    versions, and relevant decisions."

    **The revision is NOT in it, and is not a parameter.** Same paragraph: `published_facts`
    "points to the presently eligible `fact_versions`; the historical versions remain
    addressable", and SPEC §7.2 adds "Run timestamps are provenance, not semantic
    identity." An id that moved with the revision would make every republication of an
    unchanged explanation a new row — POSTGRES_PROJECTION.md §3 requires the opposite:
    "An identical seed imported with a fresh command key may write a new receipt but must
    not create duplicate domain facts/events or an unnecessary authoritative revision."
    Because the id is content-derived, re-publishing an unchanged explanation collides on
    the primary key, which is the idempotent no-op rather than a lost write.

    `dataset_id` is included even though `fact_id` already hashes it. `publication_id` is
    a GLOBAL primary key, and this function cannot verify that the `fact_id` it was handed
    was minted here — depending on another identifier's internal structure is exactly how
    `command_boundary.event_id` lost its dataset: "an id derived from
    `(epoch, revision, index)` alone therefore collides the moment two datasets in one
    database share an epoch", found by an integration test.

    `rule_versions` is included SEPARATELY from `eligible_derivation_ids` even though
    `derivation_id` hashes the rule version too. Not redundant: nothing requires a
    derivation id passed in here to be one of ours — a fixture, a legacy row or a hand-
    written explanation carries no such guarantee — and POSTGRES_PROJECTION.md §2 names
    rule versions as part of the snapshot in their own right.

    `disputing_conflict_ids` carries `AssessmentResult.disputing_conflicts`, whose own
    docstring in `domain/assessment.py` states the dependency outright: the sorted
    unresolved-conflict ids land "in `AssessmentResult.disputing_conflicts`, which the
    publication explanation carries into a content-derived `publication_id`." Defaulted
    to empty because a published fact normally has none — the reducer withholds while a
    conflict stands.

    `publication_mode` / `withdrawal_reason` mirror two live CHECK constraints:
    `only_a_live_version_has_a_publication_mode` (`(publication_mode IS NULL) = withdrawn`)
    and `a_withdrawal_states_its_reason` (`withdrawn = (withdrawal_reason IS NOT NULL)`).
    Composed, those two make mode-absence and reason-presence the same condition, which
    is enforced here. `withdrawn` itself is therefore NOT a separate hashed field: it is
    the reason's biconditional partner, so hashing the reason hashes the flag. The reason
    MUST be hashed — two different withdrawals of one fact, with the same support and the
    same decisions, would otherwise mint one `publication_id` and the second append would
    fail on the primary key.
    """
    mode_value = (
        None
        if publication_mode is None
        else _member(PublicationMode, publication_mode, "publication_mode")
    )
    if (mode_value is None) != (withdrawal_reason is not None):
        raise FactIdentityError(
            f"a publication has a mode or a withdrawal reason, never both and never "
            f"neither. Got publication_mode={publication_mode!r}, "
            f"withdrawal_reason={withdrawal_reason!r}. `fact_versions` composes "
            f"`only_a_live_version_has_a_publication_mode` with "
            f"`a_withdrawal_states_its_reason`: a withdrawn version is not publishable in "
            f"any mode, and a live version must name one."
        )
    if withdrawal_reason is not None:
        # `a_withdrawal_reason_is_not_empty`. A blank reason is the hole that CHECK was
        # added to close — "withdrawn with the reason not recorded" must not be
        # representable, or withdrawal becomes indistinguishable from a silent drop.
        _required(withdrawal_reason, "withdrawal_reason")

    versions: list[list[str]] = []
    for item in rule_versions:
        # The TYPE is checked before unpacking, and that is not pedantry. This was
        # written as a bare `rule, version = item` inside a try/except, which SILENTLY
        # MISPARSES A TWO-CHARACTER STRING: `rule, version = "R2"` succeeds with
        # rule="R", version="2", both non-blank, so a caller passing `["R2"]` instead of
        # `[("R2", "1.0.0")]` got a plausible permanent id for a rule that does not
        # exist at a version nobody wrote. Found by reading the except clause and asking
        # what else unpacks.
        if isinstance(item, str) or not isinstance(item, tuple | list) or len(item) != 2:
            raise FactIdentityError(
                f"rule_versions takes (rule_id, rule_version) PAIRS, got {item!r}. A bare "
                f"string is refused even when it has two characters, because unpacking one "
                f"would split it into a rule and a version that were never written."
            )
        rule, version = item
        versions.append([_required(rule, "rule_id"), _required(version, "rule_version")])

    return {
        "id_kind": _PUBLICATION_SCHEMA,
        "dataset_id": _required(dataset_id, "dataset_id"),
        "fact_id": _required(fact_id, "fact_id"),
        "publication_mode": mode_value,
        "withdrawal_reason": withdrawal_reason,
        "eligible_derivation_ids": _canonical_id_list(
            eligible_derivation_ids, field="eligible_derivation_ids"
        ),
        # Sorted and deduplicated for the same reason as every other set here. A pair is
        # serialised as a two-element ARRAY rather than as `"rule@version"`, so a rule id
        # containing the separator cannot be read as a different (rule, version) split.
        "rule_versions": [list(pair) for pair in sorted({tuple(pair) for pair in versions})],
        "decision_ids": _canonical_id_list(decision_ids, field="decision_ids"),
        "disputing_conflict_ids": _canonical_id_list(
            disputing_conflict_ids, field="disputing_conflict_ids"
        ),
    }


def publication_id(
    *,
    dataset_id: str,
    fact_id: str,
    publication_mode: PublicationMode | str | None,
    eligible_derivation_ids: Iterable[str],
    rule_versions: Iterable[tuple[str, str]],
    decision_ids: Iterable[str],
    disputing_conflict_ids: Iterable[str] = (),
    withdrawal_reason: str | None = None,
) -> str:
    """The immutable explanation snapshot's identity. See `canonical_publication_payload`.

    There is no `revision` parameter and there must never be one;
    `test_publication_id_takes_no_revision_parameter` is the guard, since a value that is
    not a parameter cannot be hashed.
    """
    return _content_id(
        PUBLICATION_SEGMENT,
        canonical_publication_payload(
            dataset_id=dataset_id,
            fact_id=fact_id,
            publication_mode=publication_mode,
            eligible_derivation_ids=eligible_derivation_ids,
            rule_versions=rule_versions,
            decision_ids=decision_ids,
            disputing_conflict_ids=disputing_conflict_ids,
            withdrawal_reason=withdrawal_reason,
        ),
    )


# ──────────────────────────────────────────────────────────────────────────────
# 3. derivation_id — one support path
# ──────────────────────────────────────────────────────────────────────────────


def canonical_derivation_payload(
    *,
    dataset_id: str,
    fact_id: str,
    rule_id: str,
    rule_version: str,
    premise_assertion_ids: Iterable[str],
) -> dict[str, Any]:
    """The payload a `derivation_id` is the digest of. ONE support path for one fact.

    SPEC §5.5 / §7.2: "Several eligible derivations may support the same proposition.
    Retracting one invalidates that support path. Remove institutional publication only
    if no eligible support remains." Identity over (rule, version, premises) is what makes
    "the same support path" a decidable question — re-running a rule over an unchanged
    premise set recomputes the same id, so re-derivation is an idempotent no-op instead of
    a second row that looks like independent corroboration. SPEC §5.5 is explicit that it
    is not: "Repetition of one source by multiple agents is not independent
    corroboration."

    AT LEAST ONE PREMISE IS REQUIRED. A support path with no premises is a fact supported
    by nothing — SPEC §7.3: "A system-generated claim cannot be recycled as independent
    external evidence for itself", and the `Derivation` model's own note that premises are
    foreign keys so "lineage cannot dangle". `derivation_premises` does not enforce a
    minimum, so this is the only place it is enforced.

    `fact_id` is hashed as well as the rule and premises. The narrow reading — identity
    over (rule, version, premises) alone — assumes a rule is a function, so that the same
    premises under the same rule version always conclude the same proposition. That is
    true of R2 and is not guaranteed by anything: if it ever failed, two derivations
    supporting DIFFERENT facts would share a primary key. `dataset_id` is hashed for the
    `event_id` reason given in `canonical_publication_payload`.
    """
    return {
        "id_kind": _DERIVATION_SCHEMA,
        "dataset_id": _required(dataset_id, "dataset_id"),
        "fact_id": _required(fact_id, "fact_id"),
        "rule_id": _required(rule_id, "rule_id"),
        # SPEC §7.2: "A changed ontology, policy, reducer, or graph mapping version is
        # activated explicitly and produces a new authoritative revision when its
        # published effect changes." A rule version bump over the same premises is a NEW
        # support path, not a mutation of the old one, because `derivations` records which
        # version concluded it and an immutable record cannot be re-stamped.
        "rule_version": _required(rule_version, "rule_version"),
        "premise_assertion_ids": _canonical_id_list(
            premise_assertion_ids,
            field="premise_assertion_ids",
            minimum=1,
            rationale=(
                "A support path with no premises is a fact supported by nothing. SPEC §5.5 "
                "requires that 'source lineage and assumptions survive every propagation "
                "step'; a premise-less derivation has no lineage to survive."
            ),
        ),
    }


def derivation_id(
    *,
    dataset_id: str,
    fact_id: str,
    rule_id: str,
    rule_version: str,
    premise_assertion_ids: Iterable[str],
) -> str:
    """One support path's identity. See `canonical_derivation_payload`."""
    return _content_id(
        DERIVATION_SEGMENT,
        canonical_derivation_payload(
            dataset_id=dataset_id,
            fact_id=fact_id,
            rule_id=rule_id,
            rule_version=rule_version,
            premise_assertion_ids=premise_assertion_ids,
        ),
    )


# ──────────────────────────────────────────────────────────────────────────────
# 4. conflict_id — so re-detection is a no-op  (gov_os-8im)
# ──────────────────────────────────────────────────────────────────────────────


def canonical_conflict_payload(
    *,
    dataset_id: str,
    conflict_kind: ConflictKind | str,
    member_assertion_ids: Iterable[str],
) -> dict[str, Any]:
    """The payload a `conflict_id` is the digest of. `(dataset, kind, sorted members)`.

    THE WHOLE POINT IS IDEMPOTENT RE-DETECTION, and the bug it fixes is a loop
    (gov_os-8im): `ConflictRecord.resolved` is conflict-level while the reducer demotes
    only on `unresolved_conflicts`, so after a resolution decision picks A over B, BOTH
    reduce to accepted again — the unresolved set is empty. The next publication run
    re-detects the same violation, writes a NEW `conflicts` row with a fresh random id,
    withholds both members, and the reducer demotes both again. Each cycle burns an
    authoritative revision and the resolution is never honoured.

    With the id derived from content, re-detecting an already-resolved conflict collides
    on `conflicts.id` — an idempotent no-op rather than a fresh unresolved row, so the
    resolution survives. Detection already converged; this is what makes RESOLUTION
    converge.

    `detected_at`, `detected_at_revision`, `detail` and `resolution_decision_id` are NOT
    hashed and are not parameters. The first two are provenance (SPEC §7.2: "Run
    timestamps are provenance, not semantic identity") and including either would defeat
    the entire purpose — a re-detection one revision later would mint a new id, which is
    precisely the oscillation. `resolution_decision_id` is MUTABLE (null while
    unresolved), so hashing it would change a primary key on resolution.

    AT LEAST TWO DISTINCT MEMBERS. `ConflictMember`: "Which assertions are in conflict.
    Two or more rows per conflict." One claim is not incompatible with anything, and all
    four `ConflictKind` members are inherently plural — `OCCUPANCY_EXCLUSIVITY` is two
    substantive occupants, `CARDINALITY_EXCEEDED` is more occupants than the cardinality
    permits, `CONTRADICTORY_LITERAL` is two assertions of different values, and
    `PREDICATE_CYCLE` is a cycle. The table enforces no minimum, so this is the only
    place the documented invariant holds; refusing loudly here is preferred to minting an
    id for a record that cannot mean anything.
    """
    return {
        "id_kind": _CONFLICT_SCHEMA,
        "dataset_id": _required(dataset_id, "dataset_id"),
        # SPEC §5.5's kind, from the closed vocabulary. Hashed, so two DIFFERENT
        # incompatibilities over the same pair of assertions — a cardinality excess and a
        # contradictory literal, say — are two conflicts with two review paths rather than
        # one row whose kind depends on which detector ran first.
        "conflict_kind": _member(ConflictKind, conflict_kind, "conflict_kind"),
        "member_assertion_ids": _canonical_id_list(
            member_assertion_ids,
            field="member_assertion_ids",
            minimum=2,
            rationale=(
                "`ConflictMember`: 'Which assertions are in conflict. Two or more rows per "
                "conflict.' A single claim is not incompatible with anything."
            ),
        ),
    }


def conflict_id(
    *,
    dataset_id: str,
    conflict_kind: ConflictKind | str,
    member_assertion_ids: Iterable[str],
) -> str:
    """A conflict's identity, derived so re-detection is a no-op. gov_os-8im.

    See `canonical_conflict_payload` — in particular, why `detected_at_revision` is not a
    parameter.
    """
    return _content_id(
        CONFLICT_SEGMENT,
        canonical_conflict_payload(
            dataset_id=dataset_id,
            conflict_kind=conflict_kind,
            member_assertion_ids=member_assertion_ids,
        ),
    )


# ──────────────────────────────────────────────────────────────────────────────
# 6. evidence_id — one retrieved source record's identity
# ──────────────────────────────────────────────────────────────────────────────


def canonical_evidence_payload(
    *,
    dataset_id: str,
    source_system_id: str,
    source_record_id: str,
    source_version: str,
) -> dict[str, Any]:
    """The payload an `evidence_id` is the digest of.

    THE FIELD LIST IS EXACTLY THE SCHEMA'S OWN UNIQUENESS KEY —
    `uq_evidence_records_source_record_version` is
    `(dataset_id, source_system_id, source_record_id, source_version)`. That is not a
    coincidence to be tidied away later: if the id were derived from a different field set
    than the unique constraint, two ids could collide where the constraint permits two rows,
    or two rows could be refused where the ids differ. Deriving from the constraint's own
    columns makes "the id conflicts" and "the row conflicts" the same event.

    `source_version` must be supplied and must be the version of THIS RECORD, not of the
    response that carried it. ADR-0008's design correction is explicit: "`source_version`
    must be per-record, not per-response. 250 records share one response body. Use a
    record-subtree digest." A per-response version would give every record in one page the
    same version, so a single changed record would either collide with its own predecessor
    or force 249 unchanged records to be re-stored alongside it.

    Deliberately NOT hashed: `retrieved_at`, `source_url`, `content_sha256`, `artifact_ref`,
    `excerpt` and `locator`. SPEC §7.2 — "Run timestamps are provenance, not semantic
    identity" — and the same logic covers the rest: re-retrieving an unchanged record is a
    new OBSERVATION of the same evidence (ADR-0008 §3: "Re-fetching an unchanged response
    produces a new observation of an existing artifact, not a second artifact"). Hashing
    `retrieved_at` would mint a fresh id on every poll and defeat the whole purpose.
    """
    return {
        "id_kind": _EVIDENCE_SCHEMA,
        "dataset_id": _required(dataset_id, "dataset_id"),
        "source_system_id": _required(source_system_id, "source_system_id"),
        "source_record_id": _required(source_record_id, "source_record_id"),
        "source_version": _required(source_version, "source_version"),
    }


def evidence_id(
    *,
    dataset_id: str,
    source_system_id: str,
    source_record_id: str,
    source_version: str,
) -> str:
    """One retrieved source record's identity. See `canonical_evidence_payload`."""
    return _content_id(
        EVIDENCE_SEGMENT,
        canonical_evidence_payload(
            dataset_id=dataset_id,
            source_system_id=source_system_id,
            source_record_id=source_record_id,
            source_version=source_version,
        ),
    )


# ──────────────────────────────────────────────────────────────────────────────
# 7. assertion_id — an intake claim's identity
# ──────────────────────────────────────────────────────────────────────────────


def canonical_assertion_payload(
    *,
    dataset_id: str,
    subject_id: str,
    predicate: Predicate | str,
    value_kind: ValueKind,
    value: str,
    qualifiers: Mapping[str, Any],
    temporal: TemporalExtent,
    production_method: str,
    claim_kind: str,
) -> dict[str, Any]:
    """The payload an intake `assertion_id` is the digest of.

    `canonical_fact_payload`'s field list plus the two dimensions that make a CLAIM
    distinct from the PROPOSITION it is about — SPEC §5.2's `production_method` and
    `claim_kind`. Both are hashed because they are exactly what must not be collapsed: a
    `reported_observation` and an `institutional_event` asserting the same subject,
    predicate, object and date are two different claims (SPEC §6.1 — a roster "cannot
    establish the legal appointment date"), and a `fact_id`-shaped digest would give them
    one id. ADR-0014's gate G6 makes intake write only the first; sharing an id with the
    second would make the gate unenforceable at the storage layer.

    `assessment` and `publication_mode` are NOT here, and that is the point. Neither is a
    column on `assertions`: assessment is derived from `review_decisions` and `conflicts`,
    and publication mode is granted by a decision. Hashing either would let a resubmission
    under a different disposition mint a second row for one claim — and SPEC §5.4 forbids a
    submitter assigning its own acceptance in the first place.

    EVIDENCE IS NOT HASHED. Two sources reporting the same observation are ONE claim with
    TWO `assertion_evidence` rows, not two claims — SPEC §5.5 requires "source lineage and
    assumptions survive every propagation step", and that link table is where lineage lives.
    Hashing the evidence id would split one claim per source and make a two-source
    corroboration indistinguishable from a disagreement.
    """
    return {
        **canonical_fact_payload(
            dataset_id=dataset_id,
            subject_id=subject_id,
            predicate=predicate,
            value_kind=value_kind,
            value=value,
            qualifiers=qualifiers,
            temporal=temporal,
        ),
        # AFTER the spread, not before. `canonical_fact_payload` sets its own `id_kind`,
        # so writing this first would let the spread overwrite it and mint an assertion id
        # from a payload declaring itself a fact — two id spaces sharing one domain
        # separator, which is the exact failure `_FACT_SCHEMA`'s comment describes.
        "id_kind": _ASSERTION_SCHEMA,
        "production_method": _required(production_method, "production_method"),
        "claim_kind": _required(claim_kind, "claim_kind"),
    }


def assertion_id(
    *,
    dataset_id: str,
    subject_id: str,
    predicate: Predicate | str,
    value_kind: ValueKind,
    value: str,
    qualifiers: Mapping[str, Any],
    temporal: TemporalExtent,
    production_method: str,
    claim_kind: str,
) -> str:
    """One intake claim's identity. See `canonical_assertion_payload`."""
    return _content_id(
        ASSERTION_SEGMENT,
        canonical_assertion_payload(
            dataset_id=dataset_id,
            subject_id=subject_id,
            predicate=predicate,
            value_kind=value_kind,
            value=value,
            qualifiers=qualifiers,
            temporal=temporal,
            production_method=production_method,
            claim_kind=claim_kind,
        ),
    )


# ──────────────────────────────────────────────────────────────────────────────
# 8. decision_id — one review decision's identity
# ──────────────────────────────────────────────────────────────────────────────


def canonical_decision_payload(
    *,
    dataset_id: str,
    assertion_id: str,
    decision: str,
    decision_actor_id: str,
    actor_kind: str,
    reason: str,
    publication_mode: str | None,
    supersedes_decision_id: str | None,
    policy_id: str | None,
    policy_version: str | None,
    checks: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """The payload a `review_decisions.id` is the digest of — everything the decision SAYS.

    CONTENT-DERIVED FOR THE SAME REASON `assertion_id` IS, and the table is the same shape:
    `review_decisions` is append-only with no natural key, so a random id makes recording
    the same decision twice insert a second row that nothing reports. A content-derived id
    turns "already decided" into a primary-key the writer already holds, so the second
    attempt is a SELECT that finds the row rather than a judgement about whether two rows
    mean the same thing.

    `decision_actor_id` IS hashed, and it has to be. SPEC §5.4 recognises the principal as
    part of the decision — "Human acceptance identifies the human principal" — so two
    reviewers independently accepting one assertion are TWO decisions, not one recorded
    twice. Omitting the actor would collapse them onto a single id and the second reviewer's
    decision would silently never exist. (The actor still reaches this function from the
    authenticated context rather than from a submitted field; `CommandEnvelope` has no actor
    field at all, which is SPEC §9.1's rule, and `application/review.py` cross-checks the two
    before it writes.)

    `reason` IS hashed. A decision's stated reason is part of what it says — the schema
    requires one (`a_decision_states_its_reason`) — and two accepts of one assertion for
    different recorded reasons are two decisions. The alternative, hashing only the
    disposition, would let a second recording silently keep the first reason while claiming
    to be the new decision.

    NOT HASHED, deliberately, and each omission is load-bearing:

    - **`recorded_at`.** It is provenance — SPEC §7.2: "Run timestamps are provenance, not
      semantic identity" — and hashing it would mint a new id on every re-record, which is
      the exact duplication this function exists to prevent. It is also why the column's
      value may be read from the clock: it can never move an id.
    - **`revision`.** Same argument, and worse: the revision is allocated AFTER the body
      runs (SPEC §9.2 step 5), so an id that depended on it could not be computed by the
      writer that needs it.
    - **`assessment`.** There is no such column and there must not be. SPEC §5.4: assessment
      "is derived from append-only decisions plus explicit conflict handling", so a payload
      field here would be a submitter grading its own claim — and the keyword-only signature
      means a caller cannot smuggle one in positionally either.

    `checks` arrives in the SHAPE IT IS STORED IN — `{"check": <name>, "outcome": <string>}`,
    SPEC's own fixture shape from `examples/policy-assessment.json`, which
    `application/publication.py::_checks` is the authoritative reader of. Hashing the stored
    shape rather than a reduced one means the digest covers the bytes the column holds, so a
    decision cannot be re-recorded with the same id and different recorded checks.
    """
    return {
        "id_kind": _DECISION_SCHEMA,
        "dataset_id": _required(dataset_id, "dataset_id"),
        "assertion_id": _required(assertion_id, "assertion_id"),
        "decision": _member(DecisionKind, decision, "decision"),
        "decision_actor_id": _required(decision_actor_id, "decision_actor_id"),
        "actor_kind": _member(ActorKind, actor_kind, "actor_kind"),
        "reason": _required(reason, "reason"),
        # `None` is written out rather than omitted. `canonical_payload` hashes an explicit
        # JSON null differently from an absent key on purpose (POSTGRES_PROJECTION.md §2),
        # and here the distinction is real: a decision that grants no publication mode is
        # not a decision that forgot to state one.
        "publication_mode": (
            None
            if publication_mode is None
            else _member(PublicationMode, publication_mode, "publication_mode")
        ),
        "supersedes_decision_id": (
            None
            if supersedes_decision_id is None
            else _required(supersedes_decision_id, "supersedes_decision_id")
        ),
        "policy_id": None if policy_id is None else _required(policy_id, "policy_id"),
        "policy_version": (
            None if policy_version is None else _required(policy_version, "policy_version")
        ),
        "checks": [_plain(entry) for entry in checks],
    }


def decision_id(
    *,
    dataset_id: str,
    assertion_id: str,
    decision: str,
    decision_actor_id: str,
    actor_kind: str,
    reason: str,
    publication_mode: str | None,
    supersedes_decision_id: str | None,
    policy_id: str | None,
    policy_version: str | None,
    checks: Iterable[Mapping[str, Any]],
) -> str:
    """One review decision's identity. See `canonical_decision_payload`."""
    return _content_id(
        DECISION_SEGMENT,
        canonical_decision_payload(
            dataset_id=dataset_id,
            assertion_id=assertion_id,
            decision=decision,
            decision_actor_id=decision_actor_id,
            actor_kind=actor_kind,
            reason=reason,
            publication_mode=publication_mode,
            supersedes_decision_id=supersedes_decision_id,
            policy_id=policy_id,
            policy_version=policy_version,
            checks=checks,
        ),
    )


# ──────────────────────────────────────────────────────────────────────────────
# Verification helper
# ──────────────────────────────────────────────────────────────────────────────

#: Every URN segment this module mints, for a reader that needs to recognise one without
#: parsing it as an entity. `identifiers.parse()` refuses all of them by design, and a
#: parametrised test asserts that for each member rather than for a hand-picked few.
#:
#: `FINDING_SEGMENT` WAS MISSING FROM THIS TUPLE while `finding_id` minted it, so
#: `is_content_id(finding_id(...))` answered False — a shape check that did not recognise
#: its own module's output. The omission was invisible because the two tests over this
#: tuple pass on any subset of the real segment set: a segment left out is simply never
#: checked. That is the same vacuity class `tests/README.md` records, one level up, and it
#: is why this tuple is now written as "every segment" rather than as a count.
CONTENT_ID_SEGMENTS: Final = (
    FACT_SEGMENT,
    PUBLICATION_SEGMENT,
    DERIVATION_SEGMENT,
    CONFLICT_SEGMENT,
    FINDING_SEGMENT,
    TENURE_SEGMENT,
    EVIDENCE_SEGMENT,
    ASSERTION_SEGMENT,
    DECISION_SEGMENT,
)


def is_content_id(text: str, *, segment: str | None = None) -> bool:
    """Whether `text` has the shape this module mints. A SHAPE check, not a digest check.

    Deliberately not called "validate": it cannot tell whether a digest is the right one
    for any particular payload — only recomputing the payload can do that, which is the
    audit `canonical_bytes` exists for. Useful at a boundary that must reject an entity
    URN where a fact id belongs, and vice versa.
    """
    expected = CONTENT_ID_SEGMENTS if segment is None else (segment,)
    for candidate in expected:
        head = f"{PREFIX}{candidate}:{DIGEST_ALGORITHM}:"
        if text.startswith(head):
            digest = text[len(head) :]
            return len(digest) == DIGEST_LENGTH and all(c in "0123456789abcdef" for c in digest)
    return False


# ──────────────────────────────────────────────────────────────────────────────
# 5. finding_id — a publication finding's identity
# ──────────────────────────────────────────────────────────────────────────────


def canonical_finding_payload(
    *,
    dataset_id: str,
    kind: str,
    assertion_id: str,
    detail: str,
) -> dict[str, Any]:
    """The payload a `finding_id` is the digest of. `(dataset, kind, assertion, detail)`.

    CONTENT-DERIVED FOR THE SAME REASON `conflict_id` IS: a publication pass recomputes the
    whole dataset, so the SAME finding is re-derived on every pass. With a random id each
    pass would insert a duplicate row, and a review queue that grows by its own length every
    time anything is written is a queue nobody can use.

    `detail` IS hashed, and that is a deliberate trade. It means a finding whose explanatory
    text changes — because the reducer's refusal message was reworded, say — mints a new id
    and the old row is removed as no longer re-detected. The alternative, hashing only
    `(kind, assertion_id)`, would silently keep a stale detail forever while claiming it
    described the current state. A changed explanation IS a changed finding.

    Deliberately NOT hashed: the revisions a finding was first and last seen at. Those are
    provenance — SPEC §7.2: "Run timestamps are provenance, not semantic identity" — and
    hashing either would mint a new id on every pass, which is the exact duplication this
    exists to prevent.
    """
    return {
        "id_kind": "finding_id/1",
        "dataset_id": _required(dataset_id, "dataset_id"),
        "kind": _required(kind, "kind"),
        "assertion_id": _required(assertion_id, "assertion_id"),
        "detail": _required(detail, "detail"),
    }


def finding_id(*, dataset_id: str, kind: str, assertion_id: str, detail: str) -> str:
    """One publication finding's identity. See `canonical_finding_payload`."""
    return _content_id(
        FINDING_SEGMENT,
        canonical_finding_payload(
            dataset_id=dataset_id, kind=kind, assertion_id=assertion_id, detail=detail
        ),
    )


# ──────────────────────────────────────────────────────────────────────────────
# 6. tenure_id — a published tenure ROW's surrogate key
# ──────────────────────────────────────────────────────────────────────────────


def canonical_tenure_payload(*, dataset_id: str, fact_id: str) -> dict[str, Any]:
    """The payload a `tenure_id` is the digest of. `(dataset, fact)` and nothing else.

    `published_tenures` is a CURRENT-STATE PROJECTION of the published occupancy facts —
    one row per published `OCCUPIES` fact that has a representable range. Its `id` is a
    surrogate key: nothing references it, it is not projected into Neo4j, and it carries no
    semantics of its own. So why derive it at all, rather than minting a uuid4 the way
    `test_schema_integration.py`'s fixtures do?

    **Because the application has to find the row again to rebuild it.** The exclusion
    constraint on `published_tenures` is NOT DEFERRABLE, so a publication pass that changes
    a tenure must DELETE the old row before INSERTing the new one — and the table has no
    `fact_id` column, so without a derived id the only route from a published fact back to
    its tenure row is a join through `publication_id`. That join is wrong in a way that is
    easy to miss: `publication_id` changes whenever the EXPLANATION changes, while the
    tenure must also be rebuilt when it does NOT — a seat whose `cardinality` is corrected
    from 1 to 8 leaves `publication_id` untouched (cardinality is not part of fact identity)
    and yet every one of that seat's tenure rows is now wrong about
    `exclusivity_enforced`, which is the flag the exclusion constraint's WHERE keys on
    (gov_os-m2y.6.9). Deriving the id from the PROPOSITION makes the row addressable across
    both kinds of change.

    `fact_id` rather than `publication_id` for the same reason the diff is keyed that way:
    there is one tenure per proposition, not one per explanation of it.

    NOT HASHED, deliberately: the seat, the person, the capacity, the range, the cardinality
    and the revision. Every one of them is a column that a republication may legitimately
    change while the row keeps its identity — and an id that moved with them would make the
    DELETE unable to find the row it is meant to replace, which is the exact failure this
    function exists to prevent.
    """
    return {
        "id_kind": _TENURE_SCHEMA,
        "dataset_id": _required(dataset_id, "dataset_id"),
        "fact_id": _required(fact_id, "fact_id"),
    }


def tenure_id(*, dataset_id: str, fact_id: str) -> str:
    """One `published_tenures` row's surrogate key. See `canonical_tenure_payload`."""
    return _content_id(
        TENURE_SEGMENT, canonical_tenure_payload(dataset_id=dataset_id, fact_id=fact_id)
    )
