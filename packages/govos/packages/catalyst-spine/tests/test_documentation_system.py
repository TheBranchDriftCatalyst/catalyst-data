"""The documentation system's gate: every directory classified, every doc honest.

The convention (ADR-0017): each directory is a component, a subcomponent, or explicitly
neither. Components carry a `README.md`; those whose SHAPE is the design also carry an
`ARCHITECTURE.md`. `docs/components.toml` is the registry and this module enforces it.

THREE PROPERTIES, and the third is the one that earns the system its keep:

1. **Forgetting fails.** A new directory with no registry entry fails, and a registry entry
   for a directory that no longer exists fails. Same shape as the table classification
   lists in `models/__init__.py` — a thing nobody classified must not default to the
   permissive answer.

2. **A declared doc exists and is not a placeholder.** A `README.md` containing a title and
   "TODO" is worse than no README: it answers the question "is this documented?" with yes.

3. **A doc may not name a file that does not exist.** This is the anti-rot check. ADR-0012
   recorded the upstream failure it prevents: `catalyst-data`'s `PROJECTION_LAYERS.md`
   "names five assets no registered code location produces, and gives three-segment
   prefixes where the code emits four." Four of its documents disagreed with the code.
   Documentation that cannot be wrong about file paths is documentation that stays usable.

Nothing here judges prose, and that is deliberate — a check that tried would either be
trivially satisfied or permanently red. It checks the things a machine can be certain about.

`repo_tree` marked: it inspects the repository, not the installed distribution, so
`make test-spine-isolated` deselects it. Without that marker the wheel-only run would fail
on a missing `docs/` directory and the failure would look like a packaging defect.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.repo_tree

#: THE ROOT THIS LINTER GOVERNS — `packages/govos/`, NOT the catalyst-data repo root.
#:
#: Scoped deliberately. gov-os merged into catalyst-data on 2026-10-09, and
#: `test_every_directory_is_classified` requires EVERY directory under this root to carry a
#: registry entry. catalyst-data has ~122 further git-tracked directories that nobody has
#: classified yet, and inventing 122 descriptions for code the author has not read is exactly
#: the guess this registry exists to prevent. So the linter governs govos today and expands
#: outward one subsection at a time.
#:
#: `parents[3]` landed on the right directory BY ACCIDENT of the move: it used to mean the
#: gov-os repo root and now means the govos subtree root. The assertion below makes that
#: explicit, so relocating this file fails loudly here instead of silently re-scoping the
#: whole linter to a tree it was never meant to walk.
REPO = Path(__file__).resolve().parents[3]
REGISTRY_PATH = REPO / "docs" / "components.toml"

if not (REPO / "docs" / "components.toml").is_file() or REPO.name != "govos":
    raise RuntimeError(
        f"the documentation linter resolved its root to {REPO}, which is not the govos "
        f"subtree. REPO is computed by directory depth, so moving this file silently "
        f"re-points it. Fix the depth, or re-scope the linter deliberately and update "
        f"this check with it."
    )

#: Directory names never walked, whoever owns them. Build output, tool caches, VCS.
#: Separate from the registry's `[excluded]`, which is about PRODUCT trees we chose not to
#: document and therefore owes a reason.
_NEVER_WALK = frozenset(
    {
        ".git",
        "node_modules",
        "__pycache__",
        ".hypothesis",
        ".venv",
        ".local",
        ".playwright-mcp",
        ".beads",
        ".ruff_cache",
        ".pytest_cache",
        ".mypy_cache",
        ".import_linter_cache",
        "dist",
        "build",
        ".egg-info",
    }
)

#: Extensions that make a backtick-quoted token look like a file reference worth checking.
_FILE_EXTENSIONS = frozenset(
    {
        ".py",
        ".pyi",
        ".toml",
        ".md",
        ".sql",
        ".yaml",
        ".yml",
        ".json",
        ".ts",
        ".tsx",
        ".js",
        ".mjs",
        ".html",
        ".css",
        ".ini",
        ".cfg",
        ".sh",
        ".lock",
        ".xml",
        ".txt",
    }
)

#: Top-level directories a repo-relative path can start with.
_TOP_LEVEL = frozenset({"packages", "docs", "k8s", "catalyst-spine-handoff", "scripts"})


@pytest.fixture(scope="module")
def registry() -> dict[str, object]:
    assert REGISTRY_PATH.is_file(), f"the component registry is missing: {REGISTRY_PATH}"
    return tomllib.loads(REGISTRY_PATH.read_text())


def _excluded_prefixes(registry: dict[str, object]) -> tuple[str, ...]:
    excluded = registry.get("excluded", {})
    assert isinstance(excluded, dict)
    paths = excluded.get("paths", [])
    assert isinstance(paths, list)
    return tuple(str(p) for p in paths)


def _walk_directories(registry: dict[str, object]) -> set[str]:
    """Every product directory, repo-relative, POSIX-separated."""
    excluded = _excluded_prefixes(registry)
    found: set[str] = set()
    for path in REPO.rglob("*"):
        if not path.is_dir():
            continue
        relative = path.relative_to(REPO).as_posix()
        parts = relative.split("/")
        if any(part in _NEVER_WALK or part.endswith(".egg-info") for part in parts):
            continue
        if any(relative == e or relative.startswith(f"{e}/") for e in excluded):
            continue
        found.add(relative)
    return found


def _entries(registry: dict[str, object]) -> dict[str, dict[str, object]]:
    raw = registry.get("dir", {})
    assert isinstance(raw, dict), "the registry needs a [dir.*] table"
    return {str(k): v for k, v in raw.items() if isinstance(v, dict)}


# ──────────────────────────────────────────────────────────────────────────────
# 1. Forgetting fails
# ──────────────────────────────────────────────────────────────────────────────


def test_every_directory_is_classified(registry: dict[str, object]) -> None:
    """A directory with no registry entry fails, rather than defaulting to undocumented."""
    walked = _walk_directories(registry)
    declared = set(_entries(registry))
    missing = sorted(walked - declared)
    assert not missing, (
        f"{len(missing)} directories have no entry in docs/components.toml:\n"
        + "\n".join(f"  {m}" for m in missing)
        + "\n\nAdd each with a `docs` list — or `docs = []` plus a `why` if it is not a "
        "component. Defaulting to undocumented is the permissive direction and is what "
        "this test exists to refuse."
    )


def test_no_entry_describes_a_directory_that_does_not_exist(registry: dict[str, object]) -> None:
    """A stale entry is as bad as a missing one: it claims a component that is gone."""
    stale = sorted(path for path in _entries(registry) if not (REPO / path).is_dir())
    assert not stale, (
        f"docs/components.toml describes directories that do not exist: {stale}. "
        f"Delete the entries, or restore the directories."
    )


def test_every_excluded_tree_states_why(registry: dict[str, object]) -> None:
    """An unexplained exclusion is how a registry quietly becomes advisory."""
    excluded = registry.get("excluded", {})
    assert isinstance(excluded, dict)
    paths = {str(p) for p in excluded.get("paths", [])}
    reasons = excluded.get("reasons", {})
    assert isinstance(reasons, dict)
    unexplained = sorted(paths - set(reasons))
    assert not unexplained, (
        f"excluded without a reason: {unexplained}. Every exclusion is a decision and "
        f"needs to read as one."
    )
    empty = sorted(k for k, v in reasons.items() if not str(v).strip())
    assert not empty, f"empty exclusion reasons: {empty}"


def test_a_non_component_states_why_and_a_component_states_what(
    registry: dict[str, object],
) -> None:
    """`docs = []` needs a `why`; anything with docs needs a `summary`.

    Both halves matter. Without the first, "not a component" becomes the silent default
    someone reaches for to avoid writing a README. Without the second, the registry lists
    paths without saying what any of them are, which is a table of contents for nothing.
    """
    missing_why: list[str] = []
    missing_summary: list[str] = []
    for path, entry in _entries(registry).items():
        docs = entry.get("docs", [])
        assert isinstance(docs, list), f"{path}: `docs` must be a list"
        if docs:
            if not str(entry.get("summary", "")).strip():
                missing_summary.append(path)
        elif not str(entry.get("why", "")).strip():
            missing_why.append(path)
    assert not missing_why, f"`docs = []` with no `why`: {sorted(missing_why)}"
    assert not missing_summary, f"declares docs but has no `summary`: {sorted(missing_summary)}"


def test_the_docs_vocabulary_is_closed(registry: dict[str, object]) -> None:
    """Only README and ARCHITECTURE. A third kind needs ADR-0017 amended, not a typo."""
    allowed = {"README", "ARCHITECTURE"}
    offenders: dict[str, list[str]] = {}
    for path, entry in _entries(registry).items():
        docs = [str(d) for d in entry.get("docs", [])]
        unknown = [d for d in docs if d not in allowed]
        if unknown:
            offenders[path] = unknown
    assert not offenders, (
        f"unknown doc kinds {offenders}. The vocabulary is closed to {sorted(allowed)} — a "
        f"new kind is an amendment to ADR-0017, and leaving it open means 'ARCHITECTURE' "
        f"and 'Architecture' silently become two things."
    )


def test_architecture_implies_readme(registry: dict[str, object]) -> None:
    """ARCHITECTURE is the deeper document, never the only one.

    A directory with an ARCHITECTURE.md and no README.md tells a reader why it is shaped
    the way it is before telling them what it is.
    """
    offenders = sorted(
        path
        for path, entry in _entries(registry).items()
        if "ARCHITECTURE" in [str(d) for d in entry.get("docs", [])]
        and "README" not in [str(d) for d in entry.get("docs", [])]
    )
    assert not offenders, f"declares ARCHITECTURE without README: {offenders}"


# ──────────────────────────────────────────────────────────────────────────────
# 2. A declared doc exists and is not a placeholder
# ──────────────────────────────────────────────────────────────────────────────

#: Below this, a document is a stub pretending to be a document. Chosen to be comfortably
#: under any real README while well above a title plus one line.
_MINIMUM_BODY_CHARS = 400

#: A placeholder MARKER, not a mention of one.
#:
#: Anchored to the start of a line (after optional heading, list or blockquote punctuation)
#: because that is where a real placeholder sits, while a MENTION appears mid-sentence and is
#: usually quoted. The unanchored `\b(TODO|...)\b` version flagged `docs/README.md` for the
#: sentence explaining that a README containing "TODO" is worse than no README — the document
#: was failing for correctly describing the rule this check enforces.
#:
#: THAT IS THE THIRD TIME THIS SHAPE HAS APPEARED in this repository, which is why it is
#: written down rather than patched again: the ADR-0015 §10 storage grep flagged the prose
#: explaining the storage prohibition, the file-reference check flagged `k8s/README.md` for
#: correctly stating that a path does NOT exist, and now this. **A guard that matches the
#: vocabulary of the thing it forbids will fire on the documentation of its own rule.** The
#: fix is always to match the STRUCTURE of a real violation — a usage, a line-start marker —
#: never to add an exemption, because an exemption list is where such a guard goes to die.
_PLACEHOLDER = re.compile(
    r"^[ \t]*(?:[#>*+-]+[ \t]*)*(TODO|TBD|FIXME|coming soon|to be written)\b",
    re.IGNORECASE | re.MULTILINE,
)


@pytest.mark.parametrize(
    ("text", "is_placeholder", "label"),
    [
        ("# Thing\n\nTODO\n", True, "bare marker on its own line"),
        ("# Thing\n\n- TODO: write this\n", True, "list-item marker"),
        ("## Overview\n\n  TBD\n", True, "indented marker"),
        ("# Thing\n\n> FIXME later\n", True, "blockquote marker"),
        ("## Coming soon\n", True, "heading marker"),
        ('A README with a title and "TODO" is worse than none.\n', False, "mid-sentence mention"),
        ("We do not accept a TBD in a shipped document.\n", False, "mid-sentence mention 2"),
        ("The section is to be written by the owner.\n", False, "mid-sentence mention 3"),
    ],
    ids=lambda v: v if isinstance(v, str) and " " in v else "",
)
def test_the_placeholder_pattern_distinguishes_a_marker_from_a_mention(
    text: str, is_placeholder: bool, label: str
) -> None:
    """The guard that keeps the guard honest.

    An earlier unanchored `\\b(TODO|...)\\b` flagged `docs/README.md` for the sentence
    explaining that a README containing "TODO" is worse than no README — so the document
    failed for correctly describing the rule this module enforces. Both directions are pinned
    because loosening a pattern to stop a false positive is exactly how it becomes vacuous,
    and five real marker forms must still be caught.
    """
    assert bool(_PLACEHOLDER.search(text)) is is_placeholder, label


def test_every_declared_doc_exists(registry: dict[str, object]) -> None:
    """The worklist. Fails with every missing document named, not just the first."""
    missing: list[str] = []
    for path, entry in _entries(registry).items():
        for kind in [str(d) for d in entry.get("docs", [])]:
            target = REPO / path / f"{kind}.md"
            if not target.is_file():
                missing.append(target.relative_to(REPO).as_posix())
    assert not missing, f"{len(missing)} declared documents do not exist:\n" + "\n".join(
        f"  {m}" for m in sorted(missing)
    )


def test_no_declared_doc_is_a_placeholder(registry: dict[str, object]) -> None:
    """A README saying "TODO" answers "is this documented?" with a misleading yes."""
    offenders: list[str] = []
    for path, entry in _entries(registry).items():
        for kind in [str(d) for d in entry.get("docs", [])]:
            target = REPO / path / f"{kind}.md"
            if not target.is_file():
                continue  # the previous test owns absence
            body = target.read_text()
            name = target.relative_to(REPO).as_posix()
            if len(body.strip()) < _MINIMUM_BODY_CHARS:
                offenders.append(f"{name} (only {len(body.strip())} chars)")
            elif _PLACEHOLDER.search(body):
                found = _PLACEHOLDER.search(body)
                assert found is not None
                offenders.append(f"{name} (contains {found.group(0)!r})")
    assert not offenders, "placeholder documents:\n" + "\n".join(
        f"  {o}" for o in sorted(offenders)
    )


# ──────────────────────────────────────────────────────────────────────────────
# 3. A doc may not name a file that does not exist — the anti-rot check
# ──────────────────────────────────────────────────────────────────────────────


def _candidate_paths(markdown: str) -> set[str]:
    """Backtick-quoted tokens that look like repo file paths.

    Deliberately conservative. A false positive here is a failing build for a doc that is
    actually fine, which is how a check like this gets deleted — so a token qualifies only
    if it has no glob or placeholder characters, contains a separator, and either starts
    at a known top-level directory or ends in a known file extension.
    """
    candidates: set[str] = set()
    for span in re.findall(r"`([^`\n]+)`", markdown):
        token = span.strip()
        if not token or any(ch in token for ch in "*?<>{}|$ ()[],;:"):
            continue
        if not re.fullmatch(r"[A-Za-z0-9_./\-]+", token):
            continue
        if "/" not in token:
            continue
        if token.startswith(("http", "//")):
            continue
        head = token.split("/", 1)[0]
        suffix = Path(token).suffix
        if head in _TOP_LEVEL or suffix in _FILE_EXTENSIONS:
            candidates.add(token.rstrip("/"))
    return candidates


def _absent_refs(entry: dict[str, object]) -> frozenset[str]:
    """Paths this component's docs name in order to say they DO NOT exist."""
    declared = entry.get("absent_refs", [])
    assert isinstance(declared, list), "`absent_refs` must be a list"
    return frozenset(str(p) for p in declared)


