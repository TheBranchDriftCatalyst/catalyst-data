"""Pure, conservative structured API comparisons. Never accepts a baseline."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Literal

from catalyst_data_sdk import AssetModel


class ComparisonPolicy(AssetModel):
    version: str = "1"
    # JSON pointer patterns: '*' matches exactly one segment.
    volatile_paths: tuple[str, ...] = ()
    closed_objects: tuple[str, ...] = ()
    allow_added_fields: bool = True


class Difference(AssetModel):
    path: str
    kind: Literal["added", "removed", "type_changed", "value_changed", "invalid_json"]
    compatible: bool = False


class ComparisonResult(AssetModel):
    status: Literal["passed", "warning", "failed"]
    differences: tuple[Difference, ...] = ()
    policy_version: str


def matches(pattern: str, path: str) -> bool:
    expected, actual = pattern.split("/"), path.split("/")
    return len(expected) == len(actual) and all(a == b or a == "*" for a, b in zip(expected, actual, strict=True))


def pointer(parent: str, key: str) -> str:
    return parent + "/" + key.replace("~", "~0").replace("/", "~1")


def _walk(before: object, after: object, path: str, policy: ComparisonPolicy) -> list[Difference]:
    if type(before) is not type(after):
        return [Difference(path=path, kind="type_changed")]
    if isinstance(before, dict) and isinstance(after, dict):
        return _objects(before, after, path, policy)
    if isinstance(before, list) and isinstance(after, list):
        if len(before) != len(after):
            return [Difference(path=path, kind="value_changed")]
        return [
            change
            for index, (left, right) in enumerate(zip(before, after, strict=True))
            for change in _walk(left, right, pointer(path, str(index)), policy)
        ]
    if any(matches(pattern, path) for pattern in policy.volatile_paths):
        return []
    equal = before == after
    if isinstance(before, Decimal) and isinstance(after, Decimal):
        equal = before.as_tuple() == after.as_tuple()
    return [] if equal else [Difference(path=path, kind="value_changed")]


def _objects(before: dict, after: dict, path: str, policy: ComparisonPolicy) -> list[Difference]:
    changes = []
    closed = any(matches(pattern, path) for pattern in policy.closed_objects)
    for key in sorted(before.keys() | after.keys()):
        location = pointer(path, key)
        if key not in after:
            changes.append(Difference(path=location, kind="removed"))
        elif key not in before:
            changes.append(Difference(path=location, kind="added", compatible=policy.allow_added_fields and not closed))
        else:
            changes.extend(_walk(before[key], after[key], location, policy))
    return changes


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number")


def compare_json(before: bytes, after: bytes, policy: ComparisonPolicy = ComparisonPolicy()) -> ComparisonResult:
    try:
        left = json.loads(before, parse_float=Decimal, object_pairs_hook=_object, parse_constant=_invalid_constant)
        right = json.loads(after, parse_float=Decimal, object_pairs_hook=_object, parse_constant=_invalid_constant)
        differences = _walk(left, right, "", policy)
    except (ValueError, UnicodeError, RecursionError):
        differences = [Difference(path="", kind="invalid_json")]
    status: Literal["passed", "warning", "failed"] = (
        "failed" if any(not item.compatible for item in differences) else "warning" if differences else "passed"
    )
    return ComparisonResult(status=status, differences=tuple(differences), policy_version=policy.version)
