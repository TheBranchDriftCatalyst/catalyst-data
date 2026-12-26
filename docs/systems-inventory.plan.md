# Catalyst Devspace — UI & Service Census, and a Remapping Proposal

> ## ⚠ POST-AUDIT — read §12 before acting on anything below
>
> On **2026-12-23** this document was audited by five independent agents against the
> codebase. **48 of 61 numeric claims held exactly. 16 load-bearing claims were
> reversed.** Sections 0–11 below are preserved as the *original* census and still
> contain wrong statements — they are kept so the corrections are auditable, not
> because they are current.
>
> **Authoritative now:**
> - **§12 — Corrections register.** Every reversed claim, with evidence.
> - **§13 — Component & decision register.** Every surface, its base, its decision, its bead.
> - **§14 — Orchestration (Dagster) in scope.**
> - Rendered view: <https://claude.ai/code/artifact/12f2abae-b696-4585-8d39-3298cc4c0d58>
>
> **The one-line summary:** every *measured leaf* in this document was right; every
> *derived figure* — quotient, cross-system sum, superlative — was wrong. And the
> scope was ~30 systems, not 16.


**Goal:** delete all duplication. This is the map that has to exist first.
**Date:** 2026-12-23 · measured, not inferred (greps, `wc`, `lsof`, live OpenAPI). ⚠ = unverified.

> **Scope blew out twice while writing this.** I started with 3 systems, found 5, then 16. Treat any "this is all of it" instinct with suspicion.

---

## 0. The short version

**16 systems** implement at least one of: launch runs · manage lifecycle · display results · browse catalogs · review ground truth · manage models.

Three things I believed going in turned out to be **wrong**, and they matter:

| I claimed | Reality |
|---|---|
| image-compare duplicates catalyst-operator's image gen | **It's a *client* of it.** `images/run.ts:35` → `localhost:9091` |
| ~4,260 L of `components/benchmark/` re-implements catalyst-ui | **~400–700 L does.** The rest measures a different axis |
| 3 hand-rolled selects vs 1 library component | **1 does.** And the library *can't* do what it needs |

The real finding is subtler than "lots of copies": **the most duplicated things are small and shared; the big things are genuinely different.**

---

## 1. Every system, by location

| # | System | Location | Port | Alive? |
|---|---|---|---|---|
| **A** | `catalyst-ui/lib/llm` — **the library** | `catalyst-ui/lib/llm/` · 118 files · 21,434 L | — | **yes** · 7 commits/6mo |
| B | llm-playground (reference consumer) | `catalyst-ui/app/tabs/llm-playground/` | — | demo harness |
| **C** | catalyst-data-ui | `catalyst-data/packages/catalyst-data-ui/` · 123 files · 28,036 L | **5173 ●** | ⚠ **2 commits/6mo** — large, near-frozen |
| **D** | viewer-api | `catalyst-data/packages/media-ingest/.../viewer/` · 4,107 L | **8080 ●** | ⚠ **0 commits in 6mo, still running** |
| E | data-sdk-ui | `catalyst-data/packages/data-sdk-ui/` · 1,815 L | — | ⚠ **zero consumers** |
| **F** | catalyst-data-sdk | `catalyst-data/packages/catalyst-data-sdk/` | — | **most alive** · 10 commits/6mo |
| **G** | the arena | `mac-sdlc-node/image-compare/` · 7,362 L | **7788 ●** | yes · 5 commits/6mo |
| **H** | operator SPA + API | `catalyst-operator/packages/operator-ui/` · client 54,779 L · server 24,264 L | **9091 ●** · 205 paths | **most active** · 66/6mo |
| I | dev_loop harness | `catalyst-operator/packages/harnesses/.../dev_loop/` · 14,823 L | mounted `/api/sandbox` | ⚠ **live API, dead UI** |
| J | operator images | `catalyst-operator/packages/catalyst-images/` · 8,834 L | via H | semi · 2026-10 |
| K | trading-bot backtests | `catalyst-trading-bot/` | ⚠ unpinned | dormant |
| **L** | research-desk | `research-desk/frontend/` · 888 L + FastAPI | 8101 (down) | **undeclared 4th runner** |
| M | catalyst-langgraph | `catalyst-llm/packages/catalyst-langgraph/` | ⚠ | yes |
| N | comfyui-shim | `catalyst-images/gpu/shim/` · 1,098 L | — | semi |
| O | boomtime jobs | `boomtime/internal/jobs/` + `web/.../admin/` | — | **35 commits/6mo** |
| P | scene-engine | `scene-engine/app/` · 3,132 L | — | yes |
| Q–S | catalog-only | `portfoliarr/web/snapshots.py` · `amberdark` · `samson-option` | — | mixed |

Of **59 repos** swept, these are the only ones that qualified.

---

## 2. Capability × system

`●` implements · `○` partial · blank = none

| Capability | A lib | C dui | D va | F sdk | G arena | H op | I harn | J img | L rd | O bt |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 launch benchmark | ● | ● | ● | ● | ● | | ● | | ● | ● |
| 1b launch image-gen | ● | | | | ○*client* | ● | | ● | | |
| 2a start/stop | ○ | ○ | ● | | ● | ● | ● | | | ● |
| **2b pause/resume** | | | | | | ⚠*stub* | ● | | | |
| 2c retry | | | | | ● | | | | | ● |
| 2d queue | | | | | | | ● | ○ | | ● |
| 3 display results | ● | ● | ● | ● | ● | ● | ● | ● | ● | ● |
| 4 browse catalog | | ● | ● | ● | ● | ● | ● | ● | ● | |
| 5 review ground truth | | ● | ● | ● | ● | | ○ | | ● | |
| 6a model list | ● | ● | ● | | ● | ● | ● | ● | ● | |
| 6b preload | | | | | | ● | | | | |
| **6c unload/evict** | ● | | | | ● | ● | | | | |
| 6d download/delete | | | | | | ● | | ● | | |

---

## 3. Duplication clusters — what's actually duplicated

### ✅ Cluster 1 — Extraction scoring · **4 impls, but one is a *contract***

`sdk/benchmark/scoring.py` · `catalyst-data-ui/components/benchmark/` · `arena/core/extraction_scoring.ts` · `viewer-api/routes/bench.py`

The TS port is **knowingly maintained**, not drift. `extraction_scoring.ts:1` cites the Python revision verbatim, and `test_scoring_parity.py:362` resolves `~/catalyst-devspace/workspace/mac-sdlc-node/image-compare`, pipes fixtures through it under `tsx`, and diffs against `score_report`.

**Base: `catalyst-data-sdk`.** Most alive, owns the parity test.

### ✅ Cluster 2 — Model eviction · **3 impls, 3 different endpoints**

| Impl | Mechanism |
|---|---|
| `catalyst-ui/lib/llm/dev/unload.ts:23` | LiteLLM `/v1/chat/completions`, `max_tokens:1, keep_alive:0`. **Errors swallowed** `:40-43` |
| `arena/text/chat.ts:88` | Ollama native `/api/generate`. **Only one that verifies** — asserts `done_reason === "unload"` |
| `operator/routes/inference.py:108` | server-side REST |

**Base: `catalyst-operator`** — the only one that also does preload, show, delete. **But port the arena's verification into it**; silent no-op eviction is how 146 GB of weights stacked up and panicked the box.

### ❌ Cluster 3 — Image generation · **NOT duplication**

`arena/images/run.ts:35` sets `operator = 'http://localhost:9091'`, fetches `/api/inference/images/models`, posts `/api/inference/images/generate`, and `:53` validates `saved.origin === operator` before retrying.

**The arena is already a client of the operator.** Same store, same models, same shim. What's duplicated is only the *comparison UI*: `ArenaTab.tsx` (multi-pipeline) vs `viewer/compare.tsx` (201 L split/swipe/overlay).

### ⚠ Cluster 4 — Agent lifecycle · **one side is orphaned**

`dev_loop/server.py:1184/1243/1254` (stop/pause/resume) is **live HTTP with no consumer**:
- the operator SPA route table (`App.tsx:154-174`) has **no `/sandbox`, no `/benchmarks`**
- the only "benchmark" string in **455 client files** is auto-generated `SandboxService.ts:1456` — zero call sites
- `packages/harnesses` last commit **2026-09-06**; `operator-ui` has 66 commits since

### ⚠ Cluster 5 — Tables & charts · **my claim was too strong**

They measure **different axes**:

| | sorts on |
|---|---|
| `catalyst-ui/compare-results-table.tsx:19` | `ttft · tokps · rt · cost · out` — **serving performance** |
| `catalyst-data-ui/ScoresTable.tsx:9` | `mention_strict_f1 · type_accuracy · proposition_*` — **extraction quality vs gold** |
| `ModelStatsTable.tsx:9` | `duration · tokensPerSec · llmCalls · retries` — **the genuine overlap, ~295 L** |

