"""The rule-artifact loader, its artifacts, and the construction scan ADR-0009 requires.

────────────────────────────────────────────────────────────────────────────────────────
READ THIS BEFORE TRUSTING THE SCAN. The AST scan in this file is a TRIPWIRE, not a
guarantee. It is a syntactic check over one package's own source, and a syntactic check
cannot decide what a string contains.

WHAT ACTUALLY CARRIES THE SECURITY LOAD IS THE OTHER TWO THINGS:

  1. **the digest check** — `loader.load` compares the bytes of the artifact on disk
     against `rule_registry.artifact_digest` and refuses on any difference. SQL that
     nobody registered cannot execute through `load()`, however it was produced;
  2. **the exact-parameter-set assertion** — `loader.run` requires the supplied
     parameter names to equal the artifact's own declared set, in BOTH directions, so a
     filter that silently disappeared from an artifact becomes a refusal instead of a
     wider query with a plausible answer.

WHAT THE SCAN CANNOT SEE, stated so nobody mistakes a green run for a proof:

  * a string constructed in a DIFFERENT package and passed in. The scan reads only
    `catalyst_spine/infrastructure/rules/**.py`;
  * a method reached dynamically — `getattr(s, name)(...)`, `operator.add`,
    `functools.reduce`, `str.join` fetched as a first-class function, `bytearray`
    mutation, `io.StringIO`;
  * `codecs`, `textwrap`, `locale` or any other library call that returns a new string;
  * `eval`/`exec`/`compile` reached as an attribute (`builtins.eval(...)`). They are
    banned as bare names only, which is a correction rather than an oversight — see
    `BANNED_BUILTINS`;
  * anything built at runtime from data — including a value read out of the database.

ADR-0009 asks for a check that "bans f-strings, `.format()`, and string concatenation
anywhere in the rule-loading path". That is what this implements, extended to the
bypasses the naive form misses (`.join`, `.replace`, `string.Template`), with the
honest limits above. A labelled partial guard is useful. An UNLABELLED one is this
project's named worst failure mode — a finding silently not reported, indistinguishable
from a clean result — which is precisely why this paragraph is at the top of the file
rather than in a commit message.

THE SCAN HAS NO EXEMPTION LIST, AND THAT SHAPED THE CODE RATHER THAN THE CHECK. A naive
version of this scan bans the loader's own filename construction, because
`{rule_id}.{rule_version}.sql` is an f-string. The fix was not to exempt it: `catalog`
resolves an artifact by ENUMERATING the packaged `artifacts/` directory and comparing
each entry's decomposed name against the requested tuple, so no path is built from
caller input at all — which also makes path traversal impossible rather than merely
refused. The same discipline removed the other place a formatted string was natural:
every exception in `rules/errors.py` carries a CONSTANT reason plus structured `args`.

Two independent reasons a positional carve-out ("constructions inside a `raise` are
fine") was rejected even though it is sound: it is one more rule the scan can get subtly
wrong while still reporting success, and the code it would have permitted is worse — a
constant reason is byte-identical in every log line and greppable, and the values arrive
as attributes a caller can branch on.
────────────────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import ast
import hashlib
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import pytest
from sqlalchemy import Connection, text

from catalyst_spine.domain.commands import CommandRefused
from catalyst_spine.infrastructure import rules
from catalyst_spine.infrastructure.db import migrate
from catalyst_spine.infrastructure.rules import catalog, errors, loader

# ──────────────────────────────────────────────────────────────────────────────
# What this package is expected to ship
# ──────────────────────────────────────────────────────────────────────────────

#: The bind parameters each artifact DECLARES, written out here rather than read from the
#: artifact. This is the whole point of the regression: the test states the intent and
#: SQLAlchemy reports the reality, so a typo in the `.sql` file is a failing test rather
#: than a silent change of meaning. Adding an artifact without adding a row here fails
#: `test_every_packaged_artifact_has_a_declared_parameter_set`, so a new artifact cannot
#: arrive uncovered.
DECLARED_PARAMETERS: Final[Mapping[tuple[str, str], frozenset[str]]] = {
    ("r1_publication", "v1"): frozenset({"dataset_id", "eligible_assertion_ids"}),
}

#: R1's output signature. Fact identity per SPEC §7.2 — "dataset, subject, predicate,
#: object/literal, qualifiers, and temporal extent" — plus the premise id ADR-0009's
#: Decision item 2 requires ("Every rule emits support tuples carrying premise IDs").
R1_COLUMNS: Final = (
    "assertion_id",
    "dataset_id",
    "subject_id",
    "predicate",
    "object_id",
    "literal_value",
    "qualifiers",
    "temporal_kind",
    "valid_from",
    "valid_to",
    "end_openness",
    "start_openness",
    "observed_on",
)

#: The package's own source tree, resolved through the imported module rather than by
#: path arithmetic from this file — so moving either one is caught instead of silently
#: scanning nothing.
#:
#: `__path__`, not `__file__`. An implicit namespace package has `__file__ is None`, and
#: this was written as `Path(rules.__file__).parent`: deleting `rules/__init__.py` then
#: raised a TypeError at COLLECTION time, so the named test for that defect never ran and
#: the whole module errored out with a message about argument types. `__path__` is
#: present for regular and namespace packages alike, which keeps the failure attributable
#: to the test that describes it.
RULES_PACKAGE_DIR: Final = Path(next(iter(rules.__path__))).resolve()

DATASET: Final = "test"
EPOCH: Final = "00000000-0000-4000-8000-000000000001"
OTHER_DATASET: Final = "demo"
OTHER_EPOCH: Final = "00000000-0000-4000-8000-000000000002"


# ──────────────────────────────────────────────────────────────────────────────
# Packaging — the recorded namespace-package defect
# ──────────────────────────────────────────────────────────────────────────────


def test_the_rules_package_is_not_an_implicit_namespace_package() -> None:
    """`rules/__init__.py` must exist. `infrastructure/db/__init__.py` records why.

    "Without it the directory is an implicit NAMESPACE package, which resolves fine from
    a source checkout and FAILS in the built wheel — so the API and projector containers
    would start and then raise `ModuleNotFoundError` on their first database import,
    while every local test passed."

    A namespace package has `__file__ is None`, so this fails the moment the file is
    deleted — which is the only way the defect can arrive.
    """
    assert rules.__file__ is not None, (
        "catalyst_spine.infrastructure.rules has no __file__, which means it resolved as "
        "an implicit namespace package. Restore rules/__init__.py."
    )
    assert Path(rules.__file__).name == "__init__.py"


def test_the_packaged_artifact_directory_is_discoverable() -> None:
    """`artifacts/` must be reachable through `importlib.resources`.

    This is the wheel-packaging guard. `[tool.hatch.build.targets.wheel] packages =
    ["src/catalyst_spine"]` carries every file under the package, `.sql` included — but
    a future `include`/`exclude` narrowing to `*.py` would leave the loader importable
    and every artifact missing. That failure is invisible from a source checkout.
    """
    root = catalog.artifacts_root()
    assert root.is_dir(), f"{catalog.ARTIFACT_DIRECTORY!r} is not a directory: {root}"
    names = sorted(entry.name for entry in root.iterdir() if entry.is_file())
    assert names, f"no files found in the packaged artifacts directory ({root})"


def test_every_packaged_artifact_has_a_declared_parameter_set() -> None:
    """The coverage guard, and it must come before the parameter regression.

    `test_the_declared_parameter_set_is_what_sqlalchemy_extracts` is parametrized over
    `DECLARED_PARAMETERS`. Without this test a new artifact would simply not be
    parametrized, and the suite would report success while checking nothing about it —
    "assert the property, not the mechanism", which is the defect class this repo has
    found eleven times.
    """
    packaged = catalog.artifact_references()
    assert packaged, "artifact_references() found nothing; the regression below is vacuous"
    assert packaged == frozenset(DECLARED_PARAMETERS), (
        f"packaged artifacts {sorted(packaged)} do not match the declared set "
        f"{sorted(DECLARED_PARAMETERS)}. Every artifact needs a row in "
        f"DECLARED_PARAMETERS, or its bind parameters are unchecked."
    )


# ──────────────────────────────────────────────────────────────────────────────
# The bind-parameter regression — the technique that caught the `:rev` disaster
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("reference", "expected"), sorted(DECLARED_PARAMETERS.items()))
def test_the_declared_parameter_set_is_what_sqlalchemy_extracts(
    reference: tuple[str, str], expected: frozenset[str]
) -> None:
    """What the artifact DECLARES must equal what SQLAlchemy FINDS. Both directions.

    This is `test_models.py::test_no_check_constraint_swallowed_a_bind_parameter` pointed
    at artifacts instead of CHECK constraints. There, a constraint written
    `fact_id !~ ':rev[0-9]+'` compiled to `'NULL[0-9]+'` because SQLAlchemy consumed the
    colon token as a bind parameter, so the deployed constraint rejected the literal
    string "NULL42" and accepted `urn:fact:x:rev42`. Nothing noticed for a milestone.

    Here the same mechanism is used deliberately, and it has already earned its place:
    `r1_publication.v1.sql` was first written with colon-prefixed `as_of` and `ids`
    tokens in its PROSE — SQLAlchemy's parameter scan is a regex over the whole string
    and does not skip `--` comments — so the artifact declared four parameters instead of
    two. This assertion is what refused it; the artifact's header records the correction.

    The single-character change that makes this fail: write `:datset_id` in the artifact,
    or `:dataset_id::text`, or delete the `AND a.dataset_id = :dataset_id` line.
    """
    rule_id, rule_version = reference
    artifact = loader.read(rule_id, rule_version)
    assert artifact.parameters == expected, (
        f"{rule_id}.{rule_version}.sql declares {sorted(artifact.parameters)}; the test "
        f"expects {sorted(expected)}. A name appearing here but not in the expectation "
        f"is usually a colon token in a comment, or a typo in the real parameter; a name "
        f"MISSING is usually a `::` cast written on a parameter, which SQLAlchemy does "
        f"not treat as a parameter at all."
    )


def _sql_body(sql: str) -> str:
    """The artifact with its `--` comment lines removed.

    Line comments only, and the block-comment assertion is what makes that sound: a
    `/* … */` spanning several lines would leave commented text in the "body" and the
    stripper would be silently wrong about what the statement actually contains.
    """
    assert "/*" not in sql, (
        "this artifact uses a block comment, which the line-based stripper below cannot "
        "remove — so the body/comment split would be wrong and the guard vacuous. Use "
        "`--` line comments."
    )
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))


@pytest.mark.parametrize(("reference", "expected"), sorted(DECLARED_PARAMETERS.items()))
def test_no_parameter_is_declared_only_by_a_comment(
    reference: tuple[str, str], expected: frozenset[str]
) -> None:
    """THE GUARD THAT MAKES THE PARAMETER CHECK ABLE TO CATCH A DELETED FILTER.

    MEASURED, NOT THEORISED. `r1_publication.v1.sql` originally documented its parameters
    in prose WITH their colons — `:dataset_id` in a `--` comment. SQLAlchemy's extraction
    is a regex over the whole string with no notion of a comment, so the parameter was
    declared twice: once by the `WHERE` clause and once by the documentation. Deleting
    `AND a.dataset_id = :dataset_id` from the statement therefore left the declared set
    UNCHANGED, all 59 offline tests green, and only the integration tests failing.

    That is the failure mode this project exists to refuse, arriving inside the guard
    meant to prevent it: a documentation line was silently holding the check open. The
    artifact's prose now names its parameters without colons, and this test makes that
    structural rather than remembered — the STATEMENT must declare the full set, and the
    COMMENTS must declare nothing.

    The single change that makes this fail: delete the `WHERE a.dataset_id = :dataset_id`
    line, or put a colon back on a parameter name in the header.
    """
    rule_id, rule_version = reference
    sql = loader.read(rule_id, rule_version).sql
    body = _sql_body(sql)
    comments = "\n".join(line for line in sql.splitlines() if line.lstrip().startswith("--"))

    assert catalog.declared_parameters(body) == expected, (
        f"the executable part of {rule_id}.{rule_version}.sql declares "
        f"{sorted(catalog.declared_parameters(body))}, not {sorted(expected)}. A "
        f"parameter missing here while present in the whole file is declared only by a "
        f"comment, which means the statement no longer uses it."
    )
    assert catalog.declared_parameters(comments) == frozenset(), (
        f"the comment header of {rule_id}.{rule_version}.sql declares bind parameters "
        f"{sorted(catalog.declared_parameters(comments))}. Write parameter names "
        f"without their leading colon in prose: a comment that declares one keeps it "
        f"alive after the line that used it is deleted."
    )


def test_a_cast_written_on_a_parameter_is_not_a_parameter() -> None:
    """Pins the SQLAlchemy behaviour the test above depends on.

    Without this, the regression above could pass for the wrong reason: if `:x::jsonb`
    WERE a parameter, a `::` cast in an artifact would be harmless and the warning in
    the artifact header would be false. Verified by execution, and if a future SQLAlchemy
    changes it this test says so rather than letting the guidance rot.
    """
    assert catalog.declared_parameters("SELECT :x::jsonb AS v") == frozenset()
    assert catalog.declared_parameters("SELECT :x AS v") == frozenset({"x"})


def test_a_colon_token_inside_a_sql_comment_is_still_a_parameter() -> None:
    """The exact accident that bit `r1_publication.v1.sql` on its first writing.

    SQLAlchemy's bind-parameter extraction is a regex over the whole statement; it has no
    SQL parser and therefore no notion of a comment. A reviewer who assumes otherwise
    will reintroduce the phantom-parameter bug, so the assumption is pinned here.
    """
    with_comment = "-- mentions :as_of in prose\nSELECT 1 WHERE x = :dataset_id"
    assert catalog.declared_parameters(with_comment) == frozenset({"as_of", "dataset_id"})


# ──────────────────────────────────────────────────────────────────────────────
# The construction scan — the TRIPWIRE. See this module's docstring for its limits.
# ──────────────────────────────────────────────────────────────────────────────

#: Methods that can introduce caller-controlled CONTENT into a string. That is the
#: principle behind the list, not a catalogue of things that looked suspicious — which is
#: why `split`, `partition`, `strip` and `removeprefix` are absent: they can only remove,
#: so no value they return contains anything the input did not. `replace` and `translate`
#: ARE here, because both can substitute arbitrary text in.
BANNED_METHODS: Final = frozenset(
    {"format", "format_map", "join", "replace", "translate", "substitute", "safe_substitute"}
)

#: `string.Template` — banned as BOTH an attribute and a bare name, so neither
#: `string.Template(t)` nor `from string import Template` slips through. Its
#: `.substitute`/`.safe_substitute` are in `BANNED_METHODS` as a third door.
BANNED_TEMPLATE: Final = "Template"

#: Builtins banned as a BARE NAME ONLY. A rule loader is the last place in the system
#: that should be able to execute constructed text, and ADR-0009's concern is "that no
#: arbitrary-SQL path exist".
#:
#: NAME-ONLY IS A CORRECTION, NOT A CONVENIENCE. The first version of this scan checked
#: these names on attribute access too, and it reported three false positives
#: immediately: `re.compile(...)` for the reference patterns and
#: `text(sql).compile().params` — which is the PUBLIC API the loader is required to use
#: instead of the private `TextClause._bindparams`. A scan that fires on the thing
#: ADR-0009 asks for is a scan someone turns off. `builtins.eval` reached as an
#: attribute is not caught, which is in this module's docstring with the other limits.
BANNED_BUILTINS: Final = frozenset({"eval", "exec", "compile"})


@dataclass(frozen=True, slots=True)
class Finding:
    module: str
    line: int
    construct: str


def _scan_construction(source: str, module: str) -> list[Finding]:
    """Report every string-construction site in one module's source.

    `+` and `%` are banned UNCONDITIONALLY rather than only when an operand looks like a
    string. Type inference over an AST is exactly where such a check acquires holes, and
    this package does no arithmetic, so the absolute rule costs nothing and has no
    inference step to be wrong about. If arithmetic is ever needed here, that is a
    conversation about the package's scope, not a reason to weaken the scan.

    `:=` is banned because it is the only construct that creates a binding from inside an
    expression. Nothing here needs one, and banning it means the scan's soundness
    argument — "this package constructs no strings, therefore nothing can reach `text()`"
    — needs no reasoning about expression position.
    """
    findings: list[Finding] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.JoinedStr):
            findings.append(Finding(module, node.lineno, "f-string"))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod):
            findings.append(Finding(module, node.lineno, "`+` or `%` on an expression"))
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add | ast.Mod):
            findings.append(Finding(module, node.lineno, "augmented `+=` or `%=`"))
        elif isinstance(node, ast.NamedExpr):
            findings.append(Finding(module, node.lineno, "`:=` binding inside an expression"))
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and (
                func.attr in BANNED_METHODS or func.attr == BANNED_TEMPLATE
            ):
                findings.append(Finding(module, node.lineno, f".{func.attr}()"))
            elif isinstance(func, ast.Name) and (
                func.id in BANNED_BUILTINS or func.id == BANNED_TEMPLATE
            ):
                findings.append(Finding(module, node.lineno, f"{func.id}()"))
    return findings


def _scan_text_calls(source: str, module: str) -> tuple[list[Finding], int]:
    """Report every `text(...)` call whose argument is not a bare name or constant.

    Returns the findings AND the number of `text()` call sites seen, because a gate that
    found no call sites proves nothing and must be able to say so.
    """
    findings: list[Finding] = []
    seen = 0
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if name != "text":
            continue
        seen += 1
        if len(node.args) != 1:
            findings.append(Finding(module, node.lineno, "text() with no single argument"))
            continue
        if not isinstance(node.args[0], ast.Name | ast.Attribute | ast.Constant):
            findings.append(Finding(module, node.lineno, f"text({type(node.args[0]).__name__})"))
    return findings, seen


def _rule_loading_modules() -> list[Path]:
    paths = sorted(RULES_PACKAGE_DIR.rglob("*.py"))
    assert len(paths) >= 4, (
        f"only {len(paths)} python modules found under {RULES_PACKAGE_DIR}. The scan "
        f"below would be examining almost nothing — the package is expected to hold at "
        f"least __init__, errors, catalog and loader."
    )
    return paths


def test_no_string_is_constructed_in_the_rule_loading_path() -> None:
    """ADR-0009's required CI check, with no exemptions. A TRIPWIRE — see the docstring.

    "A CI check bans f-strings, `.format()`, and string concatenation anywhere in the
    rule-loading path — SPEC §17.3's security regression requires that no arbitrary-SQL
    path exist, and a rule loader is exactly where that discipline erodes."
    """
    offenders: list[Finding] = []
    for path in _rule_loading_modules():
        offenders.extend(_scan_construction(path.read_text(encoding="utf-8"), path.name))
    assert not offenders, (
        "string construction in the rule-loading path:\n  "
        + "\n  ".join(f"{f.module}:{f.line}  {f.construct}" for f in offenders)
        + "\nADR-0009 bans this here. Do not add an exemption — restructure so the rule "
        "can stay absolute, as `catalog.locate` and `rules/errors.py` both did."
    )


def test_text_is_only_called_on_a_bare_name_or_a_constant() -> None:
    """`text(build(...))` is the bypass the construction ban alone does not catch.

    The construction ban covers a string assembled IN this package. This covers a string
    assembled anywhere and handed straight to `text()` — the one shape that would make
    the ban irrelevant without tripping it.
    """
    offenders: list[Finding] = []
    total_seen = 0
    for path in _rule_loading_modules():
        found, seen = _scan_text_calls(path.read_text(encoding="utf-8"), path.name)
        offenders.extend(found)
        total_seen += seen
    assert total_seen >= 3, (
        f"only {total_seen} `text()` call sites found in the rule-loading path. The "
        f"loader is expected to call it in `declared_parameters`, `load` and `run`; a "
        f"renamed import would make this gate silently vacuous."
    )
    assert not offenders, "text() called on a constructed expression:\n  " + "\n  ".join(
        f"{f.module}:{f.line}  {f.construct}" for f in offenders
    )


# ── the scan's own vacuity guards ─────────────────────────────────────────────

CONSTRUCTION_BYPASSES: Final = (
    ("f-string", 'sql = f"SELECT {column}"\n'),
    ("concatenation", 'sql = "SELECT " + column\n'),
    ("percent", 'sql = "SELECT %s" % column\n'),
    ("augmented concatenation", 'sql = "SELECT "\nsql += column\n'),
    ("str.format", 'sql = "SELECT {}".format(column)\n'),
    ("str.format_map", 'sql = "SELECT {c}".format_map(values)\n'),
    ("str.join", 'sql = "".join(["SELECT ", column])\n'),
    ("str.replace", 'sql = TEMPLATE.replace("COLUMN", column)\n'),
    ("str.translate", "sql = TEMPLATE.translate(mapping)\n"),
    ("string.Template", "import string\nsql = string.Template(T).substitute(c=column)\n"),
    ("imported Template", "from string import Template\nsql = Template(T).substitute(c=column)\n"),
    ("walrus", "use(sql := TEMPLATE)\n"),
    ("eval", "sql = eval(expression)\n"),
)


@pytest.mark.parametrize(
    ("label", "source"), CONSTRUCTION_BYPASSES, ids=[c[0] for c in CONSTRUCTION_BYPASSES]
)
def test_the_construction_scan_reports_each_known_bypass(label: str, source: str) -> None:
    """Prove the scan FIRES. A scan that reports nothing is indistinguishable from a
    clean package, which is the failure mode this whole file exists to refuse.

    `.join`, `.replace` and `string.Template` are here specifically because the NAIVE
    version of this check — f-strings, `.format()`, `+` — misses all three:
    `sql = "".join([...]); text(sql)` has no `JoinedStr`, no `+`, no `%`, no `.format`,
    and hands `text()` a plain `Name`.
    """
    findings = _scan_construction(source, "probe.py")
    assert findings, f"the scan did not report {label}; it is a bypass, not a clean idiom"


def test_the_construction_scan_is_silent_on_the_idiom_the_package_actually_uses() -> None:
    """The negative control, without which the vacuity test above is satisfied by a scan
    that flags every line of every file.

    This is the shape `catalog` and `loader` are written in: constants, path suffix
    arithmetic, `removeprefix`, and `text()` on a name.
    """
    clean = (
        "import re\n"
        "SUFFIX = '.sql'\n"
        "PATTERN = re.compile(r'^[a-z]+$')\n"
        "def f(entry_name, sql):\n"
        "    name = PurePosixPath(entry_name)\n"
        "    version = PurePosixPath(name.stem).suffix.removeprefix('.')\n"
        "    parts = name.name.split('.')\n"
        "    declared = text(sql).compile().params\n"
        "    return text(sql), version, parts, declared, PATTERN\n"
    )
    assert _scan_construction(clean, "probe.py") == []


TEXT_GATE_BYPASSES: Final = (
    ("call", "text(build(column))"),
    ("concatenation", 'text("SELECT " + column)'),
    ("f-string", 'text(f"SELECT {column}")'),
    ("no argument", "text()"),
)


@pytest.mark.parametrize(
    ("label", "source"), TEXT_GATE_BYPASSES, ids=[c[0] for c in TEXT_GATE_BYPASSES]
)
def test_the_text_gate_reports_a_constructed_argument(label: str, source: str) -> None:
    findings, seen = _scan_text_calls(source, "probe.py")
    assert seen == 1, f"the gate did not even see the text() call in {label}"
    assert findings, f"the gate did not report text() on {label}"


def test_the_text_gate_accepts_a_name_a_constant_and_an_attribute() -> None:
    """The negative control for the gate. All three are shapes the loader really uses."""
    findings, seen = _scan_text_calls(
        'text(sql)\ntext("SELECT 1")\ntext(artifact.sql)\n', "probe.py"
    )
    assert seen == 3
    assert findings == []


# ──────────────────────────────────────────────────────────────────────────────
# `read()` — reference validation, enumeration, digest
# ──────────────────────────────────────────────────────────────────────────────

MALFORMED_REFERENCES: Final = (
    ("traversal", "../../../etc/passwd", "v1"),
    ("absolute", "/etc/passwd", "v1"),
    ("dotted", "r1.publication", "v1"),
    ("uppercase id", "R1_publication", "v1"),
    ("leading digit", "1r_publication", "v1"),
    ("hyphen", "r1-publication", "v1"),
    ("empty id", "", "v1"),
    ("version without v", "r1_publication", "1"),
    ("version with no digits", "r1_publication", "v"),
    ("dotted version", "r1_publication", "v1.2"),
    ("uppercase version", "r1_publication", "V1"),
    ("empty version", "r1_publication", ""),
)


@pytest.mark.parametrize(
    ("label", "rule_id", "rule_version"),
    MALFORMED_REFERENCES,
    ids=[c[0] for c in MALFORMED_REFERENCES],
)
def test_read_refuses_a_malformed_reference(label: str, rule_id: str, rule_version: str) -> None:
    """A malformed reference is `InvalidRuleReference` — NOT `UnknownRuleArtifact`.

    The type distinction is the assertion. "You asked for something malformed" is a bug
    in the caller; "we have no such rule" is a missing or misnamed artifact file, and an
    operator handed the wrong one looks in the wrong place. A test asserting only
    `RuleRefused` would pass if the two were merged.
    """
    with pytest.raises(errors.InvalidRuleReference) as caught:
        loader.read(rule_id, rule_version)
    assert caught.value.rule_id == rule_id
    assert caught.value.rule_version == rule_version


def test_a_trailing_newline_does_not_pass_the_reference_check() -> None:
    """`re.match` with a trailing `$` accepts a trailing newline; `fullmatch` does not.

    `re.match(r"^[a-z][a-z0-9_]*$", "r1_publication\\n")` IS a match in Python — `$` also
    matches immediately before a final newline. So the anchors in the pattern are not
    sufficient on their own, and a loader using `.match` would accept
    `"r1_publication\\n"` as a rule id. Pinned here because this is a hole that looks
    closed.
    """
    assert catalog.RULE_ID_PATTERN.match("r1_publication\n") is not None
    assert catalog.RULE_ID_PATTERN.fullmatch("r1_publication\n") is None
    with pytest.raises(errors.InvalidRuleReference):
        loader.read("r1_publication\n", "v1")


def test_read_refuses_a_well_formed_reference_with_no_artifact() -> None:
    """`UnknownRuleArtifact`, and the version matters as much as the id."""
    with pytest.raises(errors.UnknownRuleArtifact):
        loader.read("r9_does_not_exist", "v1")
    with pytest.raises(errors.UnknownRuleArtifact):
        loader.read("r1_publication", "v99")


def test_the_digest_is_the_sha256_of_the_files_bytes() -> None:
    """Computed independently, from the file on disk, with `read_bytes`.

    Bytes rather than text, so `shasum -a 256 artifacts/r1_publication.v1.sql` produces
    the value that belongs in `rule_registry.artifact_digest` — an operator reviewing a
    registration must be able to verify it with a standard tool.
    """
    artifact = loader.read("r1_publication", "v1")
    on_disk = RULES_PACKAGE_DIR / catalog.ARTIFACT_DIRECTORY / "r1_publication.v1.sql"
    assert artifact.digest == hashlib.sha256(on_disk.read_bytes()).hexdigest()
    assert len(artifact.digest) == 64
    assert artifact.digest == artifact.digest.lower()


def test_the_digest_is_not_taken_over_normalised_text() -> None:
    """A plausible wrong implementation: hash `sql.strip()`, or the decoded text.

    The artifact ends with a newline, so a digest over stripped text differs from the
    digest over the file. Asserting the inequality is what makes the test above mean
    "the bytes" rather than "some function of the bytes".
    """
    artifact = loader.read("r1_publication", "v1")
    assert artifact.sql != artifact.sql.strip(), (
        "the artifact no longer has surrounding whitespace, so this test can no longer "
        "distinguish a byte digest from a normalised one; pick another normalisation"
    )
    stripped = hashlib.sha256(artifact.sql.strip().encode("utf-8")).hexdigest()
    assert artifact.digest != stripped


def test_one_changed_byte_changes_the_digest() -> None:
    """The property the registry check rests on, asserted directly on `RuleArtifact`."""
    a = catalog.RuleArtifact(rule_id="r", rule_version="v1", source=b"SELECT 1\n")
    b = catalog.RuleArtifact(rule_id="r", rule_version="v1", source=b"SELECT 2\n")
    assert a.digest != b.digest


def test_an_artifact_derives_its_digest_and_parameters_from_its_own_bytes() -> None:
    """`RuleArtifact` stores only `source`; `digest` and `parameters` are properties.

    A dataclass with a `digest` FIELD can hold a digest that does not match its own
    `sql`, and the registry comparison would then be checking a number the artifact
    carried rather than the artifact. Deriving them makes that unrepresentable — this
    test fails if either is ever turned back into a stored field that can be passed in.
    """
    with pytest.raises(TypeError):
        catalog.RuleArtifact(  # type: ignore[call-arg]
            rule_id="r", rule_version="v1", source=b"SELECT :x", digest="deadbeef"
        )
    artifact = catalog.RuleArtifact(rule_id="r", rule_version="v1", source=b"SELECT :x")
    assert artifact.parameters == frozenset({"x"})
    assert artifact.digest == hashlib.sha256(b"SELECT :x").hexdigest()


# ──────────────────────────────────────────────────────────────────────────────
# `run()` — the exact-parameter-set assertion
# ──────────────────────────────────────────────────────────────────────────────


def _synthetic(sql: str) -> catalog.RuleArtifact:
    return catalog.RuleArtifact(rule_id="r_probe", rule_version="v1", source=sql.encode("utf-8"))


def test_run_refuses_a_missing_parameter() -> None:
    artifact = _synthetic("SELECT 1 WHERE d = :dataset_id AND i = ANY(:ids)")
    with pytest.raises(errors.RuleParameterMismatch) as caught:
        loader.run(None, artifact, {"dataset_id": DATASET})  # type: ignore[arg-type]
    assert caught.value.missing == ("ids",)
    assert caught.value.unexpected == ()


def test_run_refuses_an_unexpected_parameter() -> None:
    """The direction SQLAlchemy would NOT have caught.

    SQLAlchemy raises on a missing bind parameter but silently ignores an extra entry in
    the mapping, so without this half the refusal set would be the one PostgreSQL already
    enforces and the check would add nothing.
    """
    artifact = _synthetic("SELECT 1 WHERE d = :dataset_id")
    with pytest.raises(errors.RuleParameterMismatch) as caught:
        loader.run(None, artifact, {"dataset_id": DATASET, "as_of": "2026-01-01"})  # type: ignore[arg-type]
    assert caught.value.unexpected == ("as_of",)
    assert caught.value.missing == ()


def test_an_artifact_that_lost_its_dataset_filter_is_refused() -> None:
    """THE failure mode the exact-parameter-set check exists for.

    An artifact edited to drop `AND a.dataset_id = :dataset_id` still parses, still
    executes, and returns rows from EVERY dataset — a plausible answer to a wider
    question than was asked, which SPEC §17.3's Isolation row forbids ("Demo/federal PG
    and graph data cannot mix"). There is no syntax error and no constraint violation to
    notice it by; the only signal is that the caller supplied a parameter the artifact no
    longer declares.
    """
    unfiltered = _synthetic("SELECT 1 WHERE i = ANY(:eligible_assertion_ids)")
    with pytest.raises(errors.RuleParameterMismatch) as caught:
        loader.run(  # type: ignore[arg-type]
            None,
            unfiltered,
            {"dataset_id": DATASET, "eligible_assertion_ids": ["a"]},
        )
    assert caught.value.unexpected == ("dataset_id",)


REFUSAL_TYPES: Final = (
    errors.InvalidRuleReference,
    errors.UnknownRuleArtifact,
    errors.UnregisteredRule,
    errors.ArtifactDigestMismatch,
    errors.RuleNotActive,
    errors.RuleParameterMismatch,
)


@pytest.mark.parametrize("refusal", REFUSAL_TYPES, ids=[t.__name__ for t in REFUSAL_TYPES])
def test_every_refusal_is_command_refused_class_and_therefore_never_retried(
    refusal: type[Exception],
) -> None:
    """SPEC §9.2: "ordinary validation/conflict errors are not transient retries."

    `execute_with_retry` retries by SQLSTATE and propagates `CommandRefused` on the
    first attempt. A loader refusal that was a plain `Exception` would escape the
    classification — not by being retried, but by being indistinguishable to a caller
    deciding whether to retry. All six are also distinct types, which is asserted here
    too: a merged hierarchy would make three different operational problems share one
    `except`.
    """
    assert issubclass(refusal, errors.RuleRefused)
    assert issubclass(refusal, CommandRefused)
    assert len({t.__name__ for t in REFUSAL_TYPES}) == len(REFUSAL_TYPES)


# ──────────────────────────────────────────────────────────────────────────────
# `load()` — the three registry refusals, against a stub connection (NO DATABASE)
# ──────────────────────────────────────────────────────────────────────────────


class _StubResult:
    def __init__(self, row: tuple[Any, ...] | None) -> None:
        self._row = row

    def one_or_none(self) -> tuple[Any, ...] | None:
        return self._row


class _StubConnection:
    """Answers the registry lookup with a canned row, and RECORDS what it was asked.

    Recording matters: a stub that only returned rows would let `load()` pass this test
    while querying the wrong columns or forgetting `dataset_id` in the WHERE clause.
    """

    def __init__(self, row: tuple[Any, ...] | None) -> None:
        self.row = row
        self.asked: list[tuple[Any, Mapping[str, Any] | None]] = []

    def execute(self, statement: Any, parameters: Mapping[str, Any] | None = None) -> _StubResult:
        self.asked.append((statement, parameters))
        return _StubResult(self.row)


def test_load_queries_the_registry_on_the_full_primary_key() -> None:
    """`rule_registry`'s primary key is `(dataset_id, rule_id, rule_version)`.

    A lookup that omitted `dataset_id` would let a rule activated in the demo dataset
    authorise a derivation in the federal one — SPEC §17.3 Isolation. Asserted on the
    bound parameters of the statement the loader actually issued, so dropping the
    `AND dataset_id = :dataset_id` line fails here.
    """
    stub = _StubConnection(None)
    with pytest.raises(errors.UnregisteredRule):
        loader.load(stub, DATASET, "r1_publication", "v1")  # type: ignore[arg-type]
    statement, parameters = stub.asked[0]
    assert set(statement.compile().params) == {"dataset_id", "rule_id", "rule_version"}
    assert parameters == {
        "dataset_id": DATASET,
        "rule_id": "r1_publication",
        "rule_version": "v1",
    }


def test_load_refuses_an_unregistered_rule() -> None:
    stub = _StubConnection(None)
    with pytest.raises(errors.UnregisteredRule) as caught:
        loader.load(stub, DATASET, "r1_publication", "v1")  # type: ignore[arg-type]
    assert caught.value.dataset_id == DATASET
    assert caught.value.rule_id == "r1_publication"


def test_load_refuses_a_digest_mismatch_before_it_looks_at_active() -> None:
    """Ordering, not just presence.

    The row is BOTH wrong-digest and inactive. A loader that checked `active` first
    would report "not activated", sending an operator to activate a version whose
    artifact no longer matches what was reviewed — the wrong fix, applied confidently.
    """
    expected = loader.read("r1_publication", "v1").digest
    stub = _StubConnection(("0" * 64, False))
    with pytest.raises(errors.ArtifactDigestMismatch) as caught:
        loader.load(stub, DATASET, "r1_publication", "v1")  # type: ignore[arg-type]
    assert caught.value.registered_digest == "0" * 64
    assert caught.value.artifact_digest == expected


def test_load_refuses_a_registered_but_inactive_rule() -> None:
    """SPEC §7.2: "A changed ontology, policy, reducer, or graph mapping version is
    activated explicitly." Registration is not activation."""
    digest = loader.read("r1_publication", "v1").digest
    stub = _StubConnection((digest, False))
    with pytest.raises(errors.RuleNotActive):
        loader.load(stub, DATASET, "r1_publication", "v1")  # type: ignore[arg-type]


