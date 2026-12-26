"""The `RECORD_DECISION` writer's OFFLINE half — the refusals and the derived identities.

`test_review_integration.py` holds the end-to-end chain, which needs a database. Everything
here is a function of its arguments, and that is the point: these are the refusals that decide
whether a claim becomes institutional fact (SPEC §5.4), so they must be reachable without
Docker and must each fail for exactly one reason.

THE CONTROL IS `test_a_well_formed_human_accept_is_built_and_hashed`. Six of the tests below
assert a refusal, and six refusal tests are all satisfied by a `DecisionProposal` that refuses
everything — which `tests/README.md` names as a worse defect than the one under test.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from catalyst_spine.application import review as review_module
from catalyst_spine.application.review import (
    PASS,
    DecisionProposal,
    DecisionRefused,
    RecordedCheck,
    envelope,
    parse_checks,
)
from catalyst_spine.cli import app
from catalyst_spine.domain.assessment import CONFLICT_CHECK
from catalyst_spine.domain.commands import CommandKind, payload_hash
from catalyst_spine.domain.enums import ActorKind, DecisionKind, PublicationMode
from catalyst_spine.domain.fact_identity import DECISION_SEGMENT, is_content_id
from catalyst_spine.domain.identifiers import IdentifierError, parse

DATASET = "test"
EPOCH = "00000000-0000-4000-8000-000000000001"
ASSERTION = "urn:catalyst:gov-os:assertion:sha256:" + "ab" * 32
ACTOR = "urn:catalyst:gov-os:actor:test-operator"

runner = CliRunner()


def _accept(**overrides: object) -> DecisionProposal:
    """A minimal, legal HUMAN accept. The baseline every refusal below departs from once."""
    fields: dict[str, object] = {
        "assertion_id": ASSERTION,
        "decision": DecisionKind.ACCEPT,
        "decision_actor_id": ACTOR,
        "actor_kind": ActorKind.HUMAN,
        "reason": "the roster entry matches the chamber's own published membership page",
        "publication_mode": PublicationMode.INSTITUTIONAL,
    }
    fields.update(overrides)
    return DecisionProposal(**fields)  # type: ignore[arg-type]


# ──────────────────────────────────────────────────────────────────────────────
# The control
# ──────────────────────────────────────────────────────────────────────────────


def test_a_well_formed_human_accept_is_built_and_hashed() -> None:
    """THE CONTROL. Without it every refusal test below passes against `raise` as a body.

    SPEC §5.4: "Human acceptance identifies the human principal." No policy id, no policy
    version and no recorded checks are required of one — which is exactly why this is the
    baseline rather than a machine accept.
    """
    proposal = _accept()
    assert proposal.decision is DecisionKind.ACCEPT
    assert proposal.publication_mode is PublicationMode.INSTITUTIONAL
    assert proposal.checks == ()
    assert proposal.checks_json == "[]"

    identifier = proposal.identifier(dataset_id=DATASET)
    assert is_content_id(identifier, segment=DECISION_SEGMENT), identifier


# ──────────────────────────────────────────────────────────────────────────────
# `publication_mode` is policy's, not the submitter's — SPEC §5.2, §5.4
# ──────────────────────────────────────────────────────────────────────────────


def test_an_accept_must_name_the_mode_it_grants() -> None:
    """SPEC §5.2 forbids the collapse, so there is no default mode to fall back on.

    Mirrors the CHECK `only_an_accept_grants_a_publication_mode`, which is a biconditional.
    Refused here as well so the operator learns which half they tripped rather than reading
    a constraint name out of an IntegrityError.
    """
    with pytest.raises(DecisionRefused, match="must name the publication_mode"):
        _accept(publication_mode=None)


def test_a_non_accept_may_not_carry_a_publication_mode() -> None:
    """The other half of the biconditional, and the one with teeth.

    A `supersede` that stamped `institutional` would grant an affirmative publication while
    CLOSING the thing it published — `assessment.DecisionRecord` reads a mode only from
    accepts precisely because a reducer taking "the mode on the latest decision" would
    either publish a dead fact or drop a live one.
    """
    with pytest.raises(DecisionRefused, match="grants a publication it does not make"):
        _accept(decision=DecisionKind.SUPERSEDE, publication_mode=PublicationMode.INSTITUTIONAL)


def test_a_non_accept_without_a_mode_is_accepted() -> None:
    """The control for the pair above: the honest shape of a reject must still build."""
    proposal = _accept(decision=DecisionKind.REJECT, publication_mode=None)
    assert proposal.publication_mode is None


# ──────────────────────────────────────────────────────────────────────────────
# SPEC §5.4's machine standard
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("overrides", "missing"),
    [
        ({"policy_id": None, "policy_version": "v1"}, "policy_id"),
        ({"policy_id": "roster-policy", "policy_version": None}, "policy_version"),
        ({"policy_id": "roster-policy", "policy_version": "v1"}, "checks"),
    ],
)
def test_a_policy_service_decision_needs_identity_version_and_checks(
    overrides: dict[str, object], missing: str
) -> None:
    """SPEC §5.4: "Machine acceptance requires a registered policy-service identity,
    policy/version, and recorded checks."

    Each row removes exactly one of the three, so the refusal cannot pass by being triggered
    by a different omission. Mirrors `machine_acceptance_needs_policy_and_checks`, which the
    database still enforces — §5.4's named attack is "a submitter cannot assign itself
    privileged acceptance by adding a field to its payload", and an actor that merely SAYS it
    is a policy service is that attack.
    """
    fields: dict[str, object] = {"actor_kind": ActorKind.POLICY_SERVICE}
    if missing != "checks":
        fields["checks"] = (RecordedCheck(check=CONFLICT_CHECK, outcome=PASS),)
    fields.update(overrides)
    with pytest.raises(DecisionRefused, match=missing):
        _accept(**fields)


def test_a_complete_policy_service_accept_is_accepted() -> None:
    """The control for the three above."""
    proposal = _accept(
        actor_kind=ActorKind.POLICY_SERVICE,
        policy_id="roster-policy",
        policy_version="v1",
        checks=(RecordedCheck(check=CONFLICT_CHECK, outcome=PASS),),
    )
    assert proposal.actor_kind is ActorKind.POLICY_SERVICE


def test_a_human_accept_is_not_held_to_the_machine_standard() -> None:
    """The asymmetry is SPEC §5.4's, not an oversight.

    "Human acceptance identifies the human principal" — no policy, no version, no checks. A
    writer that demanded them of a human would make the one actor the spec holds to the
    lighter standard unable to record a decision at all.
    """
    assert _accept(actor_kind=ActorKind.HUMAN).policy_id is None


# ──────────────────────────────────────────────────────────────────────────────
# No `assessment` may be smuggled in — SPEC §5.4
# ──────────────────────────────────────────────────────────────────────────────


def test_a_proposal_has_no_assessment_field_to_set() -> None:
    """SPEC §5.4: assessment is DERIVED. "A submitter cannot assign itself privileged
    acceptance by adding a field to its payload."

    `assertions` has no `assessment` column (`test_models.py` pins that), and the writer must
    not be the back door. Asserted on the dataclass's own field list rather than by trying a
    keyword, because `slots=True` plus `frozen=True` already makes the keyword a TypeError —
    this pins the absence itself, which is the property, and it also covers the canonical
    payload the id is a digest of.
    """
    names = set(DecisionProposal.__dataclass_fields__)
    assert "assessment" not in names, (
        f"DecisionProposal grew an `assessment` field: {sorted(names)}. SPEC §5.4 derives "
        f"assessment from decisions and conflicts; a writable one lets a submitter grade its "
        f"own claim."
    )
    payload = _accept().canonical_payload(dataset_id=DATASET)
    assert "assessment" not in payload, payload


def test_the_canonical_payload_states_exactly_what_a_decision_says() -> None:
    """The id's field list, pinned as a literal.

    A re-derived expectation would check that a dict comprehension is a dict comprehension.
    The two deliberate ABSENCES are the load-bearing half: `recorded_at` and `revision` are
    provenance (SPEC §7.2), and hashing either would mint a new id on every re-record — which
    is the duplication the content-derived id exists to prevent.
    """
    assert set(_accept().canonical_payload(dataset_id=DATASET)) == {
        "id_kind",
        "dataset_id",
        "assertion_id",
        "decision",
        "decision_actor_id",
        "actor_kind",
        "reason",
        "publication_mode",
        "supersedes_decision_id",
        "policy_id",
        "policy_version",
        "checks",
    }


# ──────────────────────────────────────────────────────────────────────────────
# The `checks` shape — the one `application/publication.py::_checks` reads
# ──────────────────────────────────────────────────────────────────────────────


def test_a_recorded_check_serialises_in_publications_expected_shape() -> None:
    """`{"check": <name>, "outcome": <string>}` — SPEC's own `examples/policy-assessment.json`.

    `review_decisions.checks` carries no schema beyond `jsonb_array_length > 0`, so
    `application/publication.py::_checks` is the first reader to impose one and it REFUSES an
    entry it cannot read rather than guessing. Pinned as literal keys here, and proved against
    the real reader end to end by `test_review_integration.py`.
    """
    stored = json.loads(
        _accept(checks=(RecordedCheck(check=CONFLICT_CHECK, outcome=PASS),)).checks_json
    )
    assert stored == [{"check": CONFLICT_CHECK, "outcome": "pass"}]


@pytest.mark.parametrize("outcome", ["fail", "skipped", "error", "PASS", "passed"])
def test_only_the_literal_pass_is_a_pass(outcome: str) -> None:
    """Every other recorded outcome is the withholding direction.

    `PASS` and `passed` are in the list on purpose: a case-insensitive or prefix comparison
    would turn a differently-spelled outcome into a GRANT, which is the one direction a
    reader of malformed data must never take.
    """
    assert not RecordedCheck(check=CONFLICT_CHECK, outcome=outcome).passed
    assert RecordedCheck(check=CONFLICT_CHECK, outcome=PASS).passed


@pytest.mark.parametrize("bad", ["", "   "])
def test_a_check_with_no_readable_name_or_outcome_is_refused(bad: str) -> None:
    """A check nobody can read is not a recorded check.

    Refused at the WRITE, because publication's reader refuses it at the READ — so a row
    stored this way would make every later publication pass of the whole dataset fail.
    """
    with pytest.raises(DecisionRefused, match="non-blank name"):
        RecordedCheck(check=bad, outcome=PASS)
    with pytest.raises(DecisionRefused, match="`outcome` string"):
        RecordedCheck(check=CONFLICT_CHECK, outcome=bad)


def test_parse_checks_never_assumes_an_outcome() -> None:
    """`--check no_disqualifying_conflict` — a plausible shell typo — must not attest a pass.

    Defaulting a missing `=` to `pass` would have a quoting error record the conflict scan
    SPEC §5.4 requires, which is §5.4's named attack reached by accident.
    """
    assert parse_checks([f"{CONFLICT_CHECK}={PASS}"]) == (
        RecordedCheck(check=CONFLICT_CHECK, outcome=PASS),
    )
    with pytest.raises(DecisionRefused, match="has no `=`"):
        parse_checks([CONFLICT_CHECK])


# ──────────────────────────────────────────────────────────────────────────────
# Blank components
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("field", ["assertion_id", "decision_actor_id", "reason"])
@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_required_component_is_refused(field: str, blank: str) -> None:
    """Whitespace-only is refused as well as empty.

    `"  "` satisfies the database's `length(reason) > 0` and is not a reason; a decision over
    a blank assertion id is a review record no assessment can ever read.
    """
    with pytest.raises(DecisionRefused, match=field):
        _accept(**{field: blank})


def test_a_blank_supersedes_id_is_refused_but_an_absent_one_is_not() -> None:
    """Omitting the edge means "supersedes nothing"; a blank string names a nonexistent row."""
    assert _accept(supersedes_decision_id=None).supersedes_decision_id is None
    with pytest.raises(DecisionRefused, match="supersedes_decision_id is blank"):
        _accept(supersedes_decision_id="  ")


# ──────────────────────────────────────────────────────────────────────────────
# Identity and idempotence
# ──────────────────────────────────────────────────────────────────────────────


def test_the_same_decision_derives_the_same_id_and_the_same_command_id() -> None:
    """IDEMPOTENCE LAYER 1 AND 2, at the level a unit test can see them.

    Two independently constructed proposals saying the same thing must agree on both digests,
    or a re-issue is a new command writing a second standing decision.
    """
    first, second = _accept(), _accept()
    kwargs = {"dataset_id": DATASET, "dataset_epoch": EPOCH}
    assert first.identifier(dataset_id=DATASET) == second.identifier(dataset_id=DATASET)
    assert envelope(first, **kwargs).command_id == envelope(second, **kwargs).command_id


@pytest.mark.parametrize(
    "overrides",
    [
        {"decision_actor_id": "urn:catalyst:gov-os:actor:someone-else"},
        {"reason": "a different recorded reason"},
        {"publication_mode": PublicationMode.EXPLORATORY},
        {"decision": DecisionKind.REJECT, "publication_mode": None},
        {"supersedes_decision_id": "urn:catalyst:gov-os:decision:sha256:" + "cd" * 32},
        {"checks": (RecordedCheck(check=CONFLICT_CHECK, outcome=PASS),)},
    ],
    ids=["actor", "reason", "mode", "kind", "supersedes", "checks"],
)
def test_every_part_of_what_a_decision_says_changes_its_id(overrides: dict[str, object]) -> None:
    """Each field that changes what the decision SAYS must move the digest.

    The `actor` row is the one that matters most and the one an implementation is likeliest to
    omit: SPEC §5.4 makes the principal part of a human acceptance, so two reviewers
    independently accepting one assertion are TWO decisions. Collapsing them onto one id would
    make the second reviewer's decision silently never exist — and because `command_id` is
    derived from the same payload, the second would REPLAY the first's receipt and report
    success.
    """
    baseline = _accept()
    changed = _accept(**overrides)
    assert changed.identifier(dataset_id=DATASET) != baseline.identifier(dataset_id=DATASET)
    assert (
        envelope(changed, dataset_id=DATASET, dataset_epoch=EPOCH).command_id
        != envelope(baseline, dataset_id=DATASET, dataset_epoch=EPOCH).command_id
    )


def test_one_decision_in_two_datasets_is_two_decisions() -> None:
    """`dataset_id` is hashed. SPEC §17.3 keeps datasets isolated."""
    assert _accept().identifier(dataset_id="federal") != _accept().identifier(dataset_id="demo")


def test_the_envelope_names_record_decision_and_omits_the_actor_from_its_payload() -> None:
    """SPEC §9.1: the actor is supplied by the boundary, never carried on the payload.

    And the `command_id` digest still covers it — the two together are what let the key
    separate two principals while the payload stays free of a field a submitter could set.
    """
    proposal = _accept()
    built = envelope(proposal, dataset_id=DATASET, dataset_epoch=EPOCH)
    assert built.kind is CommandKind.RECORD_DECISION
    assert "decision_actor_id" not in built.payload
    assert built.command_id.endswith(payload_hash(proposal.canonical_payload(dataset_id=DATASET)))


def test_a_command_id_is_not_resolvable_as_an_entity() -> None:
    """A command is not an institutional entity. Same property `intake.envelope` has."""
    command_id = envelope(_accept(), dataset_id=DATASET, dataset_epoch=EPOCH).command_id
    with pytest.raises(IdentifierError):
        parse(command_id)


def test_a_decision_id_is_not_resolvable_as_an_entity() -> None:
    """Nor is a decision. `DECISION_SEGMENT` is not an `EntityType`, so `parse` refuses it."""
    with pytest.raises(IdentifierError):
        parse(_accept().identifier(dataset_id=DATASET))


def test_an_expected_revision_rides_the_envelope_and_defaults_to_no_precondition() -> None:
    """SPEC §9.1: `None` is "no precondition", and a reviewer who read first may set one."""
    assert envelope(_accept(), dataset_id=DATASET, dataset_epoch=EPOCH).expected_revision is None
    assert (
        envelope(
            _accept(), dataset_id=DATASET, dataset_epoch=EPOCH, expected_revision=7
        ).expected_revision
        == 7
    )


# ──────────────────────────────────────────────────────────────────────────────
# The CLI surface
# ──────────────────────────────────────────────────────────────────────────────


def test_the_cli_dry_run_prints_the_derived_id_and_writes_nothing() -> None:
    """`spine decide --dry-run` opens no connection, so it works on a checkout with no database.

    It also has to SAY what it did not check. The two gates that need the database — the
    assertion's existence in this dataset, and SPEC §5.2's publishability gate on its stored
    `claim_kind` — have not run, so a clean dry run is not a prediction of success.
    """
    result = runner.invoke(
        app,
        [
            "decide",
            ASSERTION,
            "--decision",
            "accept",
            "--mode",
            "institutional",
            "--reason",
            "a recorded reason",
            "--actor",
            ACTOR,
            "--dry-run",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "dry run    nothing written" in result.output
    assert "UNCHECKED" in result.output
    assert DECISION_SEGMENT in result.output


def test_the_cli_refuses_an_unknown_decision_kind_before_opening_anything() -> None:
    """The vocabulary is CLOSED (`domain/enums.py`), and the CLI parser is where it is checked.

    Exit 2 is Typer's usage error, which is correct here: the invocation itself is malformed.
    Asserted non-zero rather than `== 2`, because the code is Typer's to choose; what must not
    happen is a run that proceeds with a decision kind the database has no CHECK value for.
    """
    result = runner.invoke(
        app,
        [
            "decide",
            ASSERTION,
            "--decision",
            "approve",
            "--reason",
            "r",
            "--actor",
            ACTOR,
            "--dry-run",
        ],
    )
    assert result.exit_code != 0


def test_the_cli_refuses_an_accept_with_no_mode_and_exits_non_zero() -> None:
    """A refusal has to be legible AND non-zero, or a script reads it as a recorded decision."""
    result = runner.invoke(
        app,
        [
            "decide",
            ASSERTION,
            "--decision",
            "accept",
            "--reason",
            "a recorded reason",
            "--actor",
            ACTOR,
            "--dry-run",
        ],
    )
    assert result.exit_code == 1, result.output
    assert "must name the publication_mode" in result.output


# ──────────────────────────────────────────────────────────────────────────────
# Append-only, asserted on the statements the module can issue
# ──────────────────────────────────────────────────────────────────────────────


def _issued_sql() -> tuple[str, ...]:
    """Every SQL string this module hands to `sqlalchemy.text(...)`, from its AST.

    An AST walk rather than a grep over the file, because a grep matches the module's own
    prose — the docstring says "NO UPDATE ANYWHERE IN THIS MODULE" and a naive search finds
    the word there. This finds the statements the module can actually issue, which is the
    subject.

    Implicitly-concatenated literals are joined, because every statement in this package is
    written as adjacent strings across several lines.
    """
    tree = ast.parse(Path(review_module.__file__).read_text())
    statements: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not (isinstance(node.func, ast.Name) and node.func.id == "text"):
            continue
        for argument in node.args:
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                statements.append(" ".join(argument.value.split()))
    return tuple(statements)


def test_the_writer_issues_no_update_or_delete_at_all() -> None:
    """`review_decisions` is APPEND-ONLY by trigger. A changed mind is a NEW decision.

    The trigger is the backstop, not the mechanism: it can only fire on a statement that is
    issued, so watching it fire says nothing about a writer that never issues one — including
    on the paths no test reaches. This asserts the absence itself.

    The non-vacuity half is the second assertion. A collector that found nothing would satisfy
    the first one forever, which is the shape `tests/README.md` records as "a test asserting a
    mechanism rather than a property".
    """
    issued = _issued_sql()
    assert issued, (
        "the AST walk found no SQL in application/review.py, so the assertion below is "
        "vacuous. Either the module stopped using `text(...)` or the collector is broken."
    )
    assert any(statement.startswith("INSERT INTO review_decisions") for statement in issued), (
        f"no INSERT into review_decisions was found among {issued}. The collector must see "
        f"the one statement that writes, or it is not reading the module's SQL."
    )
    offenders = [
        statement
        for statement in issued
        if statement.upper().startswith(("UPDATE", "DELETE")) or " UPDATE " in statement.upper()
    ]
    assert not offenders, (
        f"application/review.py issues {offenders}. `review_decisions` is append-only; a "
        f"reversal is a new decision carrying supersedes_decision_id, never an edit."
    )
