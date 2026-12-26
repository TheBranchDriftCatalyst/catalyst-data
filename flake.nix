{
  description = "catalyst-data — Dagster ingestion plane, knowledge graph, media and leaks pipelines, and the gov-os Catalyst Spine (PostgreSQL-authoritative institutional map + Neo4j projection + React explorer)";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs =
    { nixpkgs, ... }:
    let
      # one dev shell per platform, so it works on the mac and on linux CI
      forEachSystem =
        f:
        nixpkgs.lib.genAttrs [
          "aarch64-darwin"
          "x86_64-darwin"
          "x86_64-linux"
          "aarch64-linux"
        ] (system: f nixpkgs.legacyPackages.${system});
    in
    {
      devShells = forEachSystem (pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            # ── Python ─────────────────────────────────────────────────────
            # python313 is here to be the INTERPRETER uv builds the venv from;
            # the venv's own site-packages is what code imports, so there is no
            # withPackages env to maintain. Matches requires-python = ">=3.13"
            # across every package in the repo, and the 3.13 in .python-version
            # -- which is the pin that actually binds, since requires-python is
            # only a floor.
            #
            # Chosen over 3.14 (the host's default) because Dagster, psycopg and
            # the Neo4j driver all carry proven 3.13 wheels; 3.14 risks turning
            # `uv sync` into a source build, and uv WILL take 3.14 unmolested --
            # measured 3.14.7 here before .python-version existed. The whole
            # repo moved off 3.12 on 2026-10-09, when gov-os merged in.
            python313
            uv # the resolver — uv.lock, `uv sync`, `uv run`

            # ── Node / TS ──────────────────────────────────────────────────
            nodejs_24
            yarn # CLASSIC 1.22 — the workspace root's packageManager field
            # forces yarn, and catalyst-ui is on lockfile v1. SPEC §2.2 names
            # pnpm; that deviation is recorded in ADR-0006.

            # ── Dev loop ───────────────────────────────────────────────────
            tilt # `make dev` / `tilt up` — the primary loop (ADR-0006 §3)
            kubectl
            kubernetes-helm # not used by our manifests; kubectl/kustomize need it absent-safe
            k3d # the dev cluster lives in catalyst-devspace/infra/k3d
            kustomize # `kustomize build k8s/base` is a pre-commit invariant

            # GNU Make 4.x. The host ships 3.81 (2006), which lacks .ONESHELL
            # and several functions the Makefile uses. SPEC §16 mandates the
            # Makefile target set, so a modern make is a hard requirement, not
            # a preference.
            gnumake

            # ── Databases, client-side only ────────────────────────────────
            # The servers run in k3d (Tilt) or in compose; these are the CLIs
            # for `make psql` and migrations run from the host.
            postgresql_17 # psql, pg_dump — client only, no server started

            # NOT cypher-shell. Two reasons, and the first one is fatal:
            #   1. nixpkgs has no `cypher-shell` attribute at all. The name is
            #      also not a valid Nix identifier — `cypher-shell` parses as
            #      the subtraction `cypher - shell`, so writing it bare is an
            #      "undefined variable 'cypher-shell'" evaluation error, not a
            #      missing-package error. The only nixpkgs path to the binary is
            #      the full `neo4j` package, which ships the SERVER too.
            #   2. Which the block at the bottom of this list already forbids:
            #      a second neo4j on PATH is how you debug the wrong database.
            # Ad-hoc Cypher goes through the pod that owns the data:
            #   kubectl exec -n gov-os sts/neo4j -- cypher-shell -u neo4j -p ...
            # The StatefulSet's readiness probe uses the in-container binary,
            # which is the honest place for it anyway.

            # ── Lint / hygiene ─────────────────────────────────────────────
            ruff
            jq
            yq-go # k8s manifest assertions in `make check`

            # ── NOT in this shell, on purpose ──────────────────────────────
            #
            # dolt / beads — `bd` owns .beads/ and nixpkgs can ship an older
            #   dolt than the one that wrote the store. Putting an older dolt
            #   in front of that data on every `cd` is a corruption risk, so
            #   `bd` stays on the Homebrew binary that owns it. This mirrors
            #   catalyst-operator's flake, which documents the same decision.
            #
            # docker — Docker Desktop owns the daemon and the socket on this
            #   machine; a nixpkgs CLI against it invites version skew.
            #
            # go-task — the house uses Taskfile elsewhere, but SPEC §16 names
            #   the Makefile targets and §17.1 gates acceptance on them, so the
            #   Makefile is canonical here. See ADR-0012's Taskfile decision.
            #
            # neo4j / postgresql SERVERS — they run in containers. A second
            #   copy on PATH is how you end up debugging the wrong database.
          ];

          shellHook = ''
            echo "gov-os devshell — python $(python3 --version | cut -d' ' -f2), uv $(uv --version | cut -d' ' -f2), node $(node --version)"

            # Tilt deploys to Kubernetes. The host's default context is the
            # PRODUCTION talos cluster, so warn loudly here as well as failing
            # hard in the Tiltfile.
            ctx="$(kubectl config current-context 2>/dev/null || echo none)"
            if [ "$ctx" != "k3d-catalyst-dev" ]; then
              echo "⚠  kube context is '$ctx', not 'k3d-catalyst-dev'."
              # NOTE the quoting. This used to read `make dev` with backticks:
              # the shellHook is an INDENTED Nix string, where a backtick is a
              # literal character, so bash received real command substitution and
              # RAN `make dev` — i.e. tilt up — in the one branch that only fires
              # when the context is the PRODUCTION cluster. preflight would have
              # aborted it, but the warning was swallowed either way.
              echo "   'make dev' will refuse to start. Fix with:  make kube-context"
            fi
          '';
        };
      });
    };
}
