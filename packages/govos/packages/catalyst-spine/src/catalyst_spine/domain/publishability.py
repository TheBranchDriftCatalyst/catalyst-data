"""Which publication modes a claim kind may be ACCEPTED at — SPEC §5.2, §5.4, §7.3.

# WHY THIS MODULE EXISTS AT ALL

`claim_kind` was, until this module, read NOWHERE. Verified by grep over
`packages/catalyst-spine/src` and `packages/catalyst-spine/tests`: the only occurrences
were the generated enum CHECK on `assertions` (`claims.py`, and its migration), one
comment in `assessment.py`, and two test fixtures that merely populate the column. No
module branched on it.

So the following sequence was legal end to end:

    assertion(claim_kind = forecast)
      + review_decision(accept, publication_mode = institutional)
      -> assessment.reduce(...) -> Assessment.ACCEPTED, mode = institutional
      -> R1 "an eligible, accepted assertion produces a fact in its permitted
         publication mode" (SPEC §7.1)
      -> fact_versions row

and `fact_versions` has no `issue_time`, no `target_event`, no `horizon` and no
`resolution` column (verified against `infrastructure/db/models/meaning.py`), nor any
`claim_kind` column — so the published forecast would be byte-for-byte indistinguishable
from a published observation, and the kind would be unrecoverable from the fact. That is
precisely what SPEC §7.3 forbids:

    "Keep forecasts distinct from observations: include issue time, target event,
    horizon, and eventual resolution. Reaching the forecast date does not prove the
    predicted event occurred. Do not persist provisional or forecast occupancy as a
    normal institutional `OCCUPIES` edge."
    — SPEC §7.3

# WHY IT IS NOT IN THE REDUCER

`assessment.ReadSet` deliberately excludes `claim_kind`:

    "`production_method` / `claim_kind` — these shape which decision a POLICY may write.
    Reading them here would let the reducer re-litigate a decision already made, and
    would mean an LLM-extracted claim could never be institutional, which SPEC §5.2
    explicitly permits."

That exclusion is right, and it is defensible ONLY if the check lives somewhere else.
It did not. This module is that somewhere else, and nothing here is called from the
reducer: the gate belongs at **decision intake** (SPEC §5.4 — "publication_mode ...
determined by policy, not by the submitting agent", which is where policy is evaluated)
and again at **R1 eligibility**, belt to its braces. Both call sites are outside this
file's territory; see the handoff report.

# THE DEFAULT DIRECTION IS REFUSAL

ADR-0012 §1, whose rule generalises past layer names:

    "A missing layer is a definition-time hard error, never a default. This is the
    single most important line in this ADR: upstream's defaulting-to-`raw` is the
    mechanism that produced an accidental layer and three assets silently writing to
    it."

So `ADMISSIBLE_MODES` is checked for totality over `ClaimKind` AT IMPORT
(`check_total_over_claim_kinds`), a `ClaimKind` with no row is an ImportError rather than
a permissive default, and a non-member reaching the gate raises `UngatedClaimKind` rather
than being waved through.

# THE TABLE, AND THE AUTHORITY FOR EACH ROW

| claim_kind | institutional | exploratory | forecast | review_only |
|---|---|---|---|---|
| `reported_observation` | yes | yes | no | yes |
| `institutional_event`  | yes | yes | no | yes |
| `interpretation`       | **no** | yes | no | yes |
| `hypothesis`           | **no** | yes | no | yes |
| `forecast`             | **no** | **no** | deferred → raises | yes |

**It is a SET per row, not a ceiling.** A ceiling ("the strongest mode this kind may
reach") would presume a total order over all four modes, and there is none: `forecast` is
not weaker or stronger than `institutional`, it is a different kind of statement about
the world. See `MODE_LADDER`, which is a **partial** order over exactly two modes for the
same reason.

`review_only` is admissible for every kind, and that universality is safe for one
specific reason: **it is the row that grants no publication.** `review_only` "publishes
nothing by name" (gov_os-3m1), so admitting it everywhere cannot be the source of a
fabricated fact, and refusing it somewhere would mean a claim of that kind could not even
be kept under review — leaving `reject` as the only disposition, which destroys the
claim rather than shelving it. A universal row that *granted* publication would be the
hole this module exists to close.

`forecast` admits only the `forecast` mode and `review_only`. Not `exploratory`: an
exploratory `fact_versions` row for a forecast carries none of §7.3's four required
fields either, so it would be indistinguishable from an exploratory row for a hypothesis
— the distinction §7.3 demands is forecast-versus-observation, and `publication_mode`
does not carry it. And the `forecast` mode itself is **deferred, not permitted**:
`require_admissible` raises `ForecastPublicationDeferred` naming gov_os-3m1. The deferral
is stated rather than encoded as an absence, because an absence would be
indistinguishable from the different claim "a forecast may never be published".

`interpretation` and `hypothesis` stop at `exploratory` on the spec's own words:

    "Accepting a hypothesis for exploratory display does not make it institutional fact."
    — SPEC §5.2
    "Store evaluated extractor/policy versions and evidence, and leave unresolved
    interpretation in review/exploratory state."
    — SPEC §5.4

SPEC §7.3 does allow an interpretation to gain institutional standing — "New
institutional eligibility requires an explicit acceptance/promotion policy with adequate
evidence—not extra inference hops" — but note what is promoted: eligibility acquired with
*adequate evidence*, which is a new assertion carrying that evidence at a publishable
kind, not a mode upgrade stamped on the interpretation itself. The restrictive reading is
taken deliberately: a wrong refusal here is recoverable by appending an assertion, while a
wrong permission publishes an interpretation as institutional fact with nothing in
`fact_versions` to mark it as one.

## `reported_observation` is the interesting row, and it says YES to institutional

The guardrails pull the other way at first reading. ADR-0014 G6: a roster difference
"enters as claim_kind = reported_observation. NEVER institutional_event." G9: "§7.3 — no
inference hop promotes an observation to a tenure." SPEC §6.1: "A roster observation can
establish 'reported occupant as of this observation.' It cannot establish the legal
appointment date or the beginning of the person's tenure."

But what those forbid is an observation becoming a **tenure** — an `OCCUPIES` edge, an
`occupied` status, a fabricated `valid_from`. They do not forbid the institutional view
from carrying the honest, dated statement that a named source reported something. SPEC
§5.4 affirms exactly that statement's standing: "A source can establish 'the organization
reports X' without establishing every underlying claim as objectively true." And two
places require it to be publishable:

- SPEC §6.2's `occupancy_status` vocabulary contains `reported_occupied` as a value
  distinct from `occupied`. If `reported_observation` could not publish institutionally,
  `reported_occupied` would be unreachable in the institutional view — and SPEC §5.2 says
  "P0 defaults to the institutional view; the advanced overlays are deferred." Dead
  vocabulary in the only shipping view.
- SPEC §7.1 R2: "An observation produces **at most a reported leadership summary**." At
  most *a summary* — not nothing.

**The isolation that keeps an observation off a tenure is carried by the PREDICATE and the
TEMPORAL FORM, not by the publication mode.** `predicates.PREDICATES` already enforces it:
`REPORTED_OCCUPANT` has `temporal_forms = {observed_on}` ("this predicate cannot express
an interval, which is what makes 'the page listed them on this date' unable to become
'they served from this date'"), while `OCCUPIES` excludes `observed_on` entirely. Asking
the mode gate to do that job would not prevent the promotion G9 forbids — a promotion is a
predicate change — it would only delete honest reported data from the default view.

**DEPENDENCY, NAMED BECAUSE THIS ROW RESTS ON IT.** The arrow
`claim_kind → admissible predicate` does **not** exist anywhere yet, so an assertion with
`claim_kind = reported_observation`, `predicate = OCCUPIES`, `temporal_kind =
dated_interval` is constructible today, and this row would let it publish institutionally
as a tenure. That is a second, separate hole, filed as **gov_os-7w2** and not closed here
— closing it means a claim-kind-to-predicate table enforced at the same two call sites, not
a narrower row in this one. `test_publishability.py` pins the registry half of the
dependency so that if `REPORTED_OCCUPANT` ever stops being observation-only, this row's
justification fails loudly instead of quietly becoming untrue.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType

from catalyst_spine.domain.enums import ClaimKind, PublicationMode

#: The bead deferring `publication_mode = forecast`. Named in the refusal message rather
#: than described, so a caller hitting the wall is handed the ticket: SPEC §7.3's four
#: required fields (issue time, target event, horizon, resolution) have no columns in
#: `fact_versions`, so there is nowhere to put them yet.
FORECAST_DEFERRAL_BEAD = "gov_os-3m1"

#: The bead for the missing `claim_kind → predicate` arrow that the
#: `reported_observation → institutional` row depends on. See the module docstring.
PREDICATE_GATE_BEAD = "gov_os-7w2"


# ──────────────────────────────────────────────────────────────────────────────
# Refusals
# ──────────────────────────────────────────────────────────────────────────────


class PublishabilityRefused(Exception):
    """Base for every refusal here, so decision intake can convert any of them into one
    `CommandRefused` with the message intact.

    **NEVER `except PublishabilityRefused: pass`.** The base exists to RE-RAISE under
    another name, not to discard. Every subclass means a write was about to happen that
    would have published something the spec forbids, and this project's worst available
    failure mode is a finding that is silently not reported — a swallowed refusal is
    indistinguishable from an admissible claim.
    """


class InadmissibleClaimKind(PublishabilityRefused):
    """The table says this claim kind may not be accepted at this mode."""


class ForecastPublicationDeferred(PublishabilityRefused):
    """`publication_mode = forecast` is DEFERRED, and the deferral refuses rather than omits.

    The alternative — quietly dropping forecast-mode publications — was rejected because
    it is unobservable: the caller cannot tell "deferred, come back when gov_os-3m1
    lands" from "published, nothing to see". gov_os-3m1's acceptance criterion states it
    directly: "An explicit refusal when a forecast-mode publication is requested, naming
    this bead - never a silent omission."
    """


class UngatedClaimKind(PublishabilityRefused):
    """A value reached the gate that `ADMISSIBLE_MODES` has no row for.

    Unreachable for a real `ClaimKind` member — `check_total_over_claim_kinds` runs at
    import — so this fires for a bare string or a look-alike object. It refuses rather
    than returning an empty set or a permissive default, per ADR-0012 §1: "a missing
    layer is a definition-time hard error, never a default."
    """


class IncomparableMode(PublishabilityRefused):
    """Two publication modes were compared that the ladder does not order.

    `MODE_LADDER` covers `exploratory` and `institutional` only. Asking whether
    `forecast` is stronger than `institutional` has no answer, and inventing one is how
    a forecast would come to win a "strongest standing accept" comparison.
    """


# ──────────────────────────────────────────────────────────────────────────────
# The table
# ──────────────────────────────────────────────────────────────────────────────

_INSTITUTIONAL = PublicationMode.INSTITUTIONAL
_EXPLORATORY = PublicationMode.EXPLORATORY
_FORECAST = PublicationMode.FORECAST
_REVIEW_ONLY = PublicationMode.REVIEW_ONLY

_TABLE: dict[ClaimKind, frozenset[PublicationMode]] = {
    # SPEC §6.2's `reported_occupied` and §7.1 R2's "at most a reported leadership
    # summary" require this to be publishable; the observation-versus-tenure isolation is
    # the predicate's job (`REPORTED_OCCUPANT`, `observed_on` only), not the mode's.
    # See the module docstring, and gov_os-7w2 for the arrow that is still missing.
    ClaimKind.REPORTED_OBSERVATION: frozenset({_INSTITUTIONAL, _EXPLORATORY, _REVIEW_ONLY}),
    # "what a source asserts happened", with effective time and evidence. The one kind
    # whose whole purpose is institutional publication.
    ClaimKind.INSTITUTIONAL_EVENT: frozenset({_INSTITUTIONAL, _EXPLORATORY, _REVIEW_ONLY}),
    # SPEC §5.4: "leave unresolved interpretation in review/exploratory state."
    ClaimKind.INTERPRETATION: frozenset({_EXPLORATORY, _REVIEW_ONLY}),
    # SPEC §5.2: "Accepting a hypothesis for exploratory display does not make it
    # institutional fact."
    ClaimKind.HYPOTHESIS: frozenset({_EXPLORATORY, _REVIEW_ONLY}),
    # SPEC §7.3. Neither institutional nor exploratory: a `fact_versions` row at either
    # mode carries none of §7.3's four required fields. `_FORECAST` is listed because the
    # forecast mode is the one place a forecast COULD go — and `require_admissible` then
    # refuses it as deferred (gov_os-3m1) rather than letting the listing read as
    # permission.
    ClaimKind.FORECAST: frozenset({_FORECAST, _REVIEW_ONLY}),
}


def check_total_over_claim_kinds(table: Mapping[ClaimKind, frozenset[PublicationMode]]) -> None:
    """Refuse a table that does not cover every `ClaimKind`. Run at import, below.

    ADR-0012 §1: "a missing layer is a definition-time hard error, never a default." The
    direction matters — a kind absent from the table must FAIL, never fall through to
    "publishable at anything" (which is the bug this module fixes) and never to
    "publishable at nothing" either, which would be a silent functional outage.

    A public function rather than an inline loop so the guard itself is testable with a
    deliberately incomplete table. A guard that has never been seen to fire is not a
    guard; three in this repo passed while checking nothing (SESSION_STATUS.md gotcha 1).

    `__members__.values()` rather than iteration: enum iteration SKIPS ALIASES, and this
    repo has a recorded case of a duplicate-value check that could not fail for exactly
    that reason.
    """
    missing = {member for member in ClaimKind.__members__.values() if member not in table}
    if missing:
        raise ImportError(
            f"ADMISSIBLE_MODES has no row for ClaimKind "
            f"{sorted(m.value for m in missing)}. ADR-0012 §1: 'a missing layer is a "
            f"definition-time hard error, never a default.' Decide the row from SPEC "
            f"§5.2/§5.4/§7.3 and write it down — defaulting would make the new kind "
            f"publishable at every mode, which is gov_os-m2y.6.4 reintroduced."
        )
    unknown = set(table) - set(ClaimKind.__members__.values())
    if unknown:
        raise ImportError(
            f"ADMISSIBLE_MODES has rows for non-ClaimKind keys {sorted(map(str, unknown))}. "
            f"A ghost row is dead policy that still answers `admits()`."
        )


check_total_over_claim_kinds(_TABLE)

#: The closed mapping. Read-only, with `frozenset` values, so neither the table nor a row
#: can be widened at runtime — the same discipline as `predicates.PREDICATES`. A mutable
#: policy table is a policy table a request handler can edit.
ADMISSIBLE_MODES: Mapping[ClaimKind, frozenset[PublicationMode]] = MappingProxyType(_TABLE)

#: The modes that actually write a `fact_versions` row. R1 publishes at these two only.
#:
#: `review_only` is excluded because it "publishes nothing by name"; `forecast` is
#: excluded because it is deferred (gov_os-3m1) — and `publishes_a_fact_version` RAISES
#: for it rather than reporting `False`, so the deferral cannot be mistaken for a decided
#: "no".
PUBLISHING_MODES: frozenset[PublicationMode] = frozenset({_INSTITUTIONAL, _EXPLORATORY})

#: The mode ladder, weakest FIRST. A **partial** order over exactly the two R1 modes.
#:
#: Written out as a sequence rather than derived from `PublicationMode`'s declaration
#: order, and the two disagree: the enum declares `institutional` first, so
#: `list(PublicationMode).index(mode)` as a rank would make `exploratory` the stronger of
#: the two and silently publish an exploratory accept over an institutional one. A test
#: pins the disagreement so that shortcut cannot creep back in.
#:
#: `forecast` and `review_only` are deliberately ABSENT, not ranked last. Ranking them
#: would answer "is a forecast stronger than an institutional fact?" — a question with no
#: meaning — and a total order over all four is how a forecast would win a comparison it
#: should never have entered (gov_os-3m1: "'strongest mode wins' presumes a total order:
#: institutional > exploratory holds, and neither forecast nor review_only fits it").
MODE_LADDER: tuple[PublicationMode, ...] = (_EXPLORATORY, _INSTITUTIONAL)

_RANK: Mapping[PublicationMode, int] = MappingProxyType(
    {mode: index for index, mode in enumerate(MODE_LADDER)}
)


# ──────────────────────────────────────────────────────────────────────────────
# The gate
# ──────────────────────────────────────────────────────────────────────────────


def admissible_modes(claim_kind: ClaimKind) -> frozenset[PublicationMode]:
    """The modes this claim kind may be accepted at, per the table alone.

    Includes `forecast` for `ClaimKind.FORECAST`, which `require_admissible` then refuses
    as deferred. The table states POLICY; the deferral states what is IMPLEMENTED, and
    collapsing the two would lose the distinction between "a forecast may never be
    published" and "a forecast has nowhere to be published yet".
    """
    try:
        return ADMISSIBLE_MODES[claim_kind]
    except (KeyError, TypeError) as exc:
        raise UngatedClaimKind(
            f"No publishability row for {claim_kind!r}. ADR-0012 §1: a missing row is a "
            f"hard error, never a default — so this refuses rather than returning an "
            f"empty or permissive set."
        ) from exc


def require_admissible(claim_kind: ClaimKind, mode: PublicationMode) -> None:
    """THE GATE. Refuse unless `claim_kind` may be accepted at `mode` TODAY.

    Called at decision intake — SPEC §5.4 puts policy there, and `publication_mode` is
    "determined by policy, not by the submitting agent" — and again in R1 eligibility.
    Twice on purpose: intake catches the decision as it is written, R1 catches the rows
    already in the table from before this gate existed.

    The two refusals are checked in this order so each reason is reachable and distinct:
    `(hypothesis, forecast)` is an INADMISSIBLE KIND ("a hypothesis is not a forecast"),
    not a deferral, and reporting it as a deferral would send a design error to a
    waiting-on-schema queue. Only `ClaimKind.FORECAST` at `PublicationMode.FORECAST`
    reaches the deferral, because that is the only pair the table admits.
    """
    permitted = admissible_modes(claim_kind)
    if mode not in permitted:
        raise InadmissibleClaimKind(
            f"claim_kind={_name(claim_kind)} may not be accepted at "
            f"publication_mode={_name(mode)}. Admissible: "
            f"{sorted(m.value for m in permitted)}. "
            f"SPEC §5.2/§5.4/§7.3 — see catalyst_spine.domain.publishability for the "
            f"authority behind this row. The decision is refused rather than downgraded: "
            f"silently writing a weaker mode than the policy asked for would hide a "
            f"policy bug behind a working-looking publication."
        )
    # `==`, NOT `is`. The rest of this package compares enum members with `is`
    # (`assessment.py`: `accept.actor_kind is ActorKind.POLICY_SERVICE`) and that is fine
    # where a miss means a withheld grant. Here a miss means a GRANT: `PublicationMode` is
    # a `StrEnum`, so the bare string "forecast" satisfies `mode not in permitted` above
    # by hash equality and would then slip past an identity check — the forecast would
    # publish, which is the entire defect this module closes. First version of this
    # function used `is`; a test now pins the string form.
    if mode == _FORECAST:
        raise ForecastPublicationDeferred(
            f"publication_mode=forecast is deferred ({FORECAST_DEFERRAL_BEAD}). SPEC §7.3: "
            f"'Keep forecasts distinct from observations: include issue time, target "
            f"event, horizon, and eventual resolution.' fact_versions has no column for "
            f"any of the four, so a row written there would be indistinguishable from a "
            f"published observation. Refused rather than omitted, so the gap is visible."
        )


def admits(claim_kind: ClaimKind, mode: PublicationMode) -> bool:
    """Whether this claim kind may be accepted at this mode TODAY. The gate, as a boolean.

    DEFINED IN TERMS OF `require_admissible` ON PURPOSE, so the two can never disagree.
    An earlier draft had `admits` read the table directly, which made
    `admits(ClaimKind.FORECAST, PublicationMode.FORECAST)` return `True` while the gate
    refused the same pair — a footgun exactly the shape of the defect this module closes,
    since `if admits(k, m): write_fact(...)` would have published the forecast.

    So the policy table and the implemented answer are two NAMED views, not one function
    with two readings: `admissible_modes()` is what policy permits (forecast included),
    `admits()` is what may be written today (forecast excluded, deferred by gov_os-3m1).

    `UngatedClaimKind` deliberately PROPAGATES rather than becoming `False`. A claim kind
    with no row is a definition error (ADR-0012 §1), and reporting it as an ordinary "not
    admitted" would hide it inside a perfectly normal-looking refusal.
    """
    try:
        require_admissible(claim_kind, mode)
    except (InadmissibleClaimKind, ForecastPublicationDeferred):
        return False
    return True


def publishes_a_fact_version(mode: PublicationMode) -> bool:
    """Whether publishing at `mode` writes a `fact_versions` row.

    `True` for the two R1 modes, `False` for `review_only` — which "publishes nothing by
    name" and is therefore a legitimate terminal state, not an error.

    RAISES for `forecast`. Returning `False` there would be a lie of the exact shape this
    module exists to prevent: a deferred capability reported as a decided negative, after
    which a forecast accept looks successfully handled and nothing is written or said.
    """
    # `==` rather than `is`, for the reason recorded in `require_admissible`.
    if mode == _FORECAST:
        raise ForecastPublicationDeferred(
            f"publication_mode=forecast is deferred ({FORECAST_DEFERRAL_BEAD}); whether it "
            f"writes a fact_versions row is undecided until SPEC §7.3's issue time, target "
            f"event, horizon and resolution have columns. Answering False would report a "
            f"deferral as a decision."
        )
    return mode in PUBLISHING_MODES


# ──────────────────────────────────────────────────────────────────────────────
# The mode ladder — a PARTIAL order
# ──────────────────────────────────────────────────────────────────────────────


def mode_rank(mode: PublicationMode) -> int:
    """This mode's strength, or refuse. Higher is stronger. Only `MODE_LADDER` is ranked."""
    try:
        return _RANK[mode]
    except (KeyError, TypeError) as exc:
        raise IncomparableMode(
            f"{_name(mode)} has no rank. MODE_LADDER orders only "
            f"{[m.value for m in MODE_LADDER]} — institutional is stronger than "
            f"exploratory, and nothing else is comparable. forecast is a different kind "
            f"of statement about the world, not a stronger or weaker one "
            f"({FORECAST_DEFERRAL_BEAD}); review_only publishes nothing, so it is not on "
            f"the same axis at all."
        ) from exc


