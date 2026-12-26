# gov-os — Catalyst Spine
#
# CANONICAL TASK RUNNER. SPEC §16 names these targets and §17.1 gates acceptance
# on them ("a clean checkout must start PostgreSQL, Neo4j, API, projector, and UI
# using documented commands"), so the names are a contract, not a preference.
# The real implementation is the `spine` CLI; this is a thin naming layer over it.
# See ADR-0002 for why there is no Taskfile (one repo, one task runner).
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
migrate: ## Run PostgreSQL (Alembic) migrations. The Neo4j projection schema is NOT implemented.
	$(SPINE) migrate postgres
	@# The `$(SPINE) migrate neo4j` line is deliberately ABSENT rather than commented out at
	@# the end of a pipeline. It exits 1 (the capability does not exist), and `.SHELLFLAGS`
	@# carries `-e`, so including it made this entire target fail after PostgreSQL had
	@# migrated successfully — `make migrate` could never complete.
	@#
	@# Both obvious repairs are wrong. Restoring the old exit-0 stub would make the target
	@# report success for a schema it never created, which is the defect the CLI change fixed.
	@# Appending `|| true` would swallow a real failure once the command IS implemented.
	@# So the target does the half that exists and SAYS which half it skipped.
	@echo "ℹ PostgreSQL migrated. The Neo4j projection schema was NOT applied:"
	@echo "  \`spine migrate neo4j\` is not implemented and exits non-zero by design."
	@echo "  Add it back to this target in the same change that implements it."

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

.PHONY: openapi
openapi: ## Regenerate the committed OpenAPI schema. Offline — no server, no database.
	@# ADR-0015 §8 names this target. The DRIFT CHECK is deliberately not here: it lives
	@# in tests/test_openapi_contract.py::test_committed_schema_is_current, so it runs in
	@# the offline suite as well as in `check`, and reports a real diff rather than a
	@# `git diff --exit-code` exit status with no explanation.
	uv run spine openapi --out packages/catalyst-spine/openapi.json
	@# ADR-0015 §6's pipeline: one committed schema, two generated TypeScript artifacts. The
	@# shell gets its own copy because the client lives in the MODULE and the shell must not
	@# import a module except through its registry entry — §6 authorises exactly this:
	@# "it generates its own copy from the same committed schema... duplication of a
	@# GENERATED artifact regenerated from one source and verified by a dirty-tree check".
	@test -d packages/web/node_modules \
		|| { echo "✖ packages/web/node_modules is missing — run 'make bootstrap' first."; exit 1; }
	cd packages/web && yarn --silent openapi
	@echo "✓ openapi.json + both generated TS clients regenerated — commit them if they changed"

