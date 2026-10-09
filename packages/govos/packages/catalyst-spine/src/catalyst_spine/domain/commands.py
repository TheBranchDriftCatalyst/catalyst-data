"""The command envelope, canonical hashing, and the idempotency decision — SPEC §9.1.

Pure. No connection, no clock, no entropy source. The transaction that applies a
command lives in `application.command_boundary`; everything here is a function of its
arguments, which is what lets the idempotency rules be property-tested without a
database — and they are the rules most expensive to get wrong, because a broken one
duplicates institutional facts rather than failing loudly.

SPEC §9.1's three-way behaviour, which this module decides:

    "The same key and canonical payload return the original committed receipt.
    Reusing a key with a different payload returns `409 Conflict`. A replay checks
    its receipt **before** an obsolete revision precondition."

That last clause is an ORDERING requirement and it is easy to miss. A retry arriving
after someone else has advanced the dataset would fail its `expected_revision` check
if the precondition were evaluated first — so the caller would see a conflict for a
command that already committed, and a naive client would retry forever or, worse,
re-submit under a new key and duplicate the work. `decide()` enforces the order by
returning REPLAY before any precondition is consulted.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from catalyst_spine.domain.enums import CommitState, GraphVisibility


class CommandKind(StrEnum):
    """What a command can be. Closed, because the boundary dispatches on it.

    SPEC §9.1: "Seed import, manual editing, fixture replay, later Dagster ingestion,
    and MCP tools call the same typed application services." One enum, one boundary —
    an adapter that wanted its own write path would have to add a member here, in a
    reviewed diff, rather than opening a second door.
    """

    SEED_IMPORT = "seed_import"
    RECORD_ASSERTION = "record_assertion"
    RECORD_DECISION = "record_decision"
    RECORD_OCCUPANT = "record_occupant"
    ACTIVATE_CONFIGURATION = "activate_configuration"
    RECORD_INGESTION_BATCH = "record_ingestion_batch"


class PayloadError(ValueError):
    """A payload that cannot be canonically hashed. Raised before any database work."""


class CommandRefused(Exception):
    """A command that will not be applied. NOT a transient failure; never retried.

    SPEC §9.2: "ordinary validation/conflict errors are not transient retries." A
    client that retries one of these is in a loop, so the type distinction is the
    contract rather than a convention.
    """


class CommandConflict(CommandRefused):
    """Same idempotency key, different payload. HTTP 409."""


class RevisionPrecondition(CommandRefused):
    """`expected_revision` does not match. HTTP 409, and the current revision is told."""


class EpochMismatch(CommandRefused):
    """The command names a different database lineage than the one it reached.

    POSTGRES_PROJECTION.md §2: "do not compare revisions from unrelated epochs as
    though they were a single timeline." A restored or reset database gets a new
    epoch, so a command built against the old one must be refused rather than applied
    at a revision number that means something else now.
    """


# ──────────────────────────────────────────────────────────────────────────────
# Canonical payload hashing
# ──────────────────────────────────────────────────────────────────────────────


def canonical_payload(payload: Mapping[str, Any]) -> str:
    """Serialise a payload to the exact bytes its hash is taken over.

    Three properties, each load-bearing for idempotency:

    1. **Deterministic.** Sorted keys and no whitespace padding, so two structurally
       identical payloads produce identical bytes regardless of construction order. If
       they did not, a legitimate retry would read as a different payload and get a
       409 — turning idempotency into a trap.
    2. **`null` is not absence.** POSTGRES_PROJECTION.md §2: "An explicit JSON null
       literal is not confused with SQL NULL or an omitted object field."
       `{"end_date": null}` and `{}` hash DIFFERENTLY, because the first states that
       the field was considered and left empty while the second says nothing — and in
       this domain that is the difference between a recorded unknown and an omission.
    3. **No floats.** Rejected rather than serialised. Float repr is
       platform-sensitive at the edges, `NaN`/`Infinity` are not JSON at all, and
       `1.0` versus `1` would hash differently while meaning the same thing. Nothing
       in this domain needs one: dates are dates, counts are integers, and a
       confidence that cannot be calibrated must not be invented as a number anyway
       (SPEC §5.3).
    """
    _reject_unhashable(payload, path="payload")
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _reject_unhashable(value: Any, *, path: str) -> None:
    """Walk the payload and refuse anything that cannot hash stably."""
    if isinstance(value, bool) or value is None or isinstance(value, int | str):
        return
    if isinstance(value, float):
        raise PayloadError(
            f"{path} is a float ({value!r}). Floats are refused in command payloads: "
            f"repr is platform-sensitive, NaN and Infinity are not JSON, and 1.0 would "
            f"hash differently from 1 while meaning the same. Use an integer, a string, "
            f"or an ISO date."
        )
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise PayloadError(f"{path} has a non-string key {key!r}")
            _reject_unhashable(item, path=f"{path}.{key}")
        return
    if isinstance(value, list | tuple):
        for index, item in enumerate(value):
            _reject_unhashable(item, path=f"{path}[{index}]")
        return
    raise PayloadError(
        f"{path} is {type(value).__name__}, which has no canonical JSON form. "
        f"Convert it at the API boundary, where the conversion is visible."
    )


def payload_hash(payload: Mapping[str, Any]) -> str:
    """The lowercase sha256 of the canonical payload. 64 hex characters.

    This is the value `command_receipts.payload_hash` stores and the only thing
    compared on a retry. The payload itself is deliberately NOT stored for comparison:
    a receipt is returned to callers, and echoing a whole payload back would widen
    what a replay discloses for no benefit.
    """
    return hashlib.sha256(canonical_payload(payload).encode("utf-8")).hexdigest()


# ──────────────────────────────────────────────────────────────────────────────
# The envelope and the receipt
# ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class CommandEnvelope:
    """Everything SPEC §9.1 requires a command to carry.

    `actor_id` is deliberately absent. SPEC §9.1: "Validate authenticated identity
    rather than trusting an arbitrary `actor_id` field." The actor is supplied by the
    boundary from the authenticated context, so a submitter cannot name itself — and
    because it is not a field here, it cannot be forgotten either.
    """

    command_id: str
    dataset_id: str
    dataset_epoch: str
    kind: CommandKind
    payload: Mapping[str, Any] = field(default_factory=dict)

    #: An optimistic-lock precondition on the POSTGRESQL revision, not the graph's.
    #: SPEC §9.1: "`expected_revision` refers to PostgreSQL, not the graph revision."
    #: None means "no precondition", which is correct for an idempotent import and
    #: wrong for an operator edit — the API layer decides which commands require it.
    expected_revision: int | None = None

    def __post_init__(self) -> None:
        for name in ("command_id", "dataset_id", "dataset_epoch"):
            if not getattr(self, name):
                raise PayloadError(f"{name} is required")
        if self.expected_revision is not None and self.expected_revision < 0:
            raise PayloadError("expected_revision cannot be negative")

    @property
    def payload_hash(self) -> str:
        return payload_hash(self.payload)


@dataclass(frozen=True, slots=True)
class Receipt:
    """The durable, immutable result. SPEC §9.3's response shape.

    `graph_visibility` is always `not_guaranteed` and there is no field that could
    ever say otherwise. SPEC §9.3: "This receipt is stable across retries; do not
    recompute a different response because graph lag changed... A projection timeout
    never changes a committed command into a failed mutation." Projection progress is
    a separate query, and keeping it out of this type is what makes that structural
    rather than remembered.
    """

    command_id: str
    dataset_id: str
    dataset_epoch: str
    commit_state: CommitState
    committed_revision: int | None
    entity_ids: tuple[str, ...] = ()
    publication_ids: tuple[str, ...] = ()
    event_ids: tuple[str, ...] = ()
    graph_visibility: GraphVisibility = GraphVisibility.NOT_GUARANTEED

    def __post_init__(self) -> None:
        # SPEC §9.2 step 5: a revision is allocated "for an actual authoritative
        # mutation". A no-op that carried one would mean every idempotent seed replay
        # burned a revision, and the change feed would grow without any change.
        if self.commit_state is CommitState.COMMITTED and self.committed_revision is None:
            raise PayloadError("a committed receipt must carry its revision")
        if self.commit_state is CommitState.NO_OP and self.committed_revision is not None:
            raise PayloadError("a no-op allocates no revision")

    def to_json(self) -> dict[str, Any]:
        """The stored and returned body. Stable field order for byte-identical replay."""
        return {
            "command_id": self.command_id,
            "dataset_id": self.dataset_id,
            "dataset_epoch": self.dataset_epoch,
            "commit_state": self.commit_state.value,
            "committed_revision": self.committed_revision,
            "graph_visibility": self.graph_visibility.value,
            "entity_ids": list(self.entity_ids),
            "publication_ids": list(self.publication_ids),
            "event_ids": list(self.event_ids),
        }

    @classmethod
    def from_json(cls, body: Mapping[str, Any]) -> Receipt:
        """Rebuild a receipt from its stored body, for replay.

        Round-trips exactly, so a replay returns the ORIGINAL bytes rather than a
        freshly computed response that merely looks similar.
        """
        return cls(
            command_id=str(body["command_id"]),
            dataset_id=str(body["dataset_id"]),
            dataset_epoch=str(body["dataset_epoch"]),
            commit_state=CommitState(body["commit_state"]),
            committed_revision=body["committed_revision"],
            entity_ids=tuple(body.get("entity_ids") or ()),
            publication_ids=tuple(body.get("publication_ids") or ()),
            event_ids=tuple(body.get("event_ids") or ()),
            graph_visibility=GraphVisibility(body["graph_visibility"]),
        )


# ──────────────────────────────────────────────────────────────────────────────
# The idempotency decision
# ──────────────────────────────────────────────────────────────────────────────


class Disposition(StrEnum):
    """What the boundary should do with an arriving command."""

    PROCEED = "proceed"
    REPLAY = "replay"
    CONFLICT = "conflict"


def decide(stored_payload_hash: str | None, incoming: CommandEnvelope) -> Disposition:
    """SPEC §9.1's three-way rule. The whole of idempotency, as one function.

    - no stored receipt            → PROCEED
    - stored hash == incoming hash → REPLAY (return the original receipt)
    - stored hash != incoming hash → CONFLICT (409)

    THE PRECONDITION IS NOT CONSULTED HERE, and that is the point. SPEC §9.1: "A
    replay checks its receipt before an obsolete revision precondition." If the order
    were reversed, a retry arriving after another writer advanced the dataset would
    fail its `expected_revision` check and report a conflict for a command that had
    already committed — and a client would then either retry forever or re-submit
    under a fresh key and duplicate the work. The boundary therefore calls `decide()`
    first and only checks `expected_revision` on the PROCEED path.
    """
    if stored_payload_hash is None:
        return Disposition.PROCEED
    return (
        Disposition.REPLAY if stored_payload_hash == incoming.payload_hash else Disposition.CONFLICT
    )


def next_revision(current: int, *, state_changed: bool) -> int:
    """SPEC §9.2 step 5: allocate "for an actual authoritative mutation" only.

    An idempotent import that finds everything already present changes nothing, so it
    must not advance the revision. POSTGRES_PROJECTION.md §3: "An identical seed
    imported with a fresh command key may write a new receipt but must not create
    duplicate domain facts/events or an **unnecessary authoritative revision**."
    """
    if current < 0:
        raise PayloadError("a dataset revision cannot be negative")
    return current + 1 if state_changed else current
