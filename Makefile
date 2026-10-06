# gov-os — Catalyst Spine
#
# CANONICAL TASK RUNNER. SPEC §16 names these targets and §17.1 gates acceptance
# on them ("a clean checkout must start PostgreSQL, Neo4j, API, projector, and UI
# using documented commands"), so the names are a contract, not a preference.
# The real implementation is the `spine` CLI; this is a thin naming layer over it.
# See ADR-0012 for why there is no Taskfile.
#
# Requires GNU Make 4.x. The macOS system make is 3.81; the nix devshell supplies
# a modern one. Run `direnv allow` once, or `nix develop`.

.DEFAULT_GOAL := help
SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c

DEV_CONTEXT  := k3d-catalyst-dev
NAMESPACE    := gov-os
TILT_PORT    := 10350
SPINE        := uv run --package catalyst-spine spine

# ──────────────────────────────────────────────────────────────────────────────
# help
# ──────────────────────────────────────────────────────────────────────────────

.PHONY: help
help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "\ngov-os targets\n\n"} \
		/^[a-zA-Z0-9_.-]+:.*?##/ { printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2 } \
		/^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) }' $(MAKEFILE_LIST)
	@echo ""

##@ Setup

.PHONY: bootstrap
bootstrap: ## Install all dependencies (python via uv, node via yarn)
	@command -v uv >/dev/null || { echo "ERROR: uv not found. Run 'direnv allow' or 'nix develop'."; exit 1; }
	uv sync --all-packages
	cd packages/web && yarn install --frozen-lockfile
	@echo "✓ bootstrap complete"

.PHONY: kube-context
kube-context: ## Switch kubectl to the k3d dev cluster
	@kubectl config use-context $(DEV_CONTEXT)
	@echo "✓ context is now $(DEV_CONTEXT)"

.PHONY: preflight
preflight: ## Check dev prerequisites without starting anything
	@fail=0; \
	for c in uv yarn tilt kubectl k3d docker; do \
		command -v $$c >/dev/null || { echo "✖ missing: $$c"; fail=1; }; \
	done; \
	docker info >/dev/null 2>&1 || { echo "✖ docker daemon not reachable"; fail=1; }; \
	k3d cluster list 2>/dev/null | grep -q catalyst-dev || { \
		echo "✖ k3d cluster 'catalyst-dev' not found."; \
		echo "  create it:  ../../infra/k3d/../scripts/k3d-up.sh   (see catalyst-devspace/infra/k3d)"; fail=1; }; \
	ctx="$$(kubectl config current-context 2>/dev/null || echo none)"; \
	[ "$$ctx" = "$(DEV_CONTEXT)" ] || { \
		echo "✖ kube context is '$$ctx', not '$(DEV_CONTEXT)'."; \
		echo "  THE DEFAULT CONTEXT IS THE PRODUCTION CLUSTER. Fix with:  make kube-context"; fail=1; }; \
	[ $$fail -eq 0 ] && echo "✓ preflight passed" || exit 1

##@ Dev loop

.PHONY: dev
dev: preflight ## Primary dev loop — tilt up, everything in k3d with live reload
	tilt up --port $(TILT_PORT)

.PHONY: up
up: dev ## Alias for `dev` (SPEC §16 names `up`)

.PHONY: down
down: ## Stop the dev stack. DOES NOT DELETE DATA.
	tilt down
	@echo "✓ stack stopped. Volumes retained — use 'make reset-hard' to destroy data."

.PHONY: dev-db
dev-db: ## Databases only, via compose — for host-process debugging and CI
	docker compose up -d
	@echo "✓ PostgreSQL on 127.0.0.1:5432, Neo4j on 127.0.0.1:7687 (loopback only)"

.PHONY: dev-db-down
dev-db-down: ## Stop the compose databases. DOES NOT DELETE DATA.
	docker compose down

##@ Spine

.PHONY: migrate
migrate: ## Run PostgreSQL (Alembic) then Neo4j projection-schema migrations
	$(SPINE) migrate postgres
	$(SPINE) migrate neo4j

.PHONY: seed-validate
seed-validate: ## Validate seed files against the schema. No database writes.
	$(SPINE) seed validate

.PHONY: seed-plan
seed-plan: ## Show creates/changes/retirements/conflicts/unresolved before mutating
	$(SPINE) seed plan

.PHONY: seed
seed: ## Import the federal seed into PostgreSQL, then project. Reports each separately.
	$(SPINE) seed apply
	@$(MAKE) --no-print-directory project || \
		echo "⚠ seed committed to PostgreSQL; graph projection failed. The seed is NOT rolled back (ADR-0001). Retry with 'make project'."

.PHONY: project
project: ## Materialise the latest PostgreSQL snapshot into Neo4j once
	$(SPINE) project --once

.PHONY: rebuild-graph
rebuild-graph: ## Replace ONLY the managed Neo4j projection from PostgreSQL
	$(SPINE) project --rebuild

.PHONY: verify-spine
verify-spine: ## Canonical consistency plus graph agreement and lag
	$(SPINE) verify

##@ Quality

.PHONY: test
test: ## Run the offline suite. No databases, no network required.
	uv run pytest

.PHONY: test-integration
test-integration: ## Run the integration suite against real PostgreSQL + Neo4j (SPEC §17.3)
	@# TESTCONTAINERS, not `make dev-db`. The schema tests migrate a THROWAWAY database
	@# and pass its URL to alembic explicitly, so a misconfigured environment cannot
	@# point them at a developer's real data. The old precondition checked for a running
	@# compose postgres, which is no longer what these tests use — and which would have
	@# let them run against a database holding real seed rows.
	@docker info >/dev/null 2>&1 \
		|| { echo "✖ docker daemon not reachable. Integration tests start their own containers."; exit 1; }
	uv run pytest -m integration