def test_load_returns_the_artifact_when_the_registry_agrees() -> None:
    """The positive control. Without it the three refusals above are satisfied by a
    `load()` that refuses everything."""
    digest = loader.read("r1_publication", "v1").digest
    stub = _StubConnection((digest, True))
    artifact = loader.load(stub, DATASET, "r1_publication", "v1")  # type: ignore[arg-type]
    assert artifact.digest == digest
    assert artifact.parameters == DECLARED_PARAMETERS[("r1_publication", "v1")]


# ──────────────────────────────────────────────────────────────────────────────
# Integration — the artifact against a real PostgreSQL
# ──────────────────────────────────────────────────────────────────────────────


def _entity(db: Connection, dataset_id: str, entity_type: str, slug: str) -> str:
    entity_id = f"urn:catalyst:gov-os:{entity_type}:us-federal:{slug}"
    db.execute(
        text(
            "INSERT INTO entities (id, dataset_id, entity_type, canonical_name,"
            " lifecycle_status) VALUES (:i, :d, :t, :n, 'active')"
        ),
        {"i": entity_id, "d": dataset_id, "t": entity_type, "n": slug},
    )
    return entity_id


def _assertion(db: Connection, dataset_id: str, subject_id: str, object_id: str) -> str:
    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " temporal_kind, valid_from, valid_to, asserted_by, production_method,"
            " claim_kind, qualifiers)"
            " VALUES (:i, :d, :s, 'OCCUPIES', :o, 'dated_interval', '2021-01-20',"
            " '2025-01-20', 'test', 'structured_extraction', 'institutional_event',"
            ' CAST(\'{"capacity": "substantive"}\' AS jsonb))'
        ),
        {"i": assertion_id, "d": dataset_id, "s": subject_id, "o": object_id},
    )
    return assertion_id