.PHONY: check
check: ## Lint, type-check, and verify architectural invariants
	@# `uv run` on BOTH, deliberately. A bare `ruff` resolves to whatever the nix
	@# devshell or the host PATH supplies, and the two disagreed on formatting — the
	@# devshell shipped a newer ruff than pyproject.toml pins. CI and local must run
	@# the same binary or `check` is advisory rather than a gate.
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy packages/catalyst-spine/src packages/congress-wtf/src
	@# TypeScript, which this gate ran NONE of until now. ADR-0015 named it as gap 1:
	@# `packages/web` has carried a `lint` script (`tsc --noEmit`) since the scaffold and
	@# no gate invoked it, so the UI was the one surface in the repo with no type check.
	@# Added BEFORE the UI MVP rather than after, because a gate introduced after the
	@# code it governs starts out red and gets skipped.
	@#
	@# Fails rather than skips when node_modules is absent. A gate that silently passes
	@# when its toolchain is missing is worse than no gate — it reports success for work
	@# it did not do, which is the failure mode this repo refuses everywhere else.
	@test -d packages/web/node_modules \
		|| { echo "✖ packages/web/node_modules is missing — run 'make bootstrap' first."; exit 1; }
	cd packages/web && yarn --silent lint
	@echo "── frontend invariants (ADR-0015 §7, §8, §10) ──"
	@# §10 / SPEC §15: the admin token lives in UI memory and NOWHERE else. Matched on
	@# USAGE (`localStorage.` / `localStorage[`) rather than on the bare word, because every
	@# occurrence in this repo today is prose EXPLAINING the prohibition — a guard that fails
	@# on its own documentation is a guard that gets deleted.
	@! grep -rnE '(localStorage|sessionStorage)[[:space:]]*[.[]|document[[:space:]]*\.[[:space:]]*cookie|import\.meta\.env' \
		packages/web/src packages/web/contract packages/*/web/src 2>/dev/null \
		|| { echo "✖ ADR-0015 §10: the admin token must never reach localStorage, sessionStorage, a cookie, or a VITE_ variable (Vite inlines VITE_* into built assets — SPEC §15's prohibited case)"; exit 1; }
	@# §7 shell carve-out: the shell owns /health/* and /v1/projection-status; every other
	@# /v1/ path belongs to a module. `schema.d.ts` is EXCLUDED because it is generated from
	@# the full spine schema — the real enforcement is `readPlatform`'s signature, which only
	@# accepts a member of PLATFORM_PATHS, and that is a compile-time restriction a grep
	@# cannot express.
	@! grep -rn '"/v1/' packages/web/src --include='*.ts' --include='*.tsx' \
		| grep -v 'schema\.d\.ts' | grep -v '/v1/projection-status' \
		|| { echo "✖ ADR-0015 §7: the shell reached a /v1/ domain path. Those belong to a module."; exit 1; }
	@# §5: the module contract is TYPES ONLY, so `verbatimModuleSyntax` erases every import
	@# of it and no runtime edge exists between a module and the shell.
	@! grep -nE '^(export[[:space:]]+(const|let|var|function|class)|export[[:space:]]+default)' \
		packages/web/contract/index.ts \
		|| { echo "✖ ADR-0015 §5: packages/web/contract must have no runtime export"; exit 1; }
	@# §6: regenerating the committed client must be a no-op. A drifted contract has to
	@# surface as a diff rather than as a runtime surprise.
	@#
	@# Compared by CONTENT into a temp directory, not with `git diff`. The first version used
	@# `git diff --quiet` and PASSED VACUOUSLY, because git diff only compares TRACKED files
	@# and these artifacts were still untracked — so the guard reported success having
	@# compared nothing. Byte comparison holds whether or not a file is committed yet, and
	@# needs no git at all.
	@set -e; tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	 uv run spine openapi --out "$$tmp/openapi.json"; \
	 cmp -s "$$tmp/openapi.json" packages/catalyst-spine/openapi.json \
	   || { echo "✖ ADR-0015 §6: packages/catalyst-spine/openapi.json is stale. Run 'make openapi'."; exit 1; }; \
	 cd packages/web; \
	 ./node_modules/.bin/openapi-typescript ../catalyst-spine/openapi.json -o "$$tmp/module.d.ts" >/dev/null 2>&1; \
	 cmp -s "$$tmp/module.d.ts" ../catalyst-spine/web/src/api/schema.d.ts \
	   || { echo "✖ ADR-0015 §6: packages/catalyst-spine/web/src/api/schema.d.ts is stale. Run 'make openapi'."; exit 1; }; \
	 cmp -s "$$tmp/module.d.ts" src/platform/api/schema.d.ts \
	   || { echo "✖ ADR-0015 §6: packages/web/src/platform/api/schema.d.ts is stale. Run 'make openapi'."; exit 1; }
	@echo "── architectural invariants ──"
	@# import-linter operates on the whole import GRAPH, so it catches the indirect
	@# path (spine -> helper -> congress_wtf) that ruff's banned-api cannot see.
	@# Contracts live in pyproject.toml [tool.importlinter]. See gov_os-iai.
	uv run lint-imports --no-logo
	@! grep -rn 'import congress_wtf\|from congress_wtf' packages/catalyst-spine/src \
		|| { echo "✖ ADR-0013 §5 VIOLATED: the spine imports congress_wtf"; exit 1; }
	@test ! -d packages/contracts \
		|| { echo "✖ ADR-0013 §5: a shared contracts package is a design discussion, not a refactor"; exit 1; }
	@# ALL THREE kustomizations, not just the base. Three separate comments — in the
	@# Tiltfile, in k8s/talos00/kustomization.yaml, and in k8s/ARCHITECTURE.md — claimed the
	@# overlays were built by this gate. They were not: only k8s/base was, so a YAML or
	@# patch-path error in either overlay reached ArgoCD or Tilt instead of CI.
	@for d in k8s/base k8s/local k8s/talos00; do \
		kustomize build $$d >/dev/null || { echo "✖ $$d does not build"; exit 1; }; \
	done
	@# ADR-0006's cluster-specificity invariant. `db.catalyst.io` was MISSING from this
	@# pattern, and it is the group of `CatalystCNPGAppDB` — the Crossplane composite for the
	@# authoritative database, i.e. precisely the cluster-only CRD the rule exists to keep out
	@# of the base. Measured: adding k8s/talos00/appdb.yaml to a copy of k8s/base built clean
	@# and matched nothing. A positive control (a talos00 hostname) did fire, so the gate was
	@# working — just not on the case that matters most.
	@kustomize build k8s/base \
		| grep -qE 'talos00|amberdark\.net|cnpg\.io|db\.catalyst\.io|net\.catalyst\.io' \
		&& { echo "✖ ADR-0006: k8s/base must contain no cluster-specific hostname or CRD"; exit 1; } \
		|| true
	@# Secret references, which the grep above does not and cannot express — a secretKeyRef is
	@# structural, not a string pattern. k8s/base/kustomization.yaml and k8s/README.md both
	@# claimed a secret reference in the base "fails the build"; nothing checked it.
	@kustomize build k8s/base | grep -nE '^[[:space:]]*(secretKeyRef|secretName):' \
		&& { echo "✖ ADR-0006: k8s/base must contain no secret reference — those belong in an overlay"; exit 1; } \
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
