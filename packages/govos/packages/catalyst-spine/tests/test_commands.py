"""The command envelope, hashing, and the idempotency decision — SPEC §9.1.

These are the rules most expensive to get wrong, because a broken one DUPLICATES
institutional facts rather than failing loudly: a retry that hashes differently gets a
409 and a client re-submits under a new key, so one nomination becomes two. All of it
is pure, so it is property-tested here without a database; the transaction that applies
a command is covered in `test_command_boundary_integration.py`.
"""

from __future__ import annotations

import inspect
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy.exc import DBAPIError

from catalyst_spine.application.command_boundary import (
    DomainEventDraft,
    Mutation,
    event_id,
    is_retryable,
)
from catalyst_spine.domain.commands import (
    CommandEnvelope,
    CommandKind,
    Disposition,
    PayloadError,
    Receipt,
    canonical_payload,
    decide,
    next_revision,
    payload_hash,
)
from catalyst_spine.domain.enums import CommitState, GraphVisibility
from catalyst_spine.domain.identifiers import IdentifierError, parse

#: JSON values the canonicaliser must accept. Deliberately excludes floats — see
#: `test_a_float_is_refused_rather_than_serialised`.
_SCALARS = st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=40))
_PAYLOADS = st.dictionaries(
    st.text(min_size=1, max_size=20),
    st.recursive(
        _SCALARS,
        lambda children: st.one_of(
            st.lists(children, max_size=4),
            st.dictionaries(st.text(min_size=1, max_size=12), children, max_size=4),
        ),
        max_leaves=12,
    ),
    max_size=6,
)


def _envelope(**overrides: Any) -> CommandEnvelope:
    base: dict[str, Any] = {
        "command_id": "urn:catalyst:gov-os:command:test:one",
        "dataset_id": "federal",
        "dataset_epoch": "00000000-0000-4000-8000-000000000001",
        "kind": CommandKind.RECORD_ASSERTION,
        "payload": {"subject": "x"},
    }
    return CommandEnvelope(**{**base, **overrides})


# ──────────────────────────────────────────────────────────────────────────────
# Canonical hashing
# ──────────────────────────────────────────────────────────────────────────────


@given(_PAYLOADS)
def test_key_order_does_not_change_the_hash(payload: dict[str, Any]) -> None:
    """A legitimate retry must hash identically however the payload was built.

    If construction order leaked into the hash, the same logical command submitted
    twice would look like two different payloads and the second would get a 409 —
    turning SPEC §9.1's idempotency guarantee into a trap that punishes correct clients.
    """
    reversed_order = dict(reversed(list(payload.items())))
    assert payload_hash(payload) == payload_hash(reversed_order)


def test_an_explicit_null_is_not_an_omitted_field() -> None:
    """POSTGRES_PROJECTION.md §2: "An explicit JSON null literal is not confused with
    SQL NULL or an omitted object field."

    In this domain that distinction is the whole project. `{"valid_to": null}` says the
    end was considered and is absent; `{}` says nothing was said about it. Hashing them
    the same would make "we looked and there is no end date" and "we never looked" the
    same command — which is `end_openness`'s collapse, one layer up.
    """
    assert payload_hash({"valid_to": None}) != payload_hash({})


def test_a_nested_difference_changes_the_hash() -> None:
    """Depth must not hide a change, or a retry could carry different content at depth
    and still replay the original receipt — committing nothing while reporting success.
    """
    assert payload_hash({"a": {"b": 1}}) != payload_hash({"a": {"b": 2}})


def test_a_float_is_refused_rather_than_serialised() -> None:
    """Floats cannot hash stably and nothing here needs one.

    `repr` is platform-sensitive at the edges, `NaN`/`Infinity` are not JSON at all, and
    `1.0` would hash differently from `1` while meaning the same thing. Dates are dates,
    counts are integers, and SPEC §5.3 forbids manufacturing a numerical confidence — so
    refusing is strictly better than picking a serialisation.
    """
    # Matched on the ACTIONABLE part of the message, not on the word "float". The
    # generic "has no canonical JSON form" fallback also contains "float", so a loose
    # match passed even with the dedicated branch disabled — and the fallback does not
    # tell an author what to use instead, which is the only reason the branch exists.
    with pytest.raises(PayloadError, match="Use an integer, a string, or an ISO date"):
        payload_hash({"confidence": 0.95})
    with pytest.raises(PayloadError, match=r"payload\.a\[0\]"):
        payload_hash({"a": [1.5]})