@pytest.fixture
def r1_rows(db: Connection) -> tuple[catalog.RuleArtifact, list[str], str]:
    """Three assertions in `test` and one in `demo`, plus the loaded R1 artifact."""
    person = _entity(db, DATASET, "person", "alex")
    org = _entity(db, DATASET, "organization", "doj")
    ours = sorted(_assertion(db, DATASET, person, org) for _ in range(3))

    db.execute(
        text(
            "INSERT INTO dataset_state (dataset_id, dataset_epoch, configuration_digest)"
            " VALUES (:d, :e, 'test')"
        ),
        {"d": OTHER_DATASET, "e": OTHER_EPOCH},
    )
    other_person = _entity(db, OTHER_DATASET, "person", "blake")
    other_org = _entity(db, OTHER_DATASET, "organization", "state")
    theirs = _assertion(db, OTHER_DATASET, other_person, other_org)

    return loader.read("r1_publication", "v1"), ours, theirs


@pytest.mark.integration
def test_r1_returns_the_fact_shaped_columns_for_exactly_the_supplied_ids(
    db: Connection, r1_rows: tuple[catalog.RuleArtifact, list[str], str]
) -> None:
    """The output signature and the id filter, together.

    Columns are asserted as an ORDERED tuple because `R1_COLUMNS` is also the
    documentation of R1's output signature; a reordering is a contract change even though
    SQLAlchemy would let a caller keep using keys.
    """
    artifact, ours, _ = r1_rows
    result = loader.run(
        db, artifact, {"dataset_id": DATASET, "eligible_assertion_ids": [ours[0], ours[2]]}
    )
    rows = result.mappings().all()
    assert tuple(rows[0].keys()) == R1_COLUMNS
    assert [row["assertion_id"] for row in rows] == [ours[0], ours[2]]
    assert all(row["predicate"] == "OCCUPIES" for row in rows)
    assert all(row["qualifiers"] == {"capacity": "substantive"} for row in rows)
    assert all(row["dataset_id"] == DATASET for row in rows)


