"""Ordered diffs of explicitly public counters, flags and finite status vocabularies."""

from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Annotated, Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

Label = Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]{0,79}$")]
Scalar = bool | Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)] | Label
Rule = type[int] | type[bool] | tuple[str, ...]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


class Change(_Frozen):
    before: Scalar
    after: Scalar


class GraphEvent(_Frozen):
    version: int = Field(ge=1, le=1)
    sequence: int = Field(ge=1, le=2**53 - 1)
    node: Label
    added: Mapping[Label, Scalar]
    changed: Mapping[Label, Change]
    removed: Mapping[Label, Scalar]

    @model_validator(mode="after")
    def freeze_fields(self) -> "GraphEvent":
        if len(self.added.keys() | self.changed.keys() | self.removed.keys()) != (
            len(self.added) + len(self.changed) + len(self.removed)
        ):
            raise ValueError("Overlapping graph diff")
        for key in ("added", "changed", "removed"):
            object.__setattr__(self, key, MappingProxyType(dict(getattr(self, key))))
        return self

    @field_serializer("added", "removed")
    def values(self, values: Mapping[str, Scalar]) -> dict[str, Scalar]:
        return dict(values)

    @field_serializer("changed")
    def changes(self, values: Mapping[str, Change]) -> dict[str, Change]:
        return dict(values)


class GraphTimeline:
    """Single-writer observer. Supply a complete snapshot after each graph step."""

    def __init__(self, *, fields: Mapping[str, Rule]) -> None:
        if not fields:
            raise ValueError("Specify public graph fields")
        for rule in fields.values():
            if (
                rule is not int
                and rule is not bool
                and not (isinstance(rule, tuple) and rule and all(type(v) is str for v in rule))
            ):
                raise ValueError("Use int, bool or explicit status choices")
        self._fields = dict(sorted(fields.items()))
        self._events: list[GraphEvent] = []
        self._state: dict[str, Scalar] = {}

    @property
    def events(self) -> tuple[GraphEvent, ...]:
        return tuple(self._events)

    @property
    def state(self) -> dict[str, Scalar]:
        return self._state.copy()

    def record(self, node: str, snapshot: Mapping[str, object]) -> GraphEvent:
        current: dict[str, Scalar] = {}
        for key, rule in self._fields.items():
            if key not in snapshot:
                continue
            value = snapshot[key]
            # noqa keeps the three accepted value shapes as separate, readable branches.
            # `ruff check --fix` otherwise collapses them (SIM114) into one 161-character
            # boolean, in the one module this package exists to generalize.
            if type(value) is str and isinstance(rule, tuple) and value in rule:  # noqa: SIM114
                current[key] = value
            elif type(value) is bool and rule is bool:  # noqa: SIM114
                current[key] = value
            elif type(value) is int and rule is int:
                current[key] = value
            else:
                raise ValueError("Invalid graph projection value")
        previous = self._state
        event = GraphEvent(
            version=1,
            sequence=len(self._events) + 1,
            node=node,
            added={k: v for k, v in current.items() if k not in previous},
            changed={
                k: Change(before=previous[k], after=v) for k, v in current.items() if k in previous and previous[k] != v
            },
            removed={k: v for k, v in previous.items() if k not in current},
        )
        self._state = current
        self._events.append(event)
        return event

    def replay(self, events: Iterable[GraphEvent | Mapping[str, Any]]) -> dict[str, Scalar]:
        """Validate an entire timeline from empty. Replace current state only on success."""
        fresh = GraphTimeline(fields=self._fields)
        for raw in events:
            event = GraphEvent.model_validate(raw)
            projected = fresh.state
            for key in event.removed:
                projected.pop(key, None)
            projected.update(event.added)
            projected.update({k: v.after for k, v in event.changed.items()})
            actual = fresh.record(event.node, projected)
            # Compare scalar types as well as values (True == 1 in Python).
            if (
                actual != event
                or any(type(previous) is not type(actual.removed[k]) for k, previous in event.removed.items())
                or any(type(change.before) is not type(actual.changed[k].before) for k, change in event.changed.items())
            ):
                raise ValueError("Inconsistent graph history")
        self._events, self._state = fresh._events, fresh._state
        return self.state


class _Store(Protocol):
    def insert(self, run_id: str, seq: int, kind: str, payload: dict[str, Any]) -> None: ...


def append_event(store: _Store, run_id: str, event: GraphEvent, *, seq: int | None = None) -> None:
    """Mirror a projection to catalyst_langgraph.persistence.event_store.EventStore."""
    store.insert(
        run_id,
        event.sequence - 1 if seq is None else seq,
        "graph_state",
        {"type": "graph_state", "node_name": event.node, **event.model_dump(mode="json")},
    )