def test_a_non_json_type_is_refused_with_its_path() -> None:
    """The path is in the message because a payload is nested and "some value is wrong"
    is not actionable.
    """
    with pytest.raises(PayloadError, match=r"payload\.when"):
        payload_hash({"when": object()})


def test_a_non_string_key_is_refused() -> None:
    with pytest.raises(PayloadError, match="non-string key"):
        payload_hash({1: "a"})


def test_the_canonical_form_has_no_padding() -> None:
    """Byte-stability, asserted on the bytes rather than on a round-trip.

    A parser cannot see whitespace, so every test that decodes the JSON back would pass
    with padded separators — and two byte-different encodings of one payload hash
    differently, which is the failure mode this guards.
    """
    assert canonical_payload({"b": 1, "a": [1, 2]}) == '{"a":[1,2],"b":1}'


@given(_PAYLOADS)
def test_the_hash_is_lowercase_sha256(payload: dict[str, Any]) -> None:
    """The schema CHECKs `^[0-9a-f]{64}$`, so a different digest or case would be
    rejected at INSERT — after the command body has already run.
    """
    digest = payload_hash(payload)
    assert len(digest) == 64
    assert digest == digest.lower()
    assert all(c in "0123456789abcdef" for c in digest)


# ──────────────────────────────────────────────────────────────────────────────
# The idempotency decision — SPEC §9.1
# ──────────────────────────────────────────────────────────────────────────────


def test_no_stored_receipt_proceeds() -> None:
    assert decide(None, _envelope()) is Disposition.PROCEED


def test_the_same_payload_replays() -> None:
    envelope = _envelope()
    assert decide(envelope.payload_hash, envelope) is Disposition.REPLAY


def test_a_changed_payload_conflicts() -> None:
    """SPEC §9.1: "Reusing a key with a different payload returns `409 Conflict`."

    Not "overwrite" and not "ignore". Either would let one idempotency key mean two
    different mutations, and a client that reused a key by mistake would get silent
    success for work that never happened — or for different work than it asked for.
    """
    assert decide("0" * 64, _envelope()) is Disposition.CONFLICT


def test_the_decision_cannot_see_the_revision_precondition() -> None:
    """SPEC §9.1: "A replay checks its receipt **before** an obsolete revision
    precondition."

    Asserted STRUCTURALLY — `decide()` takes no revision argument at all, so the order
    cannot be got wrong by rearranging lines. If the precondition were evaluated first, a
    retry arriving after another writer advanced the dataset would report a conflict for
    a command that had already committed, and the client would either loop or re-submit
    under a fresh key and duplicate the work.

    The behavioural half of this — that a stale precondition really does replay against a
    live database — is `test_a_replay_outranks_a_stale_revision_precondition`.
    """
    parameters = set(inspect.signature(decide).parameters)
    assert parameters == {"stored_payload_hash", "incoming"}, (
        f"decide() takes {sorted(parameters)}. It must not receive the dataset's current "
        f"revision or an expected_revision — the ordering guarantee is enforced by that "
        f"absence."
    )


# ──────────────────────────────────────────────────────────────────────────────
# Revision allocation — SPEC §9.2 step 5
# ──────────────────────────────────────────────────────────────────────────────


@given(st.integers(min_value=0, max_value=10_000))
def test_a_no_op_allocates_no_revision(current: int) -> None:
    """POSTGRES_PROJECTION.md §3: an identical replay "must not create duplicate domain
    facts/events or an **unnecessary authoritative revision**."

    An import that finds everything already present has done its job. If it bumped the
    revision anyway, every replay would make the projector believe it was behind and the
    change feed would grow without any change in it.
    """
    assert next_revision(current, state_changed=False) == current


@given(st.integers(min_value=0, max_value=10_000))
def test_a_mutation_allocates_exactly_one_revision(current: int) -> None:
    assert next_revision(current, state_changed=True) == current + 1


def test_a_negative_revision_is_refused() -> None:
    with pytest.raises(PayloadError, match="cannot be negative"):
        next_revision(-1, state_changed=True)


# ──────────────────────────────────────────────────────────────────────────────
# The receipt — SPEC §9.3
# ──────────────────────────────────────────────────────────────────────────────