@pytest.mark.integration
def test_r1_orders_by_assertion_id(
    db: Connection, r1_rows: tuple[catalog.RuleArtifact, list[str], str]
) -> None:
    """SPEC §7.2 wants "canonical serialization and stable hashes/IDs".

    The ids are supplied in DESCENDING order and must come back ascending, so a dropped
    `ORDER BY a.id` fails here rather than producing a premise list whose order follows
    PostgreSQL's physical row order.
    """
    artifact, ours, _ = r1_rows
    result = loader.run(
        db,
        artifact,
        {"dataset_id": DATASET, "eligible_assertion_ids": list(reversed(ours))},
    )
    assert [row[0] for row in result.all()] == ours


@pytest.mark.integration
def test_r1_excludes_another_datasets_assertion_even_when_its_id_is_supplied(
    db: Connection, r1_rows: tuple[catalog.RuleArtifact, list[str], str]
) -> None:
    """SPEC §17.3 Isolation: "Demo/federal PG and graph data cannot mix."

    The eligible set NAMES the other dataset's assertion. Only `AND a.dataset_id =
    :dataset_id` keeps it out, so deleting that line fails here — which is the point of
    having a row in another dataset at all.
    """
    artifact, ours, theirs = r1_rows
    result = loader.run(
        db,
        artifact,
        {"dataset_id": DATASET, "eligible_assertion_ids": [ours[0], theirs]},
    )
    assert [row[0] for row in result.all()] == [ours[0]]