def _wikilinks(markdown: str) -> set[str]:
    """Obsidian `[[note]]` / `[[note|alias]]` targets, ignoring any inside backticks.

    THE BACKTICK EXCLUSION IS THE WHOLE DIFFICULTY, and it is the fourth instance this
    repository has hit of ADR-0017's lesson: a guard that matches the vocabulary of the
    thing it forbids will fire on the documentation of its own rule. `docs/adr/README.md`
    explains that the anti-rot check cannot see the `[[...]]` form — and writes `[[...]]`
    to do so. An extractor that did not skip code spans would report that sentence as a
    dead link to a note named "...".

    `\\|` is also handled: inside a markdown TABLE the alias pipe must be escaped, so a
    perfectly correct `[[0001-foo\\|ADR-0001]]` would otherwise yield a target ending in a
    backslash and resolve against nothing.
    """
    without_code = re.sub(r"`[^`\n]*`", "", markdown)
    return {
        match.split("|", 1)[0].rstrip("\\").strip()
        for match in re.findall(r"\[\[([^\]\n]+)\]\]", without_code)
    }


def test_every_adr_wikilink_resolves() -> None:
    """A dead wikilink is a dead graph node, and Obsidian renders it without complaint.

    The ADRs now navigate by `[[...]]` rather than by path, which `_candidate_paths` cannot
    see — it requires a `/` and inspects only backtick-quoted tokens, so every wikilink in
    the corpus was invisible to the anti-rot check. ADR bodies are not scanned by it at
    all, either: that check walks only the `README`/`ARCHITECTURE` docs a registry entry
    declares. This closes both halves for `docs/adr`.

    A target resolves as a filename stem or as an `ADR-NNNN` alias, because both are
    written in practice and Obsidian accepts either.
    """
    adr_dir = REPO / "docs" / "adr"
    notes = {path.stem for path in adr_dir.glob("*.md")}
    aliases = {
        f"ADR-{match.group(1)}": path.stem
        for path in adr_dir.glob("*.md")
        if (match := re.match(r"(\d{4})-", path.name))
    }

    broken: list[str] = []
    seen = 0
    for path in sorted(adr_dir.glob("*.md")):
        for target in sorted(_wikilinks(path.read_text())):
            seen += 1
            if target not in notes and target not in aliases:
                broken.append(f"{path.name} -> [[{target}]]")

    # Non-vacuity: the corpus really is linked, so a silently-empty extractor cannot pass.
    # Counted as a SET per file, so repeated links to one note count once — 170 occurrences
    # across the corpus, 76 distinct per-file. The floor is deliberately well under that:
    # it exists to catch an extractor that returns nothing, not to pin the link count.
    assert seen > 50, f"expected the ADR corpus to be densely linked, found {seen} wikilinks"
    assert not broken, "wikilinks naming a note that does not exist:\n" + "\n".join(broken)


