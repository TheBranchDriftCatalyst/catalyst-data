"""Finding, reading, digesting and introspecting the packaged `.sql` rule artifacts.

NAMED `catalog`, NOT `artifacts`, DELIBERATELY. The data directory beside it is
`artifacts/`, and a module `artifacts.py` sitting next to a directory `artifacts/`
relies on an import-precedence detail to resolve: CPython's `FileFinder` records a
directory without `__init__.py` as a namespace-package PORTION and only uses it after
every file loader has declined, so `artifacts.py` wins — verified by execution, which
is the only reason the first draft of this package worked. Adding `artifacts/__init__.py`
would silently reverse it and shadow this module. The directory name is fixed by
ADR-0009's layout, so the module is the one that moves.

ADR-0009's Verification outcome, which is what this module implements:

    "Rules live in version-controlled `.sql` artifacts (`rules/r1…r4`,
    `containment_closure.v1.sql`), loaded as text with **bound parameters only**,
    registered in a `rule_registry` table, with `rule_name`/`rule_version` as foreign
    keys on `derivations`."

NO DATABASE IS TOUCHED HERE. That is deliberate and it is what lets `seed validate`
check that every artifact it will later need is present, parses, and declares the
parameters the caller intends — with no PostgreSQL running. The registry verification
that needs a connection lives one module up, in `loader.load`.

TWO THINGS IN THIS FILE ARE STRUCTURAL RATHER THAN DEFENSIVE, AND BOTH REPLACE A CHECK
----------------------------------------------------------------------------------------
1. **No path is ever built from caller input.** `locate()` lists the package's own
   `artifacts/` directory and compares each entry's decomposed name against the
   requested `(rule_id, rule_version)` tuple. A caller-supplied `"../../etc/passwd"`
   therefore cannot address anything: there is no string being joined onto a directory,
   so there is nothing for a traversal sequence to traverse. The regex check in
   `loader.read` remains, but it is honestly a NAMING-CONVENTION guard that produces a
   specific refusal — it is not what makes traversal impossible.

   The same property is what ADR-0009's design note asks of the registry: "NO column
   holds a path, so a database row can never direct a filesystem read — its only power
   is to refuse."

2. **`digest` and `parameters` are derived, never stored.** A `RuleArtifact` holds only
   the bytes it was read from. A dataclass with a `digest` FIELD can be constructed with
   a digest that does not match its own `sql`, and the one check in the system that is
   supposed to notice an edited artifact would then be comparing the registry against a
   number the artifact carried rather than against the artifact. Deriving both makes
   that state unrepresentable instead of merely tested for.

WHAT THIS MODULE DOES NOT AND CANNOT GUARANTEE. Nothing stops a caller constructing a
`RuleArtifact` by hand around arbitrary SQL. What stops arbitrary SQL reaching the
database is that the derivation path obtains its artifacts from `loader.load`, which
compares the bytes against `rule_registry.artifact_digest`. The AST scan in
`tests/test_rule_artifacts.py` is a tripwire over this package's own source; the digest
comparison is the control.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import PurePosixPath
from typing import Final

from sqlalchemy import text

from catalyst_spine.infrastructure.rules.errors import UNKNOWN_ARTIFACT, UnknownRuleArtifact

#: This package's own dotted name, spelled out. `resources.files(__package__)` would be
#: equivalent but `__package__` is typed `str | None`, and `mypy --strict` runs over
#: `src/`. A rename that leaves this behind fails loudly at the first `locate()` with
#: `ModuleNotFoundError`, and `test_rule_artifacts.py` exercises `locate()` with no
#: database, so the failure cannot hide until deployment.
PACKAGE: Final = "catalyst_spine.infrastructure.rules"

#: The subdirectory holding the artifacts, and the only extension recognised. Both are
#: constants rather than parameters: a caller that could choose the directory could
#: choose any directory.
ARTIFACT_DIRECTORY: Final = "artifacts"
SQL_SUFFIX: Final = ".sql"

#: `fullmatch`, NOT `match`, is used against these — see `loader.read`. `re.match` with
#: a trailing `$` accepts a trailing newline (`re.match(r"^[a-z]+$", "abc\n")` is a
#: match), so the anchors alone would admit `"r1_publication\n"`. Verified by execution
#: before relying on it; `test_rule_artifacts.py` pins the behaviour.
RULE_ID_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*$")
RULE_VERSION_PATTERN: Final = re.compile(r"^v[0-9]+$")


@dataclass(frozen=True, slots=True)
class RuleArtifact:
    """One packaged `.sql` rule artifact, as bytes, with everything else derived.

    `source` is bytes rather than `str` because `digest` is a statement about the FILE.
    Reading through `Path.read_text()` would apply universal-newline translation, so the
    digest of a CRLF checkout would differ from `shasum -a 256` run on the same file —
    and an operator reviewing a registration must be able to compute the registry's
    value with a standard tool. Hashing the bytes keeps `shasum -a 256
    artifacts/r1_publication.v1.sql` authoritative.

    The cost is that a checkout which rewrites line endings invalidates every
    registration. That is the correct answer under ADR-0009 anyway: the reviewed bytes
    changed, so the registration should be redone rather than silently honoured.
    """

    rule_id: str
    rule_version: str
    source: bytes

    @property
    def sql(self) -> str:
        """The artifact text. Strict UTF-8 — a mis-encoded artifact raises rather than
        being silently repaired into SQL nobody wrote."""
        return self.source.decode("utf-8")

    @property
    def digest(self) -> str:
        """Lowercase sha256 hex of the file's bytes, matching `shasum -a 256`."""
        return hashlib.sha256(self.source).hexdigest()

    @property
    def parameters(self) -> frozenset[str]:
        """The bind-parameter names SQLAlchemy actually finds in this artifact."""
        return declared_parameters(self.sql)