@pytest.mark.integration
def test_an_empty_eligible_set_returns_no_rows_rather_than_every_row(
    db: Connection, r1_rows: tuple[catalog.RuleArtifact, list[str], str]
) -> None:
    """An empty eligible set means NOTHING was eligible, and must not mean "no filter".

    Two things are pinned. First, `= ANY(:eligible_assertion_ids)` with an empty Python
    list does not raise a type-inference error on psycopg 3 — psycopg's own docs give
    this as the reason to prefer it: `= ANY()` "has also the advantage of working with an
    empty list, whereas `IN ()` is not valid SQL". Second, and more important, the result
    is ZERO rows while three matching rows exist in the table — so an implementation that
    treated an empty set as "unfiltered" fails here instead of publishing everything.
    """
    artifact, ours, _ = r1_rows
    assert len(ours) == 3, "the fixture must leave rows that WOULD match an unfiltered query"
    result = loader.run(db, artifact, {"dataset_id": DATASET, "eligible_assertion_ids": []})
    assert result.all() == []


@pytest.mark.integration
def test_a_parameter_value_is_bound_and_never_interpolated(
    db: Connection, r1_rows: tuple[catalog.RuleArtifact, list[str], str]
) -> None:
    """SPEC §17.3 Security: "No arbitrary SQL/Cypher, unsafe selectors…"

    A `dataset_id` carrying SQL returns zero rows — it is compared as a VALUE. Were the
    statement interpolated, `' OR '1'='1` would return every row, and the assertion that
    three matching rows exist is what makes the zero meaningful.
    """
    artifact, ours, _ = r1_rows
    result = loader.run(
        db,
        artifact,
        {"dataset_id": "test' OR '1'='1", "eligible_assertion_ids": list(ours)},
    )
    assert result.all() == []