def test_the_wikilink_extractor_catches_what_it_claims() -> None:
    """The extractor, tested against the cases that actually occur in the corpus.

    Written because the checker above is only as good as this function, and a silent
    extractor that returns nothing would make the test above pass on a broken corpus.
    """
    cases: list[tuple[str, set[str]]] = [
        ("[[0001-foo]]", {"0001-foo"}),
        ("[[0001-foo|ADR-0001]]", {"0001-foo"}),
        # A markdown table escapes the alias pipe; the backslash must not survive.
        ("| [[0001-foo\\|ADR-0001]] |", {"0001-foo"}),
        # Documentation OF the rule must not be read as a link.
        ("the `[[...]]` form is invisible", set()),
        ("`[[0001-foo]]`", set()),
        ("[[ 0001-foo ]]", {"0001-foo"}),
        ("two [[a-note]] and [[b-note]]", {"a-note", "b-note"}),
        ("no links here", set()),
        ("[[ADR-0001]]", {"ADR-0001"}),
        # A code span on the same line must not swallow a real link beside it.
        ("`code` and [[0001-foo]]", {"0001-foo"}),
    ]
    for markdown, expected in cases:
        assert _wikilinks(markdown) == expected, markdown


def test_no_doc_names_a_file_that_does_not_exist(registry: dict[str, object]) -> None:
    """The check that keeps these documents usable rather than merely present.

    A path resolves if it exists relative to the repository root OR relative to the
    document's own directory — both are natural ways to write a reference, and accepting
    both is what keeps the check from punishing correct prose.

    **`absent_refs` exists because the first run of this check produced a FALSE POSITIVE**,
    and the shape of it is worth keeping. `k8s/README.md` says "There is no
    `k8s/kustomization.yaml`, deliberately" — a correct, load-bearing sentence about a path
    that must not exist. A check that forbade it would have been deleted the first time it
    cost someone a build, which is how this class of guard dies.

    So an intentional reference to something absent is DECLARED in the registry, and the
    companion test below asserts the declaration stays TRUE. That is the half that makes
    this worth the mechanism rather than just an escape hatch: the day someone adds
    `k8s/kustomization.yaml`, the README's sentence becomes a lie, and a test says so.
    """
    broken: list[str] = []
    for path, entry in _entries(registry).items():
        permitted = _absent_refs(entry)
        for kind in [str(d) for d in entry.get("docs", [])]:
            target = REPO / path / f"{kind}.md"
            if not target.is_file():
                continue
            doc_name = target.relative_to(REPO).as_posix()
            for candidate in sorted(_candidate_paths(target.read_text())):
                if candidate in permitted:
                    continue
                if (REPO / candidate).exists() or (target.parent / candidate).exists():
                    continue
                broken.append(f"{doc_name} references {candidate!r}, which does not exist")
    assert not broken, (
        "documents name files that do not exist:\n"
        + "\n".join(f"  {b}" for b in sorted(broken))
        + "\n\nThis is the rot ADR-0012 recorded upstream: four documents disagreeing with "
        "the code about what exists. If a document names a path in order to say it is "
        "ABSENT, declare it in that component's `absent_refs` instead."
    )


