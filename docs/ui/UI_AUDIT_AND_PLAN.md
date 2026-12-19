# ReplaySmith UI: audit, inventory and plan (Prompt 33, phases 1-2)

Branch `ui-v2`, based on `method-v2` (`0294f2f`; backend 715 passed / 2 skipped / 0 failed, DemoShop 42, TaskBoard 19). Audited 2026-12-19 by reading code, not documentation. Nothing is pushed or merged.

## 1. What exists

**Backend (`apps/backend/src/replaysmith`)**: a FastAPI control plane (`main.py`, `/api/v1`, SQLAlchemy session, CORS, correlation-id middleware) with routers for workflows (`POST /workflows/ingest/har`, `/preview`, value-graph, template, replay, verify-reproduction, minimize, necessity, synthesize), minimizations, necessity, synthesis, localization, replays and repairs (including `agent/start|status|iterations|trace`). Persistence is the filesystem `WorkflowArtifactStore` (`storage/workflows/...`) plus `storage/<stage>` result folders. **There is no SSE/WebSocket/event mechanism anywhere** (grep for StreamingResponse, EventSource, websocket: no hits), no unified "analysis/run" object, no HAR-validation endpoint with redaction, and no repository-validation endpoint.

**Earlier UI (branch `demo-ui`, unmerged, based on an older commit)**: Next.js 14 presentation app (7 pages, dark slate styling, snapshot mode), a read-only `demo_api` on 127.0.0.1:8100 (artifact-id registry that excludes ground truth, DemoShop storefront proxy, one-at-a-time subprocess job manager, mock budget proxy), launchers `scripts/demo.ps1` and `demo-stop.ps1`, a Chrome-DevTools-protocol screenshot driver. `frontend/` on this branch holds only ignored leftovers (`node_modules`, `src/lib`). I do not merge it; I reuse its patterns (artifact registry, job manager, snapshot approach, screenshot driver) by copying selected paths.

**Research artifacts** (read-only inputs): `storage/research/*` (minimization comparison, flow comparison dev, final evaluation, TaskBoard runs, http-class improvement, evidence quality), `storage/benchmarks/*` (localization report, synthesized tests, ablation specs), stage outputs per bug in `storage/benchmarks/ground_truth/BUG-00x/pipeline_results*.json` (that directory is evaluator-only: the files also hold fixes and `known_defect`, so only allow-listed result keys are read and nothing is served raw), HAR fixtures in `apps/backend/tests/fixtures/har/`.

## 2. Capability inventory

| Capability | Status | Evidence | UI consequence |
|---|---|---|---|
| HAR ingestion, value graph v1 | Implemented | `engine/ingestion`, `rebinding`; `validation/replay_check.py:76` | live ingest stage on upload |
| Value graph v2 (structural flows) | Experimental, opt-in | `rebinding/correlation/structural_flows.py`; `WorkflowValueAnalyzer(flow_mode="v2")` | badge EXPERIMENTAL; cannot be used for synthesis |
| Deterministic HTTP replay and fingerprints | Implemented | `engine/replay`, authorized origin `127.0.0.1:8001` only | Request Replay Viewer (phase 3), live only for supported targets |
| **Browser (Playwright) replay, screenshots, DOM, video** | **Not implemented** | no Playwright dependency or capture code in the repo; DemoShop and TaskBoard are API-only | "Browser view" tab UNAVAILABLE with the reason; no browser-only controls |
| ReplayDD, ddmin, ProbDD, cdd_lite | Implemented (cdd_lite, ProbDD are our re-implementations; cdd_lite opt-in) | `engine/minimization`, `baselines/` | Algorithm Lab (phase 5) |
| Per-candidate minimization traces | **Partial** | engine keeps `MinimizationStep`/`CandidateEvaluation` at run time; stored experiments keep counts and final sets only (`results.jsonl`: evaluations, outcome_counts, final_keys) | phase 5 records traces with an additive wrapper outside sealed files; until then "trace not recorded" |
| Necessity Map | Implemented, TRIGGER claim retired | `engine/necessity`; roles emitted SETUP / NOISE / SYMPTOM / UNCLEAR (TRIGGER unreachable) | show emitted labels; "essential" is a derived view (not NOISE), labelled as such |
| Regression-test synthesis | Implemented; `null_safe` opt-in; v2 graph incompatible (unresolved `{{value...}}`) | `engine/synthesis` | show ingest mode used and any placeholders |
| Spectrum fault localization | Implemented; control-dependence opt-in | `engine/localization` | ties as intervals |
| Evidence packages C0/C1/C2 + leak scan | Implemented | `engine/repair/spec_builder.py` | stored specs viewable (they are agent-visible by design) |
| ValidationEngine | Implemented, DemoShop only; host and Docker modes | `engine/validation` | stored verdicts and `ran_in`; live job phase 7 |
| Docker sandbox spec | Implemented (validation); live CPU/memory not collected | `engine/validation` docker runner | "not collected" unless measured |
| Budget proxy, ledger, GeminiUpstream | Implemented, mock upstream only; real adapter never called | `engine/budget` | read-only panel; no key input |
| Aider adapter | Implemented, mock rehearsal only; host venv, proxy-only egress | `engine/repair` | "weaker than Docker", never "containerized" |
| Repair orchestrator, experiment runner, reporter | Implemented (mock rehearsal) | `engine/experiment` | real use deferred (key + billing) |
| PR adapter, CI monitor | Implemented: dry-run, local bare remote, mocked API only | `engine/github` | label DRY-RUN / MOCK |
| Unified run model + events | **Not implemented** | no code | built in phase 2 (`workspace_api`) |
| HAR validation + redaction, repo validation | **Not implemented** | no code | built in phase 1 |
| Frontend design system / workspace shell | Not implemented (old demo has a different, dark, 7-page presentation UI) | `demo-ui:frontend` | built in phases 1-2 |