Honest estimate: **~400–700 L of 6,041 is re-implementation**, not the bulk. `DomainBreakdown` (448 L), `EntityMatrix`, `PropositionMatrix` have no library counterpart.

Both hand-roll SVG for the same stated reason — `CompareGraphs.tsx:7`: *"no charting lib — the data sets are small."*

### ⚠ Cluster 6 — Selects · **hypothesis refuted, and there's a library gap**

Only **one** of the three is the same *kind* of control:

| Impl | What it is |
|---|---|
| `catalyst-ui/shared/DenseSelect.tsx` (802 L) | portal'd combobox, fuzzy, MRU, recency dots |
| `arena/viewer/primitives.tsx:20` (~200 L) | **the real duplicate** — ARIA combobox, typeahead, capture-phase click-away |
| `BenchmarkRunner.tsx:996` `MultiSelect` (38 L) | flat always-open toggle list — **not a combobox** |
| `arena/controls.tsx:106` `Choices` | `<fieldset>` of checkboxes — **not a combobox** |

**And the arena has a legitimate reason.** `primitives.tsx:11`: *"A native `<option>` cannot host a control, and run rows need a delete affordance."* Grepping `DenseSelect.tsx` for `onDelete|Trash|renderOption|trailing` → **zero matches**. **DenseSelect cannot express a per-row delete today.** Swapping it in loses a working feature.

→ **This is a library gap to close, not arena gratuitousness.**

### ✅ Cluster 7 — Snapshot catalogs · byte-identical route shapes

`research-desk/snapshots.py:28-32` and `portfoliarr/web/snapshots.py:16-20` expose the same `/catalog/snapshots{,.css}` HTML pair. Almost certainly copy-paste. `sdk/catalog/` is the library form.

---

## 3b. The duplicates, side by side

Captured live, 2026-12-23. More to follow as the remaining surfaces are reached.

### Run configuration — three implementations

**① `BenchmarkRunner` · :5173/viewer/benchmarks/runner** — *proposed base for configuration*

![BenchmarkRunner](systems-inventory-shots/01-benchmarkrunner-5173.jpg)

Saved configs (left rail) · ensemble/SPO multi-select · NER quorum expression with 8 presets ·
flag matrix · env overrides · CLI preview. **No** prompt, profile, or seed. **No** pause/resume.
Progress is a polled log tail with no counts.

**② the arena · :7788** — *proposed base for run management*

![arena](systems-inventory-shots/02-arena-7788.jpg)

Note three things ① lacks, all visible in the chrome: **`● Connected`** (WebSocket, not 2s polling) ·
**`128 / 128 · 0 failed`** (structured counts + `<progress>`) · **`Prompt profile: standard`**.
Suite tabs Images/Text/Extraction. `Configure run` is the narrower half of ①.

**③ operator image generation · :9091/images** — *and the arena is already its **client***

![operator images](systems-inventory-shots/03-operator-images-9091.jpg)

Single / Arena / Library tabs · model + size + seed/steps · **LoRA rack** · **patch chain** ·
`10 pipelines available`. Far richer than anything in ① or ②.

`arena/images/run.ts:35` → `operator = 'http://localhost:9091'`, then `:59` fetches
`/api/inference/images/models` and `:110` posts `/api/inference/images/generate`.
**This pair is integration, not duplication** — the only duplicated part is the *comparison view*
(`ArenaTab.tsx` vs `viewer/compare.tsx`, 201 L).

### What the pictures settle

| | |
|---|---|
| ① vs ② | **Genuinely disjoint.** ① is the better configurator, ② the better run manager. A merge, not a pick. |
| ② vs ③ | **Not duplication at all.** ② calls ③. |

---

## 4. catalyst-ui version drift — five distribution mechanisms

| Consumer | Pins | Behind |
|---|---|---|
| catalyst-operator | `link:` to source | **current** |
| catalyst-portfolio · system-graph · ahmia · gestalt | 3.0.1 (tarball/link) | current |
| research-desk · portfoliarr | vendored `2.10.0` | 1 major |
| boomtime · fchat-bouncer · logAIrr | `^2.9.0` | 1 major |
| **catalyst-data-ui** | **`^2.1.1`** | **1 major + 8 minors — oldest live consumer** |
| **data-sdk-ui** | **absent** | rolled its own (raw Radix) |
| **mac-sdlc-node** | **absent** | empty `dependencies` |

⚠ **`data-sdk-ui` not depending on catalyst-ui is my error** — it predates the core-library decision and should be corrected.

---

## 5. catalyst-operator ↔ SDK — zero coupling, narrower overlap than assumed

`grep catalyst-data-sdk` across operator pyprojects → **nothing**.

| Capability | SDK | Operator | Verdict |
|---|---|---|---|
| Run storage | `capture/` 1,083 L | `catalyst-images/store.py` sqlite+alembic | **overlap** |
| Artifact capture | `capture/{digest,scrub,bounds}` | `blob_store.py` content-addressed | **overlap** |
| Scoring | `benchmark/` 1,058 L | **none** — `/benchmarks/summary` is event aggregation | no overlap |
| Ground truth | `viewer/review.py` | human-in-loop Q&A `server.py:1166` | **different model** |
| Model management | **none** | `inference.py:87-115` | **runs the other way** |

---

## 6. Remapping proposal

> Ordered so each step is independently shippable and **nothing is deleted before its replacement is proven**.

### Phase 1 — Harvest the orphans *(deletes code, ships nothing)*

| Action | Why |
|---|---|
| Delete `dev_loop`'s `/api/sandbox/benchmarks/*` + pause/resume **or** build a UI | Live HTTP, zero consumers, 3 months stale |
| Delete `data-sdk-ui`'s standalone Radix select | Adopt catalyst-ui instead — my error |
| Dedupe `/catalog/snapshots` into the SDK | Two byte-identical copies |

### Phase 2 — Close the library gaps *(unblocks everything after)*

| Action | Base |
|---|---|
| Add per-row trailing-slot (`onDelete`) to `DenseSelect` | **catalyst-ui** |
| Extract `ModelStatsTable`'s ~295 L into `compare-stats` | **catalyst-ui** |
| Upgrade catalyst-data-ui `2.1.1 → 3.0.1` | — ⚠ 1 major + 8 minors; do this *alone* |
| Make `data-sdk-ui` depend on catalyst-ui | corrects my error |

### Phase 3 — Single-source the engine

| Action | Base |
|---|---|
| **Wire in the partial-run fix** — `reports.py` has zero runtime callers | **SDK** |
| `training.py:222` stop importing from `tests/` | **SDK** |
| Give catalyst-operator run storage + artifact capture from the SDK | **SDK** |
| Give the SDK model management from the operator | **operator** |
| Port the arena's eviction *verification* into the operator | **operator** |

### Phase 4 — Converge the UIs

| Capability | Base | Absorbs |
|---|---|---|
| **Run configuration** | `BenchmarkRunner` | arena's prompt/profile/seed |
| **Run management** | arena `controls.tsx` | into BenchmarkRunner: pause/resume/retry, WS progress, deletion |
| **Result display** | `catalyst-data-ui` | arena's `extraction.tsx` → delete |
| **GT review** | `GroundTruthPanel` | arena's approve⇒rescore, revisions, conflict guard |
| **Image compare** | ⚠ **undecided** — `ArenaTab` vs `compare.tsx` | |
| **Text diff · pixel compare** | arena — **no counterpart anywhere** | port as-is |

### Never merge

`State Inspector` (7,499 L) · `S3Explorer` · operator's workspace/swarm/tickets · boomtime jobs · scene-engine. Different domains that happen to share the word "run."

---

## 7. Risks

1. ⚠ **catalyst-data-ui is near-frozen** — 28,036 L, 2 commits/6mo, **zero unit tests**. The biggest merge target is the least exercised.
2. ⚠ **viewer-api hasn't been committed to in 6 months and is running.** Nobody has restarted it. Changes there are unexercised in practice.
3. ⚠ **The `2.1.1 → 3.0.1` upgrade is the riskiest single step** and gates Phase 2.
4. ⚠ **`data-sdk-ui` may be pre-wiring or abandoned** — recency says in-progress, zero consumers says stalled. Cannot distinguish statically.
5. **Deleting `dev_loop`'s API needs a human call** — live, reachable, just unused *here*.

---

## 8. Open questions