# ── `load()` against the real `rule_registry` ─────────────────────────────────


def _require_rule_registry(db: Connection) -> None:
    """ASSERT, not skip, that `rule_registry` is in the migrated schema.

    This started as a `pytest.skip`, because the table and its immutability trigger are
    the other half of gov_os-m2y.6.6 and were being built concurrently with this loader.
    The migration landed, so the skip became the wrong instrument: a skip that can never
    fire is dead code, and a skip that CAN fire would turn "the table this loader exists
    to verify against has disappeared" into a green run with an easily-missed `s`. An
    assertion naming the bead is the honest form.
    """
    present = db.execute(text("SELECT to_regclass('public.rule_registry') IS NOT NULL")).scalar()
    assert present, (
        "rule_registry is not in the migrated schema. It is the registry half of "
        "gov_os-m2y.6.6 and `loader.load` cannot verify any artifact without it — a "
        "derivation could then cite a rule that never existed, which is the defect that "
        "bead exists to fix."
    )


def _register(db: Connection, *, digest: str, active: bool) -> None:
    """One registration row.

    `activated_at` is set exactly when `active` is true, because the table's
    `active_implies_a_date` CHECK requires it — the same biconditional shape as
    `configuration_versions`. `note` is NOT NULL and non-empty for the same reason
    `review_decisions.reason` is: "a registry row with no stated reason is an unexplained
    change to what the derivation layer will execute."
    """
    db.execute(
        text(
            "INSERT INTO rule_registry (dataset_id, rule_id, rule_version,"
            " artifact_digest, active, activated_at, note)"
            " VALUES (:d, 'r1_publication', 'v1', :g, :a,"
            " CASE WHEN :a THEN now() ELSE NULL END, 'registered by a test')"
        ),
        {"d": DATASET, "g": digest, "a": active},
    )