## 3. Backend gaps and how they are closed (additive, new modules only)
1. **HAR validation and redaction**: new `workspace_api/har.py` (size, depth, entry limits; redacts cookies, authorization, tokens, passwords, API keys; never fetches remote content; target compatibility check by hosts and paths against DemoShop and TaskBoard).
2. **Repository validation**: new `workspace_api/repo.py`. The URL is parsed offline; the two reference applications are selectable as local fixtures. A read-only, unauthenticated GitHub metadata check is implemented but **off by default** (opt-in environment flag), so a normal run makes no network call; no token is ever read.
3. **Run model and events**: new `workspace_api/runs.py` (durable run folder under `storage/ui_runs/`, JSONL event log with monotonic `seq`, per-run lock) and `events.py` (SSE with `Last-Event-ID` resume, polling the log, duplicates impossible by `seq`). It does not replace the engine's artifact store; it indexes it.
4. **Runner**: one job at a time (fixed ports, DemoShop cart race), visible queue state, cancel only for processes the runner started. **Phases 1-2 execute the HAR ingestion and value-graph stages for real; later stages are reported `not_started` or served as STORED analyses**, because arbitrary uploads cannot run the full pipeline (stages are coupled to DemoShop and TaskBoard).
5. **Stored analyses**: new `workspace_api/stored.py` materialises runs for the reference bugs from stored result files (allow-listed keys only), events marked `source: stored` with artifact path, mtime and sha256.

## 4. Data-source map per screen
| Screen | Source | Badge |
|---|---|---|
| Overview | run index, pipeline capability table | LIVE (index) / DEFERRED stages |
| New Analysis | HAR parsed now; repo checked offline | LIVE RUN (validation) |
| Replay | request-level events (phase 3) | LIVE RUN or STORED |
| Workflow | value graph from the store (phase 4) | LIVE RUN or STORED |
| Algorithm Lab | recorded traces and stored experiments (phase 5) | STORED / EXPERIMENTAL |
| Tests, Localization | stored synthesized test and localization report (phase 6) | STORED |
| Repair and Sandbox | validation verdicts; repair DEFERRED (phase 7) | STORED / DEFERRED |
| GitHub | dry-run adapter (phase 8) | DRY-RUN / MOCK |
| Settings and Budget | environment presence (yes/no only), freeze and plan files | STORED |

## 5. Decisions
* **Browser replay**: not available; a Request Replay Viewer is built instead (no fake pixels).
* **Event transport**: SSE over a persisted JSONL log (no new infrastructure).
* **Frontend**: reuse Next.js 14, Tailwind 3 (installed). Add `lucide-react`, locally bundled `@fontsource` fonts (no CDN), vitest + Testing Library for component tests, and Playwright driven with the installed Edge for end-to-end tests if it installs without a browser download; otherwise the existing DevTools-protocol driver.
* **Executed now**: phases 1 (design system, shell, Overview, New Analysis, API foundation) and 2 (run model, events, workspace shell). Phases 3-8 are not started.