def test_every_declared_absent_reference_is_still_absent(registry: dict[str, object]) -> None:
    """The inverse, and the reason `absent_refs` is a guard rather than a loophole.

    A doc that says "there is no X, deliberately" becomes WRONG the moment X appears. An
    allowlist checked in one direction only would let that happen silently — the escape
    hatch would quietly become the thing it was protecting against.
    """
    now_present: list[str] = []
    for path, entry in _entries(registry).items():
        for candidate in sorted(_absent_refs(entry)):
            if (REPO / candidate).exists():
                now_present.append(f"{path}: {candidate}")
    assert not now_present, (
        "these paths are declared ABSENT in docs/components.toml but now exist:\n"
        + "\n".join(f"  {p}" for p in sorted(now_present))
        + "\n\nA document says each of these does not exist, so that document is now "
        "wrong. Update the prose and drop the `absent_refs` entry."
    )


def test_no_document_was_added_under_the_readonly_handoff() -> None:
    """`catalyst-spine-handoff/` is checksummed. A file added there breaks verification.

    Checked behaviourally rather than trusted to the exclusion list, because the exclusion
    list is what someone would edit to make a mistake here pass.
    """
    handoff = REPO / "catalyst-spine-handoff"
    if not handoff.is_dir():
        pytest.skip("the handoff tree is absent in this checkout")
    added = sorted(
        p.relative_to(REPO).as_posix()
        for p in handoff.rglob("*")
        if p.is_file() and p.name in {"README.md", "ARCHITECTURE.md"}
    )
    checksummed = (handoff / "SHA256SUMS").read_text() if (handoff / "SHA256SUMS").is_file() else ""
    unlisted = [a for a in added if Path(a).name not in checksummed and a not in checksummed]
    assert not unlisted, (
        f"documents under the read-only handoff tree that its SHA256SUMS does not list: "
        f"{unlisted}. That tree is immutable source material; `shasum -a 256 -c SHA256SUMS` "
        f"must keep passing."
    )