.PHONY: test-spine-isolated
test-spine-isolated: ## Prove the spine runs with congress-wtf UNINSTALLED (gov_os-iai)
	@echo "ADR-0013 §5 check 1: the spine must not depend on the ingestion plane."
	@# --isolated --no-project IS THE POINT, and the previous invocation
	@# (`uv run --package catalyst-spine --no-dev`) did not do it.
	@#
	@# A uv WORKSPACE has ONE shared .venv at the repo root, and `--package` only
	@# selects whose scripts and entry points to use — it does not give that member a
	@# private environment. After any `uv sync --all-packages` (which `make bootstrap`
	@# runs) congress-wtf is installed in that shared venv, so the old target passed
	@# with `import congress_wtf` working perfectly. It asserted nothing. Verified:
	@#
	@#   $$ uv run --package catalyst-spine --no-dev python -c 'import congress_wtf'
	@#   (succeeds)
	@#
	@# --isolated --no-project builds a throwaway environment containing ONLY the spine
	@# distribution and the test runner, so a `from congress_wtf import ...` anywhere
	@# under catalyst_spine fails with ModuleNotFoundError — which is the whole claim.
	@# httpx is listed explicitly because it is the FastAPI TestClient transport and
	@# lives in the dev group, which is deliberately absent here.
	@#
	@# -m "not integration" because this target is about the IMPORT BOUNDARY, not about
	@# databases. Without it the integration-marked readiness test runs with no
	@# PostgreSQL and fails, making a boundary check look like a boundary violation.
	@# BUILD THE WHEEL TO A UNIQUE PATH, then install THAT. `--with ./packages/...` was
	@# the obvious form and it was silently broken: uv caches the installed environment
	@# as an archive keyed on the dependency set, and for one `--with` combination that
	@# archive predated `catalyst_spine/infrastructure/db/` entirely. The run failed with
	@# ModuleNotFoundError for a package that WAS on disk and WAS in a freshly built
	@# wheel. Measured:
	@#
	@#   uv build --wheel                       -> contains infrastructure/db/*  (correct)
	@#   --with ./packages/catalyst-spine       -> archive YqOJ..., db MISSING   (stale)
	@#   ...with a different --with set         -> archive Wzod..., db present   (correct)
	@#
	@# Neither --refresh-package nor --refresh evicted it; only `uv cache clean` did, and
	@# that is not something a test target should do to a developer's machine.
	@#
	@# A fresh mktemp directory per run means uv cannot HAVE a cached archive for that
	@# path, so the fix is structural rather than a cache flag that may change behaviour
	@# between uv versions. A target that tests a cached artifact of unknown age can pass
	@# against code that is not the code in the tree — the same defect class this target
	@# already had once, arriving by a different route.
	@wheelhouse="$$(mktemp -d)"; \
	trap 'rm -rf "$$wheelhouse"' EXIT; \
	uv build --package catalyst-spine --wheel --out-dir "$$wheelhouse" >/dev/null; \
	uv run --isolated --no-project \
		--with "$$wheelhouse"/catalyst_spine-*.whl \
		--with pytest --with pytest-asyncio --with httpx --with hypothesis \
		--with import-linter \
		pytest packages/catalyst-spine/tests -m "not integration and not repo_tree"

.PHONY: check
check: ## Lint, type-check, and verify architectural invariants
	@# `uv run` on BOTH, deliberately. A bare `ruff` resolves to whatever the nix
	@# devshell or the host PATH supplies, and the two disagreed on formatting — the
	@# devshell shipped a newer ruff than pyproject.toml pins. CI and local must run
	@# the same binary or `check` is advisory rather than a gate.
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy packages/catalyst-spine/src packages/congress-wtf/src
	@echo "── architectural invariants ──"
	@# import-linter operates on the whole import GRAPH, so it catches the indirect
	@# path (spine -> helper -> congress_wtf) that ruff's banned-api cannot see.
	@# Contracts live in pyproject.toml [tool.importlinter]. See gov_os-iai.
	uv run lint-imports --no-logo
	@! grep -rn 'import congress_wtf\|from congress_wtf' packages/catalyst-spine/src \
		|| { echo "✖ ADR-0013 §5 VIOLATED: the spine imports congress_wtf"; exit 1; }
	@test ! -d packages/contracts \
		|| { echo "✖ ADR-0013 §5: a shared contracts package is a design discussion, not a refactor"; exit 1; }
	@kustomize build k8s/base >/dev/null \
		|| { echo "✖ k8s/base does not build"; exit 1; }
	@kustomize build k8s/base | grep -qE 'talos00|amberdark\.net|cnpg\.io|net\.catalyst\.io' \
		&& { echo "✖ ADR-0006: k8s/base must contain no cluster-specific hostname or CRD"; exit 1; } \
		|| true
	@echo "✓ check passed"

##@ Danger

.PHONY: reset-hard
reset-hard: ## DESTROY all local data (PostgreSQL + Neo4j + stone). Requires confirmation.
	@echo "This permanently deletes the local PostgreSQL volume, the Neo4j volume,"
	@echo "and $${GOVOS_ARTIFACT_ROOT:-.local/stone}."
	@echo ""
	@read -p "Type 'destroy' to confirm: " ans; [ "$$ans" = "destroy" ] || { echo "aborted"; exit 1; }
	tilt down --delete-namespaces || true
	docker compose down -v || true
	rm -rf $${GOVOS_ARTIFACT_ROOT:-.local/stone}
	@echo "✓ local data destroyed"