- **Image comparison base:** operator `ArenaTab` or arena `compare.tsx`?
- **Does `dev_loop` have an out-of-workspace consumer?** If not, it's the largest single deletion available.
- **Federation mechanism:** pull (just deleted), contributor push, or shared storage? Every service already shares MinIO — ⚠ evaluate shared storage first.
- **`report.json` vs `benchmark-report.json`** — two conventions coexist, already flagged in-tree at `seed_e2e_s3.py:170`.

---

## 9. Duplication map — which systems collide, and on what

Edge label = the capability they collide on. Thickness is not meaningful; **colour is**.

```mermaid
graph LR
  LIB["catalyst-ui/lib/llm<br/>21,434 L · the library"]
  SDK["catalyst-data-sdk<br/>5,557 L · most alive"]
  DUI["catalyst-data-ui<br/>28,036 L · 2 commits/6mo"]
  ARENA["arena<br/>7,082 L"]
  OP["catalyst-operator<br/>79,043 L · 66 commits/6mo"]
  HARN["dev_loop<br/>14,823 L"]
  SDKUI["data-sdk-ui<br/>1,815 L · 0 consumers"]

  SDK ===|"scoring<br/>PARITY CONTRACT"| ARENA
  DUI ---|"report display"| ARENA
  LIB -.-|"~400-700 L only"| DUI
  LIB ===|"combobox<br/>+ library gap"| ARENA
  LIB ---|"eviction"| ARENA
  OP ---|"eviction"| ARENA
  LIB ---|"eviction"| OP
  ARENA -->|"CLIENT OF<br/>not duplicate"| OP
  OP -.->|"orphaned"| HARN
  SDKUI -.->|"unwired"| DUI

  classDef dead fill:#2a1a1a,stroke:#a33,color:#eee
  classDef live fill:#13261a,stroke:#3a7,color:#eee
  classDef frozen fill:#2a2415,stroke:#a83,color:#eee
  class HARN,SDKUI dead
  class SDK,OP,LIB live
  class DUI frozen
```

**Read it this way:** solid = real duplication · `===` = heaviest · dotted = weak/none · arrow = dependency, not duplication.
Green = actively developed · amber = near-frozen · red = orphaned.

The two red nodes are **24% of the estate's duplicated surface and have no users.**

---

## 10. Movement — what goes where

```mermaid
flowchart TB
  subgraph DELETE["① delete — nothing depends on these"]
    D1["dev_loop /api/sandbox/benchmarks/*<br/>+ pause/resume · 0 call sites"]
    D2["arena viewer/extraction.tsx · 575 L"]
    D3["one of two /catalog/snapshots copies"]
  end
  subgraph CLOSE["② close library gaps — unblocks ③"]
    C1["DenseSelect: add trailing slot (onDelete)"]
    C2["compare-stats: absorb ModelStatsTable ~295 L"]
    C3["catalyst-data-ui 2.1.1 → 3.0.1"]
  end
  subgraph ENGINE["③ single-source the engine"]
    E1["wire in the partial-run fix<br/>reports.py has 0 runtime callers"]
    E2["training.py stop importing tests/"]
    E3["operator ← SDK run storage + capture"]
    E4["SDK ← operator model management"]
    E5["operator ← arena eviction VERIFY"]
  end
  subgraph UI["④ converge the UIs"]
    U1["BenchmarkRunner ← arena<br/>pause/resume/retry · WS · deletion"]
    U2["BenchmarkRunner ← arena<br/>prompt · profile · seed"]
    U3["GroundTruthPanel ← arena<br/>approve⇒rescore · revisions"]
    U4["port as-is: text diff · pixel compare<br/>NO counterpart anywhere"]
  end
  DELETE --> CLOSE --> ENGINE --> UI
```

**Never merged:** State Inspector (7,499 L) · S3Explorer · operator workspace/swarm/tickets · boomtime jobs · scene-engine. Different domains that share the word "run."

---

## 11. LOC tracking — before / after, every repo, every stage

Baselines recorded at `.sdk-cutover-backup/loc-baselines.txt`. All diffs use **`-M`** so a relocation counts as a rename, not as `+N` *and* `−N`.

```
catalyst-data   2bfcb59   portfoliarr  9a5ceaf
research-desk   b63ca6d   mac-sdlc-node 9a3e2b0 (working tree only)
```

### Stage 0 → now (relocate · publish · retire federation · seam · scorer · locking)

| Repo | files | + | − | reading |
|---|---:|---:|---:|---|
| catalyst-data | 138 | 13,911 | 645 | ⚠ inflated — the SDK arrived as a cross-repo copy, so `-M` cannot pair it |
| **portfoliarr** | 85 | 134 | **6,433** | **the real signal** — duplicate SDK tree + federated consumer gone |
| research-desk | 104 | 24,203 | 0 | ⚠ **not new code** — first-ever import of a tree that tracked only `favicon.ico` |
| mac-sdlc-node | 36 | 1,411 | 274 | uncommitted working tree |

### System sizes — the "before" column for every stage after this

| System | now | after ① | after ② | after ③ | after ④ |
|---|---:|---:|---:|---:|---:|
| catalyst-data-sdk | 5,557 | | | | |
| catalyst-data-ui | 28,036 | | | | |
| data-sdk-ui | 1,815 | | | | |
| arena (`image-compare`) | 7,082 | | | | |
| catalyst-ui `lib/llm` | 21,434 | | | | |
| operator (client+server) | 79,043 | | | | |
| dev_loop | 14,823 | | | | |

**Rule for filling this in:** record **net** per repo *and* call out moves separately. A number that drops because code moved to another repo is not a deletion, and conflating the two is how a consolidation reports success while the estate grows.

**Success metric:** total across all systems **goes down**. Any stage where it goes up needs a reason in writing.

---

## 12. Corrections register — what the audit reversed

Ordered by what each breaks downstream. Sections 0–11 above are **not** amended in
place; this table is the correction of record.