def test_the_registry_itself_is_reachable_from_the_docs_readme(
    registry: dict[str, object],
) -> None:
    """The system must be discoverable from the documentation it governs.

    Without this the registry is a file only the test knows about, and the next person adds
    a directory, sees a failing test, and has to reverse-engineer the convention.
    """
    readme = REPO / "docs" / "README.md"
    if not readme.is_file():
        pytest.skip("docs/README.md is not written yet; test_every_declared_doc_exists owns that")
    assert "components.toml" in readme.read_text(), (
        "docs/README.md does not mention components.toml, so the documentation system is "
        "undiscoverable from the docs tree it governs."
    )


# ──────────────────────────────────────────────────────────────────────────────
# 4. Mermaid diagrams — structural only, and the limit is stated
# ──────────────────────────────────────────────────────────────────────────────

#: Diagram types this project uses. Closed, because a typo'd type renders as an error block
#: rather than as a diagram, and a reader sees a broken box with no clue why.
_MERMAID_TYPES = frozenset(
    {
        "flowchart",
        "graph",
        "sequenceDiagram",
        "classDiagram",
        "erDiagram",
        "stateDiagram-v2",
    }
)

#: Mermaid keywords that cannot serve as a node id. A node written `end[Label]` parses as the
#: keyword and silently truncates the diagram at that point.
_MERMAID_RESERVED = frozenset({"end", "graph", "subgraph", "class", "style", "click", "linkStyle"})