def is_stronger(mode: PublicationMode, than: PublicationMode) -> bool:
    """Strict comparison on the ladder. Raises `IncomparableMode` for an unranked operand."""
    return mode_rank(mode) > mode_rank(than)


def strongest_mode(modes: Iterable[PublicationMode]) -> PublicationMode | None:
    """The strongest of `modes`, `None` if empty, `IncomparableMode` if any is unranked.

    `None` for empty input is the withholding default — no standing accept, no mode, and
    the caller must treat that as "publishes nothing". It is deliberately not an
    exception: `assessment.reduce` already returns `publication_mode=None` for exactly
    this situation and R1 refuses it there.
    """
    ranked = sorted(modes, key=mode_rank)
    return ranked[-1] if ranked else None


def strongest_publishable_mode(
    claim_kind: ClaimKind, accepted_modes: Iterable[PublicationMode]
) -> PublicationMode | None:
    """The mode R1 should publish `claim_kind` at, given the modes of its standing accepts.

    SPEC §5.2 permits one assertion to stand accepted at several modes ("An LLM-extracted
    explicit statement can be institutionally publishable... Accepting a hypothesis for
    exploratory display does not make it institutional fact"), and §7.1 R1 publishes "a
    fact in its permitted publication mode" — so when both stand, the institutional one
    is the one to publish.

    Every mode is put through `require_admissible` FIRST, and an inadmissible one RAISES
    rather than being filtered out. Filtering would be the silent failure: a stored accept
    at a mode this kind may not reach is a defect upstream (intake should have refused it,
    or predates this gate), and skipping it would publish the remaining weaker mode as
    though nothing were wrong. `review_only` passes the gate and is then dropped, because
    it publishes nothing by name — that one is not a defect.

    Returns `None` when nothing publishable stands. Pairs with `assessment.reduce`, which
    answers one mode at a time: call it per mode, collect the modes that reduced to
    `accepted`, and hand them here.
    """
    modes = tuple(accepted_modes)
    for mode in modes:
        require_admissible(claim_kind, mode)
    return strongest_mode(mode for mode in modes if mode in PUBLISHING_MODES)


def _name(value: object) -> str:
    """`.value` when it has one, `repr` otherwise — so a refusal message about a bare
    string or a look-alike object still reads, instead of raising inside the raise.
    """
    inner = getattr(value, "value", None)
    return inner if isinstance(inner, str) else repr(value)