| # | Original claim | Reality | Evidence | Breaks |
|---|---|---|---|---|
| R1 | Cluster 1 base is the SDK, "owns the parity test"; drawn `=== PARITY CONTRACT` | **Not a contract.** Both TS tests are `skipif`-gated on an env var and never run by default. The docstring calls the TS "a sibling implementation with its own bugs, not a specification". A live intended divergence on `mention_type_accuracy` is recorded. | `test_scoring_parity.py:13-14,201-212,313,348` | §9 diagram edge; Cluster 1 base rationale |
| R2 | "Wire in the partial-run fix — `reports.py` has zero runtime callers" | True, **and it guards the wrong door**. `reports.py::score_report` has `scope_gold` and zero callers. `scoring.py:317::compute_model_scores` writes **every** `report.json` via `tests/shared/report.py:260`, skips `scope_gold`, and is unguarded. Every report in the estate carries unscoped partial-run scores. | `scoring.py:317`, `reports.py:96,130`, `tests/shared/report.py:260` | Phase 3 ordering — the SDK is only a safe base *after* this |
| R3 | Phase 1: "Delete dev_loop's `/api/sandbox/benchmarks/*` + pause/resume" | **Two unrelated routers share that prefix.** `main.py:259` mounts live k8s pod CRUD (34 assertions); `main.py:287` mounts dev_loop. The action names no router and no file. | `operator-ui/src/server/.../main.py:259,287`; `server/tests/test_sandbox_routes.py` | Executed literally, takes down the live router |
| R4 | Dagit absent from the census | **Already deployed** with launch, queue, retry, terminate, run catalog, results — in the same repo as C/D/E/F. | `k8s/talos00/kustomization.yaml:41,43`; `dagster-ingressroute.yaml:31`; `Taskfile.yml:162-202` | Phase 4 hand-converges a run manager beside a running one |
| **R4-REV** | **R4 above is WRONG and is reversed here.** "Dagit is already deployed with launch, queue, retry, terminate and a run catalog" | **Dagit has not run in 227 days.** `kubectl -n catalyst-data get deploy` → **0/0 for every workload**, `dagster-webserver` included; `get endpoints dagster-webserver` → `<none>`; the only live pods are two CNPG postgres instances. The bring-up commit `caf8d95` ("Phase 1 of the bring-up ladder") is **in no remote branch** — `origin/main` still has `count: 0`, so Argo reconciles a scaled-to-zero stack and reports Synced/Healthy. The HTTP 302 from `dagster.talos00` that fooled me is **Authentik's outpost answering in front of a Service with zero endpoints** — the ingress proves nothing. And the driving commands are broken anyway: `Taskfile.yml:162-202` curls `/graphql` unauthenticated while `dagster-ingressroute.yaml:1-8` documents it as fully SSO-gated. | `kubectl get deploy/endpoints`; `git branch -r --contains caf8d95` → empty; `git show origin/main:k8s/talos00/kustomization.yaml` | **Closes D1 by removing the candidate.** Surface ② is uncontested. |
| R5 | "arena `chat.ts:88` — the only one that verifies; asserts `done_reason === 'unload'`" | **Nobody verifies.** `done_reason` is a comment at `:86-87`; the body is disposed at `:98` without `ok()`/`status()`/`json()`. There are **four** impls, not three — `tests/python/conftest.py:385-395` is the fourth and the only one that can evict a *set* via `/api/ps`. | `chat.ts:86-98`; `conftest.py:376-395` | Phase 3 has no donor — it is new work, not a port |
| R6 | §5: model management "runs the other way", Phase 3 sources it from the operator | **The operator cannot download models at all** — no pull endpoint; its empty state tells the user to run `ollama pull`. The registry owner is mac-sdlc-node's control plane. | `routes/machine/index.tsx:326`; `mac-sdlc-node/{models.yaml, scripts/download-models.py, scripts/cleanup-ollama.py}` | Phase 3 source is wrong; matrix row 6d has no `●` at all |
| R7 | C and D are separate systems | **One system.** vite proxies `/viewer/api` → `:8080`; the API mounts the SPA build at `/viewer/`. | `catalyst-data-ui/vite.config.ts:23-31`; `viewer/app.py:78,118-122` | Double-counted; "make D the leader" is naming what already is one |
| R8 | Risk 2: viewer-api "unexercised in practice" | **Most-exercised surface in the estate** — a three-server Playwright stack boots moto → uvicorn → vite against the real FastAPI handlers. | `catalyst-data-ui/playwright.config.ts:138-190` | Risk 2 inverted; staleness is a *restart* risk, not a change risk |
| R9 | dev_loop 2b `●`, operator 2b `⚠ stub`; "live API, dead UI" | **Reversed.** The operator's working pause/resume is `POST /api/swarm/agent/{id}/interrupt`, wired and unit-tested. dev_loop is *superseded*, not merely unwired. "Zero consumers" omits a 234-line regression suite guarding three shipped bugs on those latches. `dev_loop_v2` (4,558 L, last 2026-07-05) is absent from the census and *more* orphaned. | `agentSend.ts:287`; `RosterContextMenu.tsx:133-143`; `agentSend.test.ts:366-367`; `tests/dev_loop/unit/test_control_cancellation.py` | "Build a UI for dev_loop" would build a second one |
| R10 | §8: "Image comparison base: ArenaTab or compare.tsx?" | **False dichotomy.** ArenaTab has no split/swipe/overlay/diff; the operator *deleted* its comparator (`CompareTab.tsx`, 495 L, `14cd256`). `compare.tsx` is the only one in the estate. §6 already said "no counterpart anywhere", contradicting §3. **Real Cluster 3 duplication, unnamed:** the arena keeps a second image-run store for cells the operator already persists via the provenance headers the arena itself sends. | `ArenaTab.tsx`; `ImagesRoute.tsx:9-13`; `run.ts:112-116` ↔ `images.py:116-118` | §8 question closed; a larger item added |
| R11 | Cluster 7: "byte-identical copies… dedupe into `sdk/catalog/`" | 17 of 95 lines in common, 10 of them blanks — **~7 substantive shared lines**. They differ on store ownership, capture authority and nav. **`sdk/catalog/` has no HTTP layer at all** (210 L Pydantic + one Markdown renderer, zero FastAPI). The real shared library is `testing/snapshots/viewer/browser.py`, already imported by both. | `research_desk/snapshots.py`; `portfoliarr/src/portfoliarr/web/snapshots.py`; `sdk/catalog/` | Phase 1 target is the wrong package |
| R12 | Phase 2: DenseSelect `onDelete` "unblocks everything after" | Gap is real (the row is a `<button role="option">`; the content model forbids interactive descendants) but the fix is **~36 lines, 4 structural**. **Real blockers, unlisted:** mac-sdlc-node has no catalyst-ui dep, **no Tailwind**, 1,357 L bespoke CSS behind an 11-line esbuild script; and **DenseSelect has zero tests in catalyst-ui**. On ARIA the *arena* is the reference. A **second claimant** exists — `ChipCombo.tsx`, 315 L with per-chip removal. | `DenseSelect.tsx:486-533,637-640,721`; `catalyst-tickets/client/src/ChipCombo.tsx:181,247` | Phase 2 cost inverted; adoption is a toolchain migration |
| R13 | "~400–700 L of 6,041 is re-implementation" | Measured cross-repo: **~87–135 L**. The certain win is **58 L intra-repo** — three sort blocks 26-of-29 lines byte-identical. `CompareGraphs.tsx:7` (quoted as the shared rationale) is **wrong about its own file** — zero `<svg>`, renders div bars. | `ModelStatsTable.tsx:60-88` ≡ `ScoresTable.tsx:90-118` ≡ `EntityMatrix.tsx:88-116`; `CompareGraphs.tsx:238-242` | Phase 2's named move is a relocation at ≈0 net |
| R14 | Risk 3: "2.1.1 → 3.0.1 is the riskiest single step" | Substantially safe — the public barrel is **byte-identical** between tags, and the one breaking change (`ForceGraph`) has **zero consumers estate-wide**. Real exposure is **theme-token drift** against a package whose 19 specs all test State Inspector. Drift is 1 major + **9** minors. | `lib/catalyst.ts` v2.1.1≡v3.0.1; `catalyst.css` ±168 | Risk register mis-ranked |
| R15 | `data-sdk-ui` "zero consumers… may be abandoned"; drawn dead-red | **Two commits, both 2026-12-23, 106 s apart.** Its chassis is the only machine-enforced origin-injection in the workspace: a source-reading guard test fails the build on a hardcoded `fetch("/…")`, paired with a 19×3 origin table. | `data-sdk-ui/src/api/client.test.ts:57-95,104-138`; `api/http.ts:97-106` | Keep the chassis; rebuild only the component |
| R16 | Banner: "measured, not inferred" | Every measured leaf held. **Every derived figure was wrong:** 24% → **10.5%**; arena 7,362 → **7,082** (§1 contradicted §9/§11); harnesses last commit 2026-09-06 → **2026-07-22** (read at repo scope); "8 minors" → **9**; "oldest live consumer" → **tied** with `factorio-calculator/app`; "most active" survives only because one row is path-scoped (boomtime the repo: **835** commits); State Inspector 7,499 → **8,615**. | `git log -- <path>`; `wc -l` | §11 ledger; §9 diagram; Phase 2 scope |

### Scope corrections

- **~30 systems, not 16.** §0 says 16 while §1 enumerates 19 (A–S).
- **Missed, with capabilities:** Dagit · logAIrr (20,272 L, 76 commits/6mo, last commit 2026-12-23) · mac-sdlc-node control plane (4,420 L) · pytillery · portfoliarr run lifecycle (real pause/resume/cancel) · `catalyst-operator/packages/knowledge` approval queue · `catalyst-trading-bot` (15,077 L, **107 commits/6mo** — labelled "dormant").
- **`workspace/.scratch/` was never swept** — 18 project directories inside the stated scope; three qualify.
- **"59 repos"** is really **59 top-level directories, 51 of them git repos**.
- **Never-merge list leaked both ways:** `StateInspector` and `S3Explorer` are `/benchmarks`-prefixed pages *inside* the biggest merge target, reading its own run API — they belong in scope. `amberdark` and `samson-option` are pure word collisions and should never have been counted.
- **8th cluster, unnamed:** graph rendering. `catalyst-ui/lib/` carries a **29,205-line graph subsystem** (`InteractiveGraph`, `SystemGraph`, `GraphTour`, `MermaidForceGraph`, `GraphNodeCard`, `lib/graph/` topology/layouts/search) and declares `d3`, `dagre`, `@dagrejs/dagre`, `elkjs`, `@xyflow/react`, `mermaid`. `system-graph` already consumes it (`catalyst-ui/graph/runtime`). But `catalyst-data-ui` re-declares `@xyflow/react` + `@dagrejs/dagre` and hand-rolls `PipelineGraph.tsx` (617 L); portfoliarr re-declares `@xyflow/react` too.

---

## 13. Component & decision register

The tracking table. One row per component that moves, is absorbed, is deleted, or is
explicitly frozen. **Decision** is binding once marked `decided`; `open` rows block
the work that depends on them.

### 13a. Surfaces — the seven that survive consolidation