@pytest.mark.integration
def test_load_against_the_real_rule_registry(db: Connection) -> None:
    """All four outcomes against the deployed table, in one test so the fixture is shared.

    Each arm runs in its own SAVEPOINT for the same reason `conftest.refuses` needs one:
    PostgreSQL aborts the whole transaction on a constraint violation, and these arms
    insert conflicting rows for the same primary key.
    """
    _require_rule_registry(db)
    artifact = loader.read("r1_publication", "v1")

    with pytest.raises(errors.UnregisteredRule):
        loader.load(db, DATASET, "r1_publication", "v1")

    savepoint = db.begin_nested()
    _register(db, digest="0" * 64, active=True)
    with pytest.raises(errors.ArtifactDigestMismatch):
        loader.load(db, DATASET, "r1_publication", "v1")
    savepoint.rollback()

    savepoint = db.begin_nested()
    _register(db, digest=artifact.digest, active=False)
    with pytest.raises(errors.RuleNotActive):
        loader.load(db, DATASET, "r1_publication", "v1")
    savepoint.rollback()

    savepoint = db.begin_nested()
    _register(db, digest=artifact.digest, active=True)
    assert loader.load(db, DATASET, "r1_publication", "v1").digest == artifact.digest
    savepoint.rollback()


# ──────────────────────────────────────────────────────────────────────────────
# The BOOTSTRAP — who actually puts a row in `rule_registry` (gov_os-svz)
# ──────────────────────────────────────────────────────────────────────────────
#
# NOTHING DID, FOR THE WHOLE LIFE OF THE TABLE. `artifacts/README.md` said so plainly:
# "No command writes or activates that row today". The consequence was two layers down and
# invisible from here — `derivations` carries a composite FK onto this table, so publication
# could not write the SPEC §5.5 support ledger, so `evidence_for_facts` resolved nothing, so
# every published fact in the dataset was served as having zero evidence.
#
# Registration is now part of `spine migrate postgres`, beside `initialise_dataset`, for the
# reason that function's own docstring gives: a migration must not depend on a value a later
# edit can change, and BOTH key inputs here are such values — `dataset_id` is runtime
# configuration and the digest is derived from a file in the wheel.