def declared_parameters(sql: str) -> frozenset[str]:
    """The bind-parameter names SQLAlchemy extracts, via the PUBLIC compiled API.

    `text(sql).compile().params`, NOT `TextClause._bindparams`. Both return the same
    keys today; the second is private and a guard resting on it is deleted by the first
    SQLAlchemy upgrade that renames it, taking the guarantee with it silently.

    THIS IS THE TECHNIQUE THAT CAUGHT THE `:rev` DISASTER in `fact_versions`. A CHECK
    written `fact_id !~ ':rev[0-9]+'` compiled to `fact_id !~ 'NULL[0-9]+'` because
    SQLAlchemy consumed `:rev` as a bind parameter, so the deployed constraint rejected
    the literal string "NULL42" and happily accepted `urn:fact:x:rev42` — exactly what
    it existed to forbid. Nothing noticed for a whole milestone.

    Used deliberately here it runs the other way. Two mistakes an artifact can make
    silently become a failing test:

      * a typo — `:datset_id` — makes the declared set disagree with what the caller
        supplies, which `loader.run` refuses;
      * a cast written `:dataset_id::text` is NOT a bind parameter at all. SQLAlchemy's
        parameter pattern excludes a token followed by another colon, so the text goes
        to PostgreSQL with `:dataset_id::text` intact. Verified by execution:
        `text("SELECT :x::jsonb").compile().params` is `{}`.
    """
    return frozenset(text(sql).compile().params)


def artifacts_root() -> Traversable:
    """The packaged `artifacts/` directory.

    `importlib.resources` rather than `__file__`-relative `pathlib`, so this keeps
    working when the package is imported from a zip or a wheel's loader rather than from
    a source checkout. The spine's API and projector run from a built image.
    """
    return resources.files(PACKAGE).joinpath(ARTIFACT_DIRECTORY)


def reference_of(entry_name: str) -> tuple[str, str] | None:
    """Decompose `r1_publication.v1.sql` into `("r1_publication", "v1")`.

    `None` for anything that is not a two-part `<rule_id>.<rule_version>.sql` name, so a
    README or an editor backup in `artifacts/` is skipped rather than registered as a
    rule with a nonsense version.

    Pure `PurePosixPath` suffix arithmetic plus `removeprefix`. No concatenation, no
    f-string, no `split`/`join` — not because those would be wrong here, but because
    this package is scanned for string construction with no exemptions, and the honest
    way to satisfy an absolute rule is to write code that needs no exception to it. The
    banned set is the set of operations that can introduce caller-controlled CONTENT into
    a string; `removeprefix` can only remove, which is why it is not in it.
    """
    name = PurePosixPath(entry_name)
    if name.suffix != SQL_SUFFIX:
        return None
    stem = PurePosixPath(name.stem)
    version_suffix = stem.suffix
    if not version_suffix:
        return None
    return stem.stem, version_suffix.removeprefix(".")


def artifact_references() -> frozenset[tuple[str, str]]:
    """Every `(rule_id, rule_version)` this package ships.

    Exposed because the parameter-set regression in `test_rule_artifacts.py` must be able
    to assert it covers EVERY artifact. A test that iterated a hand-written list would
    keep passing when a new artifact was added and left unchecked — which is the "assert
    the property, not the mechanism" failure this repo keeps finding.
    """
    found: set[tuple[str, str]] = set()
    for entry in artifacts_root().iterdir():
        if not entry.is_file():
            continue
        reference = reference_of(entry.name)
        if reference is not None:
            found.add(reference)
    return frozenset(found)


def locate(rule_id: str, rule_version: str) -> Traversable:
    """The packaged file for one rule version, found by ENUMERATION not by path building.

    Every candidate comes from the package's own directory listing and is accepted only
    when its decomposed name equals the requested tuple. Caller input is never a path
    component, so `rule_id="../../../etc/passwd"` cannot escape the directory — it
    simply matches nothing. See this module's docstring, point 1.
    """
    for entry in artifacts_root().iterdir():
        if not entry.is_file():
            continue
        if reference_of(entry.name) == (rule_id, rule_version):
            return entry
    raise UnknownRuleArtifact(UNKNOWN_ARTIFACT, rule_id, rule_version)