def _mermaid_blocks(markdown: str) -> list[tuple[int, list[str]]]:
    """Every fenced mermaid block, as (1-indexed start line, body lines).

    Tracks ALL fences, not just mermaid ones, so a mermaid fence nested inside another code
    block is not mistaken for a real diagram.
    """
    blocks: list[tuple[int, list[str]]] = []
    in_fence = False
    fence_lang = ""
    start = 0
    body: list[str] = []
    for number, line in enumerate(markdown.splitlines(), start=1):
        stripped = line.strip()
        if not in_fence and stripped.startswith("```"):
            in_fence = True
            fence_lang = stripped[3:].strip().lower()
            start, body = number, []
            continue
        if in_fence and stripped.startswith("```"):
            if fence_lang == "mermaid":
                blocks.append((start, body))
            in_fence = False
            fence_lang = ""
            continue
        if in_fence:
            body.append(line)
    return blocks


def _mermaid_problems(start: int, body: list[str]) -> list[str]:
    """Structural problems in one diagram. See the test below for what this does NOT check."""
    problems: list[str] = []
    content = [ln for ln in body if ln.strip() and not ln.strip().startswith("%%")]
    if not content:
        return [f"line {start}: empty mermaid block"]

    header = content[0].strip()
    declared = header.split()[0] if header.split() else ""
    if declared not in _MERMAID_TYPES:
        problems.append(
            f"line {start}: first line is {header!r}; the diagram type {declared!r} is not one of "
            f"{sorted(_MERMAID_TYPES)}. An unknown type renders as an error block."
        )

    is_flow = declared in {"flowchart", "graph"}
    joined = "\n".join(body)

    if "`" in joined:
        problems.append(f"line {start}: a backtick inside a mermaid block breaks the fence")

    # subgraph/end balance, flowcharts only — other diagram types use `end` differently.
    if is_flow:
        opens = sum(1 for ln in body if ln.strip().startswith("subgraph"))
        closes = sum(1 for ln in body if ln.strip() == "end")
        if opens != closes:
            problems.append(
                f"line {start}: {opens} subgraph(s) but {closes} bare `end` line(s) — mermaid "
                f"needs exactly one per subgraph"
            )

    for offset, line in enumerate(body):
        number = start + offset + 1
        bare = line.strip()
        if not bare or bare.startswith("%%"):
            continue

        if bare.count('"') % 2:
            problems.append(f"line {number}: odd number of double quotes")

        # Balance only OUTSIDE quoted labels — a quoted label may legitimately contain a
        # lone bracket or parenthesis, which is the whole reason quoting is required.
        outside = re.sub(r'"[^"]*"', "", line)
        # `{}` is balanced ONLY for flowcharts, where it is a rhombus node and single-line.
        # erDiagram uses `{` in its cardinality markers (`||--o{`) and opens a multi-LINE
        # attribute block; classDiagram opens a multi-line class body. Balancing braces
        # per-line there is wrong, and the first version of this check reported a correct
        # erDiagram relationship as unbalanced.
        pairs = (("[", "]"), ("(", ")"), ("{", "}")) if is_flow else (("[", "]"), ("(", ")"))
        for opener, closer in pairs:
            if outside.count(opener) != outside.count(closer):
                problems.append(
                    f"line {number}: unbalanced {opener}{closer} outside quotes "
                    f"({outside.count(opener)} vs {outside.count(closer)})"
                )

        if is_flow:
            # A node id that is a mermaid keyword truncates the diagram silently.
            match = re.match(r"([A-Za-z_][A-Za-z0-9_-]*)\s*[\[({]", bare)
            if match and match.group(1) in _MERMAID_RESERVED:
                problems.append(
                    f"line {number}: {match.group(1)!r} is a mermaid keyword and cannot be a "
                    f"node id"
                )

            # The most common silent breakage: an UNQUOTED node label containing a character
            # mermaid treats as syntax. `A[published_facts (pointer)]` renders broken;
            # `A["published_facts (pointer)"]` is correct.
            for label in re.findall(r"\[([^\]]*)\]", line):
                if label.startswith('"') and label.endswith('"'):
                    continue
                offenders = [c for c in "()<>:;,/|{}" if c in label]
                if offenders:
                    problems.append(
                        f"line {number}: unquoted label {label!r} contains {offenders} — wrap it "
                        f'in double quotes: ["{label}"]'
                    )
    return problems