@pytest.mark.integration
def test_the_bootstrap_registers_every_packaged_artifact_active_and_digested(
    db: Connection,
) -> None:
    """The deployed registry row matches the deployed bytes, and is ACTIVE.

    Asserted against `catalog.artifact_references()` rather than a hand-written list, so a
    newly added artifact that the bootstrap fails to register fails this test instead of
    being silently unregistered — which is the shape of the original defect.
    """
    _require_rule_registry(db)

    registrations = migrate.register_packaged_rules(db, DATASET)

    expected = sorted(catalog.artifact_references())
    assert expected, "guard the guard: with no packaged artifacts this test checks nothing"
    assert [(r.rule_id, r.rule_version) for r in registrations] == expected
    assert all(r.registered for r in registrations), "a first run registers every artifact"

    for rule_id, rule_version in expected:
        artifact = loader.read(rule_id, rule_version)
        stored = db.execute(
            text(
                "SELECT artifact_digest, active, activated_at, note FROM rule_registry"
                " WHERE dataset_id = :d AND rule_id = :r AND rule_version = :v"
            ),
            {"d": DATASET, "r": rule_id, "v": rule_version},
        ).one()
        assert stored.artifact_digest == artifact.digest
        assert stored.active is True
        assert stored.activated_at is not None
        assert stored.note == migrate.BOOTSTRAP_REGISTRATION_NOTE
        # The whole point: `loader.load` must now succeed, which is what lets a derivation
        # cite this version at all.
        assert loader.load(db, DATASET, rule_id, rule_version).digest == artifact.digest


@pytest.mark.integration
def test_the_bootstrap_is_idempotent_and_reports_which_run_registered(db: Connection) -> None:
    """A redeploy registers nothing and SAYS so.

    `registered` is reported rather than collapsed because the answer is operationally
    load-bearing in the other direction: "registered" against a database you believed was
    already deployed means the registry did not come with it.
    """
    _require_rule_registry(db)
    migrate.register_packaged_rules(db, DATASET)

    second = migrate.register_packaged_rules(db, DATASET)

    assert second, "guard the guard"
    assert not any(r.registered for r in second), "a second run must insert nothing"
    assert db.execute(
        text("SELECT count(*) FROM rule_registry WHERE dataset_id = :d"), {"d": DATASET}
    ).scalar_one() == len(catalog.artifact_references())


@pytest.mark.integration
def test_the_bootstrap_refuses_a_registration_whose_digest_has_moved(db: Connection) -> None:
    """THE CHECK THAT MUST NOT BECOME AN UPDATE. `errors.DIGEST_MISMATCH`.

    An artifact edited after registration means every derivation citing that `rule_version`
    certifies SQL nobody approved. The fix is a NEW `rule_version`, never a new digest on the
    old row — "rule_registry freezes (dataset_id, rule_id, rule_version, artifact_digest,
    registered_at) precisely so this check cannot be edited away".

    So the bootstrap refuses, LOUDLY, at deploy time. A bootstrap that shrugged would leave
    `_certify_rule` refusing every command afterwards with nobody having been told why.
    """
    _require_rule_registry(db)
    _register(db, digest="0" * 64, active=True)

    with pytest.raises(errors.ArtifactDigestMismatch) as refusal:
        migrate.register_packaged_rules(db, DATASET)

    assert refusal.value.registered_digest == "0" * 64
    assert refusal.value.artifact_digest == loader.read("r1_publication", "v1").digest
    assert isinstance(refusal.value, CommandRefused), "never retried — the file stays edited"


@pytest.mark.integration
def test_the_bootstrap_refuses_to_reactivate_a_deactivated_version(db: Connection) -> None:
    """SPEC §7.2: "registration is not activation", and deactivation is a reviewed act.

    A bootstrap that re-activated on the next deploy would quietly undo a review, which is
    the mirror image of the digest case: both are a deploy silently overruling a decision.
    """
    _require_rule_registry(db)
    _register(db, digest=loader.read("r1_publication", "v1").digest, active=False)

    with pytest.raises(errors.RuleNotActive):
        migrate.register_packaged_rules(db, DATASET)