def test_a_committed_receipt_must_carry_its_revision() -> None:
    with pytest.raises(PayloadError, match="must carry its revision"):
        Receipt(
            command_id="c",
            dataset_id="d",
            dataset_epoch="e",
            commit_state=CommitState.COMMITTED,
            committed_revision=None,
        )


def test_a_no_op_receipt_must_not_carry_one() -> None:
    """The other direction, and it is the one that matters operationally: a no-op that
    reported a revision would make an idempotent replay indistinguishable from a real
    mutation to anything reading receipts.
    """
    with pytest.raises(PayloadError, match="no-op allocates no revision"):
        Receipt(
            command_id="c",
            dataset_id="d",
            dataset_epoch="e",
            commit_state=CommitState.NO_OP,
            committed_revision=7,
        )


@given(
    st.integers(min_value=1, max_value=10_000),
    st.lists(st.text(min_size=1, max_size=12), max_size=4),
)
def test_a_receipt_round_trips_exactly(revision: int, ids: list[str]) -> None:
    """A replay returns the ORIGINAL bytes, rebuilt from storage.

    SPEC §9.3: "This receipt is stable across retries; do not recompute a different
    response because graph lag changed." Round-tripping exactly is what makes returning
    the stored body equivalent to returning the original — if `from_json` lost a field,
    a replay would return something that merely looked similar.
    """
    # Every id tuple is populated, and each with DISTINCT content. FOUND BY MUTATION:
    # the first version set only `entity_ids` and `event_ids`, so `from_json` silently
    # dropping `publication_ids` round-tripped `()` to `()` and passed — the untested
    # field was exactly the one a replay would have lost. Distinct prefixes also catch
    # a copy-paste cross-wire (`entity_ids=...["publication_ids"]`), which identical
    # tuples cannot.
    receipt = Receipt(
        command_id="urn:catalyst:gov-os:command:test:one",
        dataset_id="federal",
        dataset_epoch="00000000-0000-4000-8000-000000000001",
        commit_state=CommitState.COMMITTED,
        committed_revision=revision,
        entity_ids=tuple(f"ent-{i}" for i in ids),
        publication_ids=tuple(f"pub-{i}" for i in ids),
        event_ids=tuple(f"evt-{i}" for i in ids),
    )
    assert Receipt.from_json(receipt.to_json()) == receipt


def test_a_receipt_can_never_promise_graph_visibility() -> None:
    """SPEC §9.3: `graph_visibility` is `not_guaranteed`, and there is no other value.

    Enforced by the ENUM having one member rather than by a default, so no code path can
    set it to something reassuring. "A projection timeout never changes a committed
    command into a failed mutation" — and the inverse holds too: a fast projection must
    not change a receipt into a promise, because the receipt is returned before the
    projector has been consulted at all.
    """
    assert list(GraphVisibility) == [GraphVisibility.NOT_GUARANTEED]
    receipt = Receipt(
        command_id="c",
        dataset_id="d",
        dataset_epoch="e",
        commit_state=CommitState.NO_OP,
        committed_revision=None,
    )
    assert receipt.to_json()["graph_visibility"] == "not_guaranteed"


def test_the_envelope_carries_no_actor() -> None:
    """SPEC §9.1: "Validate authenticated identity rather than trusting an arbitrary
    `actor_id` field."

    The actor is supplied by the boundary from the authenticated context. Because it is
    not a field here, a submitter cannot name itself AND the boundary cannot forget to
    pass one — `execute()` requires it as a keyword argument.
    """
    fields = set(CommandEnvelope.__dataclass_fields__)
    assert not fields & {"actor_id", "actor", "principal", "user", "submitted_by"}, (
        f"CommandEnvelope gained an actor field: {sorted(fields)}. A submitter must not "
        f"be able to name itself."
    )


@pytest.mark.parametrize("missing", ["command_id", "dataset_id", "dataset_epoch"])
def test_the_envelope_requires_its_identity(missing: str) -> None:
    with pytest.raises(PayloadError, match=missing):
        _envelope(**{missing: ""})


def test_a_negative_expected_revision_is_refused() -> None:
    with pytest.raises(PayloadError, match="expected_revision"):
        _envelope(expected_revision=-1)


# ──────────────────────────────────────────────────────────────────────────────
# Mutation and event drafting
# ──────────────────────────────────────────────────────────────────────────────