def test_every_mermaid_diagram_is_structurally_sound(registry: dict[str, object]) -> None:
    """Catch the mermaid errors that ship SILENTLY as a broken render.

    **WHAT THIS DOES NOT DO, stated because the alternative is a false assurance.** It does
    not parse mermaid and it does not prove a diagram renders — there is no mermaid CLI in
    this environment, and adding one means pulling a headless browser. It catches a specific
    list: an unknown diagram type, a backtick inside a block, unbalanced brackets or quotes
    outside a quoted label, a subgraph without its `end`, a mermaid keyword used as a node id,
    and an unquoted label containing a character mermaid treats as syntax.

    Those are the errors that matter here precisely because they are invisible: a broken
    mermaid block renders as an error box, and nothing in the repository's gates would
    otherwise notice. A diagram that passes this check can still be WRONG about the system —
    that is what reading the code is for, and a diagram is the claim a reader trusts most.
    """
    problems: list[str] = []
    for path, entry in _entries(registry).items():
        for kind in [str(d) for d in entry.get("docs", [])]:
            target = REPO / path / f"{kind}.md"
            if not target.is_file():
                continue
            name = target.relative_to(REPO).as_posix()
            for start, body in _mermaid_blocks(target.read_text()):
                problems.extend(f"{name}: {p}" for p in _mermaid_problems(start, body))
    assert not problems, "malformed mermaid diagrams:\n" + "\n".join(f"  {p}" for p in problems)