| # | Surface | Base | Absorbs | Deletes | Decision | Bead |
|---|---|---|---|---|---|---|
| ① | **Run catalog** | new · `data-sdk-ui/src/pages/RunCatalogPage.tsx` | `useRunIndex` + `useGroundTruthList` | — | **decided** | `7py.19` |
| ② | **Run configuration + management** | `BenchmarkRunner.tsx` | arena: prompt/profile/seed · WS progress · pause/resume/**retry** · version guard · deletion | — | **decided** | `7py.20` |
| ③ | **Result display** | `catalyst-data-ui/components/benchmark/` | arena `extraction.tsx` differences view | arena `extraction.tsx` **after** the panel exists | **decided** | `7py.21` |
| ④ | **Ground-truth review** | `GroundTruthPanel.tsx` | arena: approve⇒rescore · revisions · 409 conflict guard | — | **decided** | `7py.22` |
| ⑤ | **Image compare** | arena `compare.tsx` → catalyst-ui | — | — | **decided** (§8 question was malformed) | `7py.23` |
| ⑥ | **Pipeline / system graph** | **catalyst-ui `lib/graph` runtime** | `catalyst-data-ui/PipelineGraph.tsx` (617 L) | catalyst-data-ui's `@xyflow/react` + `@dagrejs/dagre` deps | **decided** | `7py.24` |
| ⑦ | **Snapshot catalog** | `testing/snapshots/viewer/browser.py` | ~40 L route boilerplate from both hosts | — | **frozen** — zero-JS, live host route under `default-src 'none'` | `7py.25` |

**All seven are one view, not two.** The federated form is the same component against the
leader's origin with more publishers in its data. The publisher column collapses on its own
when there is one. *If a surface ever needs a second layout to serve the federated case, the
origin-injection seam has been broken upstream.*

### 13b. Library components — catalyst-ui as the core

| Component | Location | Decision | Why | Bead |
|---|---|---|---|---|
| `DenseSelect` | `catalyst-ui/lib/llm/components/shared/` | **gap-close, ~36 L** — add `onDelete` + `onFocus`, port the arena's ARIA model (`role="combobox"`, `aria-activedescendant`) | Row is a `<button role="option">`; content model forbids interactive descendants. Keyboard contract already on the wrapper, so moving off `<button>` *improves* a11y. | `7py.26` |
| `DenseSelect` tests | — | **write them in catalyst-ui first** | Zero tests there today; only coverage is downstream in catalyst-operator. This is the step Phase 2 calls "unblocks everything after". | `7py.27` |
| `ChipCombo` | `catalyst-operator/packages/catalyst-tickets/client/src/` | **evaluate** — second claimant for per-row delete, 315 L | The never-merge scope valve hid it. Cluster 6 concluded one claimant; there are two. | `7py.28` |
| `arena/viewer/primitives.tsx` | `mac-sdlc-node/image-compare/viewer/` | **do NOT retire in Phase 2** | Arena has no catalyst-ui dep, **no Tailwind**, 1,357 L bespoke CSS, 11-line esbuild script. Adoption is a build-system migration. | `7py.29` |
| `compare.tsx` | arena → `catalyst-ui/lib/llm/components/compare/` | **move as-is** | Only split/swipe/overlay comparator in the estate. Already pure and prop-driven with zero fetches. Needs only the 1-line `onFocus`. | `7py.23` |
| `InteractiveGraph` / `SystemGraph` / `lib/graph` | `catalyst-ui/lib/` · 29,205 L | **adopt as the graph base** | Already the library; `system-graph` already consumes it. `systemGraphMount.ts` already solves per-instance DOM scoping for embedded mounts. | `7py.24` |
| `ModelStatsTable` → `compare-stats` | `catalyst-data-ui` → `catalyst-ui` | **demoted — not a Phase 2 deletion** | Relocation at ≈0 net, which §11's own rule forbids scoring as success. 2 of 7 columns overlap. Blocked behind the `^2.1.1` pin anyway. | `7py.31` |
| 3× sort scaffolding | `catalyst-data-ui/components/benchmark/` | **delete first — −58 L** | 26 of 29 lines byte-identical across `ModelStatsTable` / `ScoresTable` / `EntityMatrix`. Intra-repo, no version bump, no cross-repo risk. | `7py.30` |
| `ActiveGtBadge` | `catalyst-data-ui` (135 L) | **delete** — replaced by the `data-sdk-ui` copy (155 L + 123 L tests) | Live duplicate; the replacement's header already says "MOVED from catalyst-data-ui" but the original was never deleted. **Diff before deleting** — assert the default `storageKey` literal survives. | `7py.32` |
| `data-sdk-ui` chassis | `catalyst-data/packages/data-sdk-ui/src/{api,context}/` | **keep verbatim** | The only machine-enforced origin injection in the workspace. Rebuild only the 155-line component layer onto catalyst-ui. | `7py.19` |

### 13c. Engine components

| Component | Decision | Bead |
|---|---|---|
| `scoring.py::compute_model_scores` | **route through `scope_gold`** — every `report.json` today carries unscoped partial-run scores | `7py.12` |
| `media-ingest/assets/training.py:222` | **stop importing from `tests/`** — production reaches through the deprecated shim into the unscoped scorer. Same defect as above; one ordered step. | `7py.13` |
| `test_scoring_parity.py` | **re-label as a diagnostic, not a contract** — remove the `=== PARITY CONTRACT` edge from §9 | `7py.35` |
| `services/inference.py:231-232` | **read the unload body** — 2 lines + a contract field + a test. Reports success on any 2xx even when Ollama replied `done_reason: "stop"`. | `7py.34` |
| arena `core/record.ts` second image-run store | **collapse** — the operator already persists those cells via the provenance headers the arena sends | `7py.36` |
| dev_loop `/benchmarks/*` | **delete** — zero call sites; replacement already specced at `/api/benchmarks/*` | `7py.37` |
| dev_loop stop/pause/resume | **do NOT delete as a unit** — `delete_run` sits between them driving the same latches, and `test_control_cancellation.py` guards three shipped bugs. Retire the HTTP surface only, never by prefix. | `7py.37` |

---

## 14. Orchestration (Dagster) is in scope

The census treated Dagster as infrastructure and skipped it. It is the estate's run
orchestrator, it is deployed, and the consolidation touches it directly.

### What exists

**Four code locations**, each with its own `Definitions`:

| Code location | Asset modules | In the viewer's `DOMAINS`? |
|---|---:|---|
| `media_ingest` | 18 | ✅ `documents_factory.py:304` |
| `congress_data` | 13 | ✅ `:312` |
| `open_leaks` | 10 | ✅ `:375` |
| **`knowledge_graph`** | **4** | ❌ **absent** |

Plus the SDK's two integration modules — `integrations/dagster.py` and
`integrations/dagster_snapshots.py`.

### Findings

1. **The leader federates 3 of 4 publishers.** `knowledge_graph` is a real code location
   with its own `Definitions` and 4 asset modules, and it is missing from the registry the
   leadership contract will be derived from. Either register it or record why not — silently
   shipping a leadership contract that omits a live publisher is the failure this whole
   effort exists to prevent.
2. **`code_location` is already the publisher namespace.** It maps 1:1 onto the SDK's
   `publisher_id`, and the storage convention
   `<layer>/<code_location>/<group>/<asset>` already namespaces by it. The federation
   substrate exists and is load-bearing in production.
3. **Dagit is a run-management candidate.** It ships launch, queue, retry, terminate and a
   run catalog. **Blocking decision:** adopt it as the base for surface ②, or state in
   writing why not. Until then surface ② is proposed against an unexamined alternative.
4. **Asset-level updates are in scope.** Anything persisting benchmark artifacts, ground
   truth or run metadata should move onto the SDK's `capture/` primitives rather than
   growing its own — in particular `media-ingest/assets/persist_artifacts.py`, which
   hardcodes the dev bucket literal `s3://dagster/...` at `:80,85`.
5. **Never key a catalog on bucket name.** It is `dagster` in dev and `catalyst-data` in
   cluster. Three sites already hardcode the dev literal. `scope_prefix` must be
   bucket-relative.

### DECIDED 2026-12-24 — Dagster is parked, not retired

The owner's call: **Dagster is still needed and will be part of the ETL pipeline, alongside
research-desk — but nothing in this consolidation is Dagster work right now.**

So Dagster leaves the run-management conversation entirely and stays in the census as a
future ETL component. Combined with R4-REV above (it has not run in 227 days), this closes
D1 by **removing the candidate rather than choosing it**.

Consequences:
- Surface ② (`BenchmarkRunner ← arena controls`) is **uncontested**. It is now simply the plan.
- The four Dagster code locations still matter for §13's leadership contract — `code_location`
  remains the publisher namespace — but as a *storage convention*, not a running service.
- Do **not** spend effort reviving the control plane during this refactor. The unpushed
  `caf8d95` is inert (never pushed; the cluster reconciles from `origin/main`) and sits
  *beneath* the entire SDK consolidation on `feature/benchmark-scorer-relocation`. Removing it
  would mean rewriting every commit above it. **Leave it.**

### Blocking decisions

| # | Question | Blocks | State |
|---|---|---|---|
| D1 | Is **Dagit** the run-management base? | Surface ② | **CLOSED 2026-12-24** — no, and it is not deployed |
| D2 | Is **`scope_prefix` storage-agnostic**? | Task 1 of the thinnest slice | **open** |
| D3 | Does `knowledge_graph` join the leadership registry? | The leadership contract's first value | **open** |

D2 is the one that decides whether the roadmap survives its first real follower: the slice
proves federation only among publishers that already share one bucket, while research-desk —
the follower actually wanted — has **zero S3 code of any kind**. If the contract hardcodes an
S3 shape, the slice succeeds and the roadmap stalls.

---

## 15. The thinnest slice — one repo

Scope: **`catalyst-data` only.** The SDK, the leader, the SPA, the chassis and two already
registered followers all live there. No publish, no cross-repo coordination. One line outside
the repo (the devspace `package.json` workspaces entry).

Full task list with per-task verification:
<https://claude.ai/code/artifact/12f2abae-b696-4585-8d39-3298cc4c0d58#slice>

**Net:** −135 L deleted, ~+250 L of contract and page, both constraints proven, three
publishers federated over storage that already exists.

**research-desk is explicitly not the first follower** — zero S3, and index-pinned to the
published `0.2.0` wheel rather than the workspace, so every SDK change it must see needs a
version bump and a publish. `congress_data` and `open_leaks` are free followers already
in-repo and already smoke-tested.

---

## 15b. Estate LOC baselines — all 13 repos

Recorded 2026-12-23 to `/Users/panda/catalyst-devspace/.sdk-cutover-backup/loc-baselines.txt`
— the **devspace root**, one level above `workspace/` and outside all thirteen repos, which is
why looking for it inside a repo finds nothing.

Until now the success metric was a total across **four** repos, not across the estate. The census
grew to thirteen; these rows fix that.

| Repo | Baseline | Last commit | Tracked LOC | Role |
|---|---|---|---:|---|
| catalyst-ui | `33b51d4` | 2026-12-14 | 108,661 | core library · Phase 2 base · **graph base** |
| catalyst-operator | `8bcf159` | 2026-12-19 | 303,166 | host-bound · engine adopts SDK `capture/` |
| catalyst-data | `20c2c69` | 2026-12-23 | 160,959 | destination · SDK home · leader |
| portfoliarr | `c605856` | 2026-12-23 | 53,054 | catalog host · frozen route |
| research-desk | `1eff688` | 2026-12-22 | 11,945 | zero S3, index-pinned · **not** the first follower |
| mac-sdlc-node | `9a3e2b0` | 2026-12-21 | 12,785 | the arena · sole model registry |
| **system-graph** | `2485649` | 2026-12-15 | 13,595 | **reference consumer** of `catalyst-ui/graph/runtime` |
| logAIrr | `b89a5f7` | 2026-12-23 | 38,002 | missed by the census · 76 commits/6mo |
| catalyst-trading-bot | `3873435` | 2026-11-18 | 29,132 | missed · 107 commits/6mo · was called "dormant" |
| boomtime | `7b8e8692` | 2026-12-04 | 233,171 | job queue is the reference impl for matrix row 2d |
| scene-engine | `55e7c2e` | 2026-12-19 | 17,661 | never merged · different domain |
| pytillery | `f22cbb0` | 2026-12-19 | 147,496 | missed by the census entirely |
| catalyst-images | `b6c308b` | 2026-10-05 | 1,295 | comfyui-shim · census row N |
| | | | **1,130,922** | **estate total at baseline** |

**Method.** `git ls-files` filtered to `.ts .tsx .py .go`, excluding `node_modules`, `vendor`,
`extensions`, `dist`, `build`, `.venv`. Tracked files only — which is why the numbers are
reproducible and why they exclude nested repos (`pytillery/playwright`) and gitignored trees.
A first pass using `find` gave pytillery 480,744 and boomtime 337,012; both were vendored code.

**These are whole-repo totals** and therefore differ from the per-component figures in §1 and §2 —
logAIrr is 38,002 here but 20,272 as the subtree the census scoped. Always state the scope.

**The nine new rows carry a zero delta, not a blank.** Their baseline *is* today's HEAD, so
`git diff --shortstat -M <baseline>..HEAD` is genuinely `0/0/0` until a stage touches them. A diff
against no baseline would have been invented.

### Two naming hazards recorded while measuring

1. **There are two different `catalyst-images`.** `workspace/catalyst-images` is its own repo
   (census row N, gpu/shim, `b6c308b`); `catalyst-operator/packages/catalyst-images` is a *package*
   inside catalyst-operator (census row J, 8,834 L, no sha of its own). Do not let a ledger row
   point at the wrong one.
2. **`system-graph` was missing from every earlier list** and it is load-bearing: it already
   consumes `catalyst-ui/graph/runtime` (`renderer/adapter.ts:3`, pinned to the `v3.0.1` tarball),
   which is the existing proof that the graph base works as a consumable library rather than a
   claim about it.

---

## 16. Delivery workflow — decided 2026-12-23

### Branching

**All of this lands on dev branches, with PRs into each repo's main.** No direct
pushes to main in any repo. Every repo in §13 gets its own branch and its own PR so
the diffs stay reviewable per-repo rather than arriving as one cross-repo wall.

| Repo | Branch | Merges into |
|---|---|---|
| catalyst-data | `feature/sdk-consolidation` | `main` |
| mac-sdlc-node | `feature/image-generation-snapshots` *(current)* | `main` |
| catalyst-ui | `feature/graph-and-select-gaps` | `main` |
| catalyst-operator | `feature/sdk-consolidation` | `main` |
| portfoliarr · research-desk | `feature/sdk-consolidation` | `main` |

PR bodies cite the bead and the surface number from §13. A PR that deletes code
states what proves the replacement — §13's ordering rule is the review gate, not a
suggestion.

### Taskfile ownership — decided 2026-12-24

There are exactly **two kinds** of Taskfile, and the distinction is load-bearing:

1. **Repo-owned** — each repo's own Taskfile knows how to spin *that repo* up for Tilt dev.
2. **Orchestrator** — indexes and aggregates the repo-level Tiltfiles, bringing several up together.

**A repo's Taskfile owns everything inside that repo**, for the purpose of spinning that repo
up under Tilt. That is a *dev-environment* rule and nothing more.

> ### It does NOT mean mac-sdlc-node keeps `image-compare/`
>
> **`image-compare/` is the migration source. Moving it is the entire point of this effort.**
> I briefly recorded the opposite here and it was wrong.
>
> The T3 / G split is therefore **not** a census artifact — it is the **migration boundary**:
>
> | | | |
> |---|---|---|
> | **G — `image-compare/`** | **moves out, and dissolves** | engine → `catalyst-data-sdk` · `compare.tsx` → `catalyst-ui` (surface ⑤) · `controls.tsx` → `BenchmarkRunner` (surface ②) · `extraction.tsx` → catalyst-data-ui (surface ③, after the differences panel exists) |
> | **T3 — the control plane** | **stays** | `models.yaml`, `scripts/download-models.py`, `scripts/cleanup-ollama.py`, `Taskfile.yaml`. The estate's sole model registry; nothing else can host it |
>
> So `mac-sdlc-node/Taskfile.yaml` ends this effort owning a Tilt rail over the **control plane**
> and over whatever it consumes from the SDK — not over a benchmark harness, because the harness
> will not live there.

### Environments

**Local-first. Tilt stays the whole system until dev is stable.**

- Everything runs under the local Tilt rail. No talos00 manifests are written for the
  consolidated surfaces yet.
- **Talos manifests come last** — authored only once dev is stable and the surfaces
  are working end to end. Writing them earlier means maintaining two deployment
  descriptions of a shape that is still moving.
- This is also why D1 (Dagit as the run-management base) can stay open a little
  longer: Dagit is already deployed on talos00, but the slice runs locally and does
  not depend on it.

**Consequence for the slice:** every verification step in §15 is a local command —
`uv sync`, `uv run pytest`, `yarn test`, `yarn test:e2e:smoke`. None of them need the
cluster, and none should be rewritten to.

---

## 17. Matrix verification — all 169 cells

The matrix shipped with **31 of 169 cells individually verified**. The other 138 were filled
in by pattern and labelled *"treat as unverified rather than as a finding."* On 2026-12-24 four
agents verified every one. **20 glyphs were wrong.**

The split mattered: 51 cells asserted a capability (those can be *fabricated*), 87 asserted
absence (those can be *incomplete*). Each agent had to state the search it ran before confirming
an absence — an unsearched blank is how all 87 got there.

### The 20 corrections

| cell | was | is | evidence |
|---|---|---|---|
| A · 1b launch image-gen | ● | **○** | `ImagePromptForm.tsx:7` — "the consumer wires the actual POST". Form + gallery only |
| A · 2a start / stop | ◐ | **●** | `chat/store.ts:745` `stopStreaming`; `CompareView.tsx:337` "Stop all" → `useCompare.ts:120` |
| A · 4 browse catalog | — | **○** | `engine/panels/NodeRunsList.tsx:5-11` lists stored runs; `:18` run-detail routing out of scope |
| **F · 1 launch benchmark** | ● | **—** | `benchmark/__init__.py:19-27` is scorer + reports + console. No `[project.scripts]`, no `__main__.py`; the only `subprocess` is `capture/locking.py:196` → `/sbin/mount` |
| H · 1 launch benchmark | — | **◐** | `Taskfile.yaml:93` `eval:golden` → `eval_harness/cli.py`, but `replay.py:276-283` uses an in-process `TestClient` with `model="test-model"` (`:251`) and one fixture |
| I · 1 launch benchmark | ● | **◐** | `/benchmarks/*` is **GET-only**; `event_store.py:339-395` aggregates cost/tokens/p50/p95. No dataset, scorer or suite exists |
| I · 2c retry | — | **◐** | turn-level twice: contract self-repair `graph.py:202-230` (emits `repair.v1`), operator span replay `server.py:2094`. Run-level absent — `parent_run_id` is "reserved for future" |
| **L · 5 review ground truth** | ● | **◐** | inspect-only. `replay.py:1` "Never refresh or accept baselines"; `README.md:172` "Replay never promotes a candidate baseline". No write path exists |
| K · 2a start / stop | — | **◐** | start `api/runs.py:145`; stop **deliberately refused** — `fleet.py:428-430` "cancellation is ctrl-C here" |
| **O · 1b launch image-gen** | — | **●** | `api.ts:1102` → `label_images_admin.go:274` enqueues `label-image` → `worker.go:340` `client.Generate(...)` → shim → PNG persisted `:347` |
| O · 4 browse catalog | — | **○** | `jobsExplorerConfig.tsx:51,115,164` groupable explorer over the 500 most recent jobs |
| T1 · 2c retry | ● | **◐** | op/asset only — `bill_tail.py:55` `RetryPolicy(max_retries=2)`; **no `run_retries:`** in `dagster-instance.yaml` |
| T1 · 2d queue | ● | **◐** | config is real (`dagster-instance.yaml:25-32` `QueuedRunCoordinator`, gpu limit 5) but the draining daemon is at **0 replicas** |
| T1 · 3 display results | ● | **◐** | stock `dagster/dagster-k8s:1.13.0`, zero project UI code. Displays orchestration events + asset metadata, **not** eval results |
| T1 · 4 browse catalog | ● | **◐** | stock Asset Catalog; all four code locations at 0 replicas → empty by construction |
| T2 · 2c retry | — | **○** | whole-investigation re-run via the same Start button (`InvestigatePanel.tsx:316`). No retry affordance, no resume-from-failure |
| **T3 · 1b launch image-gen** | — | **●** | `test_image_gen.py:120` POSTs `/v1/images/generations` across 3 pipelines, asserts PNG magic bytes |
| **T3 · 6b preload** | — | **●** | `conftest.py:398-418` `_ollama_prewarm`, `keep_alive: "5m"`, 2× prewarm budget `:456-457` |
| T3 · 3 display results | — | **○** | `test_vision.py:85-91` per-model tok/s + excerpt; `conftest.py:484-531` writes `response.txt`/`meta.json` |
| **T3 · 1 launch benchmark** | — | **○** *(delegating, transitional)* | `Taskfile.yaml:556-562` launches the encoder benchmark — but its body is `node image-compare/core/extraction.ts run`, i.e. it **wraps the code that is migrating to the SDK**. The control plane delegates; it does not implement. After Phase 3 this same wrapper calls the SDK, and the glyph stays `○` |

### What this changes about the plan

- **The SDK cannot launch anything.** It is a scorer. "Base for the engine" means *scoring*, not
  *running* — which makes `7py.12` (route `report.json` through `scope_gold`) the entire substance
  of the SDK's engine role, not one item in it.
- **research-desk cannot review ground truth.** It drops out of surface ④ as a participant.
- **boomtime's queue is the only real queue in the estate** — `store.go:71` `FOR UPDATE SKIP LOCKED`,
  claim-owner CAS on every write, attempt-refunding requeue, heartbeat + stale-run reaper, per-kind
  concurrency caps, durable log capture, 2,100+ lines of tests. Dagster's is a config line that is
  not running; boomtime's is an implementation that is.
- **The dev-loop UI was deleted, not never-built.** Commit `f340992` removed `packages/dev-loop`
  and its React UI, orphaning ~55 of the 62 lifted endpoints. Residue: `routes/engine/index.tsx:759`
  renders `KickoffForm` only for `run_endpoint === '/api/sandbox/runs'`, but the only harness that
  declares one declares `/api/swarm/spawn` (`harness_manifest.py:53`). The form is unreachable.
- **A FOURTH unverified eviction.** `mac-sdlc-node/tests/python/conftest.py:385-395` POSTs
  `keep_alive: 0` and swallows every `httpx.HTTPError` — "Best-effort: silent on failure" — with no
  `done_reason` check. It runs **between every model in the suite**. Four implementations, zero
  verifications.

### Two integrity problems in the matrix itself

1. **It double-counts one implementation.** `H · 1b` is `●` purely by composition — the operator
   client mounts `ImagesRoute` from `@catalyst/images-ui` (`App.tsx:171`) and the server mounts the
   catalyst-images proxy (`main.py:246`). **H and J are the same files.** In a census that counts
   duplication, a column re-counting its own package inflates the result.
2. **"6d is unique to mac-sdlc-node" contradicts the matrix's own marks** on H and J. After
   correction H is `◐` (delete, no pull) and J is `✗` (neither), so the claim now holds — but it
   was asserted before the cells were checked.

### Capabilities with no row at all

Found while verifying, none represented: saved run configurations (full CRUD, `bench_runner.py:47-72`)
· an in-browser results warehouse (OPFS DuckDB-WASM + SQL pane + Parquet export, `dev/metrics/db.ts:18-23`)
· image modify/inpaint (`images.py:200` + a 386-line `EditImageModal`) · crash recovery and orphan
reclaim (`controller.ts:286-309`, detects dead worker PIDs incl. Playwright's detached group)
· run-plan fingerprinting (`profiles.ts:59-65` — a queued run refuses to execute if the registry
changed underneath it) · span-level replay with lineage (`server.py:2094`) · spend caps and paid-run
consent (research-desk) · fleet grid sweeps (`engine/fleet.py:416`).

---

## 18. Cluster 9 — LLM model runners · the one the census missed entirely

Raised by the owner 2026-12-24: *"we have llm model runners in multiple places. The SDK might
need run utils that get used everywhere."* Mapped the same day.

**15 implementations · ~44,200 LOC measured · 0 of 15 verify model eviction.**

That last number is the headline. Across 29 files examined there is **no `/api/ps` re-query, no
`done_reason` read, no post-eviction confirmation anywhere in the estate.** Cluster 2 reported
this for three implementations and was directionally right and numerically low by five times.

### Verdict: justified — but **not** in `catalyst-data-sdk`

A shared run-utils layer pays for itself. The SDK is the wrong home, for three reasons that are
all machine-enforced rather than matters of taste:

1. Its runtime dependencies are **`beautifulsoup4` + `pydantic` only** (`pyproject.toml:38-41`).
   Anything needing `httpx` or `openai` becomes an optional extra or a Protocol the host implements.
2. `tests/architecture/test_package_boundaries.py` AST-walks into function bodies, so a lazy
   import cannot hide a boundary breach.
3. **Two of the implementations are Go and one family is TypeScript.** A Python package cannot
   serve logAIrr or the arena at all.

**Proposed home: `catalyst-contracts-core`** — 393 L, pydantic-only, already cross-repo.

### The smallest version that pays for itself — three items

| # | Item | Why it is shared | Cross-language? |
|---|---|---|---|
| 1 | **Transient-classification table, as data** | Every runner re-invents which errors are retryable. Model it on bookorbit's `AiProviderErrorKind` + per-kind policy (`ai-client.service.ts:61-66`), the richest taxonomy in the estate — **not** on `_retry.py:49`. Emit as **JSON** so Go and TS can consume it. | ✅ the only one that is |
| 2 | **`verify_eviction`** | 0 of 15 do it. One function, one contract. | Python first |
| 3 | **reserve → dispatch → validate gate** | Reference design is **bookorbit** (TypeScript — read as a spec, not code to port): worst-case cost charged *before* dispatch (`ai-client.service.ts:615-628`), monthly + per-feature caps with the lower winning, job-scoped reservations netted against job spend, one persisted `ai_usage` row per attempt with four token classes plus `costMicros`. The Python side should satisfy that spec using the `SourceReservation`/`SourceUsage` fields **the SDK already defines and nobody populates**. | Python first |

### Split rankings — no single implementation is the reference

- **Retry *classification*:** bookorbit (exact-value tests pin the schedule, `:426-428`).
- **Retry *mechanics*:** `_retry.py` (AWS full-jitter at `:82`) — and it has **zero tests**,
  while bookorbit has no jitter at all (fixed `[5s, 20s, 60s, 120s]`, `:23-25`).
- **Response validation / SSRF:** ahmia — 8 hostile origins including a userinfo-smuggled
  `127.0.0.1:11434@outside.invalid`, each asserting `opener.assert_not_called()`
  (`test_vectorstore.py:46`), i.e. the guard fires before any socket opens.
- **Dialect selection:** bookorbit, and deliberately non-heuristic — `ai-url.ts:170-172`:
  *"Never guesses from a key's prefix: proxies issue keys that start with `sk-` like OpenAI's."*
  Contrast `nuextract.py:191`, which sniffs `":11434" in base_url`.
- **Cost accounting:** nobody in production. `dagster_io/bench/llm_costs.py` has a correct
  formula and **zero production callers** — grep for `compute_cost_usd|COSTS_USD_PER_M_TOK`
  returns only the module and its own test. Two of its four cloud keys don't match the configured
  fleet either.

### Three defects this surfaced, all verified by direct read and filed

- **`7py.45` (P0) — the benchmark reports fabricated throughput and zero dollars.**
  `benchmark_harness.py:1039-1042` estimates tokens as `chars // 4` and
  `(mentions + assertions) * 50`, persists them as `tokens_per_sec`, and averages them into the
  run footer. A grep for `prompt_tokens|completion_tokens|usage|eval_count` across all 2,188
  lines returns **zero**. This is the harness comparing `gpt-4o` and `claude-sonnet-4` against
  locals. And `test_phase_a_per_encoder_stats.py:189` asserts `tokens_per_sec` is non-zero —
  locking the heuristic in rather than catching it.
- **`7py.46` (P0) — `bench_runner` TOCTOU plus argv/env injection.** The `_MAX_CONCURRENT = 1`
  check releases `_runs_lock` at `:295` before `Popen` at `:321`, so two concurrent `POST /run`
  calls both spawn — defeating the cap whose stated rationale is GPU thrashing. `extra_args`
  and `env_overrides` are unvalidated passthrough from an HTTP body into argv and child env
  (`LLM_API_KEY`, `PYTHONPATH`, `LD_PRELOAD`); the `# noqa: S603` justifies argv's *shape*, not
  its *contents*. Loopback-only is the mitigation, not the fix. And `"ok"` means exit-0-only
  while the harness swallows its report write — **a run in which every model failed can surface
  as `ok`**.
- **`7py.47` (P1) — fix the harness's `ollama stop` call site before adding any verifier.**
  `:2072` has no `check=True`, discards both streams, and sits in a loop where an unwrapped
  `TimeoutExpired`/`FileNotFoundError` kills the run. Verification layered on that makes the run
  *more* fragile.

### What this does to the SDK's role

Verification already established the SDK **cannot launch anything** — it is a scorer. Cluster 9
says run-utils should not live there either. So the SDK's role in this consolidation narrows
honestly to: **capture, scoring, and the leadership contract.** Run orchestration belongs to the
hosts; the shared *vocabulary* belongs in `catalyst-contracts-core`.

---

## 19. Decisions from the artifact review — 2026-12-24

Recorded from annotations on the published census. Owner decisions, not audit findings.

### 19a. UI layering — three tiers, and the SDK delegates

> *"this is sort of the spine that everything else is going to use, with catalyst-ui being the
> component ui spine, sdk will deliver its own ui sdk that delegates to the spine."*

| Tier | What it is | Role |
|---|---|---|
| **`data-sdk-ui` chassis** | origin injection, transport, context, query-key namespacing | **the spine** — everything mounts through it |
| **`catalyst-ui`** | `lib/llm` + the 29,205 L graph subsystem | **the component spine** — all rendering |
| **SDK UI package** | pages composed from the two above | **delegates down**, never reimplements |

This settles something §13 left vague. The chassis is kept (R15) *because* it is the spine — its
machine-enforced origin injection (`client.test.ts:104-138` fails the build on a hardcoded
`fetch("/…")`) is exactly the invariant a spine must hold. And rebuilding `ActiveGtBadge` onto
catalyst-ui (`7py.32`) stops being cleanup and becomes **the reference example of the delegation
pattern** — the first component proving a page can compose catalyst-ui through the chassis.

**The failure mode to guard:** the SDK needs one thing catalyst-ui does not expose, shortcuts into
chassis internals, and pins them as de facto public API. The guard already exists and should be
extended rather than reinvented — the source-reading test that bans hardcoded origins is the same
mechanism that can ban reaching past the component layer.

### 19b. dev_loop — delete **both** v1 and v2

> *"delete both"*

**19,381 L** (v1 14,823 + v2 4,558). Widens `7py.37`, which scoped the deletion to
`/benchmarks/*` and explicitly kept stop/pause/resume.

Three consequences, the first needing a deliberate yes:

1. **The human-in-loop Q&A goes with it.** `server.py:1166`, `:1176-1181` — the audit found
   **no counterpart anywhere in the estate** and marked it "stays". Deleting both removes it.
2. `test_control_cancellation.py` (234 L) goes too, with the three shipped bugs it guards. Correct
   *if* the latches go — a suite outliving its subject is the thing to avoid.
3. **Unmount by router, never by prefix.** `main.py:287` is dev_loop; `main.py:259` is live k8s pod
   CRUD with 34 assertions, and they share `/api/sandbox`.

Consistent with `f340992`, which already removed `packages/dev-loop` and its React UI. This
finishes a deletion that was started and left half-done.

### 19c. Federation — API mount, not shared storage

> *"not sure shared storage will work, cant we have each service sort of mount itself to the
> central location over the api?"*

Reopens D2 (`7py.17`) with a stated preference.

| | Shared storage | API mount |
|---|---|---|
| Ownership | bucket layout is shared surface | each service owns its data |
| Reads | one consistent view, simplest | network-dependent; a slow service degrades the central view |
| Cost | permissions sprawl, "who owns this path" | a registry, caching, a staleness policy |
| Reach today | **3 of 7 services** | **the UI half already exists** — every surface takes its origin by injection, and the chassis origin table already carries a research-desk origin |

**Two warnings to answer before any code.** A pull-based federated catalog was already retired
here — for zero consumers *and* an unauthenticated cross-publisher provenance hole. So API mount
needs **an auth story between services** and **a named consumer** first, or it rebuilds what was
deleted. And the not-in-slice list rejects new HTTP transport before the contract is proven.

**They can coexist**, and that is the recommendation: the three publishers already on one bucket
stay; services without S3 mount by API. That also answers the snapshot question — each service
serves its own from its own repo, so **nothing has to move**.

**Consequence for `scope_prefix`:** under a mixed model it cannot be a bucket path. It must be an
opaque, storage-agnostic locator — exactly the constraint already flagged as the one deciding
whether the roadmap survives its first real follower.

### 19d. Dagster and the SDK meet at the graph

> *"we write the sdk annotated graph in dagster code location then we test it with our sdk
> provided test frameworks."*

The clean statement of the boundary, and compatible with Dagster being parked: **Dagster runs the
ETL pipelines; the SDK provides the annotation vocabulary and the test frameworks.** They meet at
the graph definition, not at run management.

It also explains why `graph/` (`GraphTimeline`, `append_event`, 145 L) matters more than its size
suggests — it is the SDK's half of that seam, and it was the one subpackage that was untracked
when this effort began.

### Still open from the review

- **Does anything outside `catalyst-devspace` call `:9091/api/sandbox`?** A tree search cannot see
  another machine, a script kept elsewhere, or a scheduled job. **Blocks 19b.**
- **Which services did "these others" mean?** The census says 3 of 7 share MinIO, and never names
  the other four.
- **Should research-desk adopt S3 anyway?** Proposed, not decided. It would make `scope_prefix`
  safe as a bucket path — but 19c's mixed model removes the need.