def test_a_no_op_cannot_emit_events() -> None:
    """SPEC §9.4 puts "ordered outbox records for ACTUAL semantic changes" in the feed.

    The public feed is consumed. An event for a change that did not happen is a false
    notification, and no downstream consumer can distinguish it from a real one — which
    is precisely the "the roster changed" / "the member left" conflation ADR-0014 exists
    to prevent, arriving by a different route.
    """
    with pytest.raises(ValueError, match="no-op emitted events"):
        Mutation(state_changed=False, events=(DomainEventDraft(event_type="spine.x.y.v1"),))


def test_a_mutation_with_no_events_is_allowed() -> None:
    """Not every state change is a semantic change worth notifying. Requiring an event
    would push authors to invent one.
    """
    assert Mutation(state_changed=True).events == ()


# ──────────────────────────────────────────────────────────────────────────────
# Event identity
# ──────────────────────────────────────────────────────────────────────────────


def test_an_event_id_is_derived_from_its_feed_position() -> None:
    """Deterministic rather than generated.

    A retry that reaches the same position produces the same id, so the UNIQUE
    constraint on `(dataset_id, dataset_epoch, revision, event_index)` catches a
    double-write. With random ids, two rows at the same position would differ in id and
    the constraint would be the only thing standing between the feed and a duplicate —
    this makes them agree.
    """
    assert event_id("federal", "epoch-1", 7, 0) == ("urn:catalyst:gov-os:event:federal:epoch-1:7:0")
    assert event_id("federal", "epoch-1", 7, 0) == event_id("federal", "epoch-1", 7, 0)
    assert event_id("federal", "epoch-1", 7, 1) != event_id("federal", "epoch-1", 7, 0)


def test_an_event_id_includes_the_dataset() -> None:
    """A REGRESSION TEST for a real bug: the first version omitted `dataset_id`.

    `domain_events.event_id` is the PRIMARY KEY, so it is globally unique, while the
    positional UNIQUE constraint is per DATASET. An id derived from
    `(epoch, revision, index)` alone collides the moment two datasets in one database
    share an epoch — and POSTGRES_PROJECTION.md §2 anticipates exactly that: "Use
    consistent dataset references even though the immediate deployment is
    single-dataset." A derived id has to be at least as specific as the constraint it
    is meant to agree with.

    Found by an integration test whose two fixtures created different datasets under one
    epoch and hit `duplicate key value violates unique constraint "pk_domain_events"`.
    """
    assert event_id("federal", "e", 1, 0) != event_id("demo", "e", 1, 0)


def test_an_event_id_does_not_parse_as_an_entity() -> None:
    """An event is not an institutional entity and must not be resolvable as one.

    SPEC §3.4 keeps display IDs in their own namespace for the same reason; this is the
    operational-record equivalent. `parse()` refuses it on the segment count, so an
    event id cannot be mistaken for something the graph should contain.
    """
    with pytest.raises(IdentifierError):
        parse(event_id("federal", "00000000-0000-4000-8000-000000000001", 1, 0))


# ──────────────────────────────────────────────────────────────────────────────
# Retry classification — SPEC §9.2
# ──────────────────────────────────────────────────────────────────────────────


class _Orig:
    def __init__(self, sqlstate: str | None) -> None:
        self.sqlstate = sqlstate


def _dbapi_error(sqlstate: str | None) -> DBAPIError:
    return DBAPIError("stmt", {}, _Orig(sqlstate))  # type: ignore[arg-type]


@pytest.mark.parametrize("sqlstate", ["40001", "40P01"], ids=["serialization", "deadlock"])
def test_serialization_and_deadlock_are_retryable(sqlstate: str) -> None:
    """SPEC §9.2: "Retry serialization/deadlock failures with the same command identity."""
    assert is_retryable(_dbapi_error(sqlstate))


@pytest.mark.parametrize(
    "sqlstate",
    ["23505", "23514", "42501", "23503", None],
    ids=["unique", "check", "append-only", "fk", "unknown"],
)
def test_ordinary_failures_are_not_retryable(sqlstate: str | None) -> None:
    """SPEC §9.2: "ordinary validation/conflict errors are not transient retries."

    `42501` is the one worth naming: it is what the append-only trigger raises. Retrying
    it would loop forever against a prohibition that is structural, and the loop would
    look like a slow database rather than a rejected write.
    """
    assert not is_retryable(_dbapi_error(sqlstate))


def test_a_non_database_error_is_not_retryable() -> None:
    """A bug in a command body must surface, not be retried three times."""
    assert not is_retryable(ValueError("a bug in the body"))