@pytest.mark.parametrize(
    ("body", "should_fail", "label"),
    [
        (["flowchart LR", '  A["ok (quoted)"] --> B["also ok"]'], False, "valid quoted labels"),
        (
            ["erDiagram", '  ASSERTIONS ||--o{ REVIEW_DECISIONS : "decided by"'],
            False,
            "valid erDiagram",
        ),
        (
            ["flowchart TD", '  subgraph S["Group"]', "    A --> B", "  end"],
            False,
            "balanced subgraph",
        ),
        (
            ["flowchart LR", "  A[published_facts (pointer)] --> B"],
            True,
            "UNQUOTED label with parens",
        ),
        (["flowchart LR", "  end[Terminal] --> B"], True, "keyword as node id"),
        (["flowchart TD", "  subgraph S", "    A --> B"], True, "subgraph with no end"),
        (["flowchart LR", '  A["unterminated --> B'], True, "odd quote count"),
        (["flowchart LR", "  A[Label --> B"], True, "unbalanced bracket"),
        (["flowhcart LR", "  A --> B"], True, "misspelled diagram type"),
        (["flowchart LR", '  A["uses `code`"] --> B'], True, "backtick inside block"),
    ],
    ids=lambda v: v if isinstance(v, str) and " " in v else "",
)
def test_the_mermaid_checker_catches_what_it_claims(
    body: list[str], should_fail: bool, label: str
) -> None:
    """The guard that keeps the guard honest.

    Every rule in `_mermaid_problems` has a case here that must trip it, and the valid shapes
    have cases that must NOT. Without this, loosening a rule to clear a false positive would
    silently make the whole check vacuous — which has already happened twice in this module's
    short history (the placeholder pattern, and the file-reference check).
    """
    assert bool(_mermaid_problems(1, body)) is should_fail, (
        f"{label}: expected {'a problem' if should_fail else 'no problem'}, got "
        f"{_mermaid_problems(1, body)}"
    )
