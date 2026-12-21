# ReplaySmith demo storyboard, scenarios and gap list (Prompt 40, Phase 0)

Branch `demo-e2e` (from `v5-runner`). Everything below was verified in the repository on 2026-12-21; nothing here claims an effect of ReplaySmith evidence on repair success.
**Allowed claim:** an autonomous end-to-end pipeline (failure replay, minimization, regression test, localization, evidence package, repair agent through a budget proxy,
independent validation, PR package) that stops at a human approval gate. It never merges.

## 1. Scenario choice (with evidence)

| | Scenario | Application | Why |
|---|---|---|---|
| **Primary** | `hb002`: *cannot add items to the cart after cancelling an order* (stock only partly restored) | `demo-shop-l` (clean derived app, no bug gate, single-commit workspace) | Pilot-1 (C0, 4 attempts, model `gemini-3.8-flash`): **accepted 4 of 4**, largest output 1,227 tokens, **no output-cap hit**, INR 0.61 to 0.93 per attempt. Whole analysis chain exists for it (reproduced 9/9, ReplayDD 9 to 5 interactions, 1-minimal, synthesized regression test discriminates 5/5 buggy fail, 5/5 fixed pass, localization quality HIGH). |
| **Second** | `hb004`: *checkout rejected after the session token is refreshed* | `demo-shop-l` | Accepted 2 of 4 in pilot-1 (the other two hit the 4,096 output cap, which the demo ceiling of 8,192 addresses; this is a demo setting, not a research result). Shortest analysis (about 4 minutes if run live). |
| **Not offered** | DemoShop `BUG-001` (fixed coupon treated as percentage) | `demo-shop` | **Cannot run clean.** Its source carries the answer-bearing annotation `Controlled Benchmark Defect: BUG-001 ...` and a `settings.bug_mode` gate (`checkout_service.py:126-128`), the v4 validity problem. A workspace built from it is not leak-free, so it is excluded rather than patched. |

`hb001` and `hb003` are not offered: 3 of 4 and 2 of 4 pilot-1 attempts hit the output cap respectively. One reliable scenario beats several partial ones.

## 2. Storyboard (target 8 to 10 minutes)

Badge vocabulary: **LIVE RUN** (executed now), **STORED RESULT** (replayed from a file, with path and hash), **FIXTURE** (recorded input), **MOCK** (scripted upstream, `plumbing_only`). A stored result is never shown as live.
Times are measured on this laptop (Docker Desktop up).

| # | Stage (`demo_stage`) | Audience sees | Badge | Time | Fallback if it fails |
|---|---|---|---|---|---|
| 1 | `setup` | clean workspace built with the defect injected; 57 source files, 3,781 lines; **0** bug gates or annotations; runtime leak scan clean | LIVE | 1 s | none needed (local) |
| 2 | `har` | the recorded session: 9 entries, 10 values redacted, target compatible | FIXTURE | <1 s | none needed |
| 3 | `detect` | the failing request: `POST /api/v1/cart/items -> 400`; detector rule shown (status >= 400 only) | FIXTURE | <1 s | none needed |
| 4 | `replay` | failure **reproduced** on the buggy app (fingerprint `a84ce9d4...`), **not** reproduced on the clean app | LIVE | 11 s | stored `HB-002_reproduction.json` |
| 5 | `minimize` | ReplayDD v1: 9 -> 5 interactions, 1-minimal, 14 evaluations | STORED (live is about 100 s) | 0 s stored / 100 s live | stored result is the default |
| 6 | `analysis` | necessity labels (Setup / Noise / Unclear; TRIGGER retired), regression test (5 steps; buggy fails 5/5, fixed passes 5/5), localization top line in a tie group | STORED (live adds about 5 min) | 0 s stored | stored result is the default |
| 7 | `evidence` | the **ReplaySmith evidence package** (885 tokens, 10 sections), leak scan clean | STORED | <1 s | none needed |
| 8 | `repair` | Aider through the **budget proxy** (token auth, reservation before every call, one request, no retries) | MOCK / LIVE RUN (real) / STORED RESULT | about 75 s mock; real about 60 to 90 s | `--repair stored` golden bundle |
| 9 | `validate` | independent validation in Docker: patch policy, visible test, existing suite, failure reproduction, secret scan, **held-out suite verdict** (contents never shown) | same as stage 8 | inside stage 8 | stored verdict |
| 10 | `pr_package` | branch name, two-commit plan (test first, patch second), PR body with evidence, verdict, risks, "AI-generated, needs human review"; **dry run** | same | <1 s | none needed |
| 11 | `final` | `AWAITING_HUMAN_APPROVAL`; merge never automatic | same | <1 s | none needed |

Honest statements the presenter makes (also placed in the PR body): supported targets are DemoShop, TaskBoard and demo-shop-l only; the repair agent runs on the host with
network egress limited to the budget proxy (weaker isolation than Docker); CI on the sandbox repository was green on the buggy `main` until a regression test is added;
the research study of whether evidence helps repair is in progress and no effect is claimed; costs are locally computed, not Google-verified.

## 3. Gap list: what is LIVE-capable, STORED-only or missing

| Pipeline stage | State today | What Phase 3 (UI wiring) must add | What Phase 4 (PR flow) must add |
|---|---|---|---|
| HAR load and redact | **LIVE-capable** (`workspace_api.har`) | an upload path already exists in the UI (`/new`); hb scenarios need to be listed | n/a |
| Failure detection, replay confirmation | **LIVE** (11 s) | show fingerprint and clean-app control from `events.jsonl` | n/a |
| Minimization | LIVE-capable via `pipeline_runner` (about 100 s), **STORED** by default | live progress is one block, not per candidate; stored default is fine for the room | n/a |
| Necessity map, synthesis, localization | LIVE-capable (about 5 min together), **STORED** by default | the UI knows these stages; `hb*` runs are not registered in `workspace_api.stored.BUGS` (only BUG-001..003), so the pages cannot open them yet | n/a |
| Evidence package | **STORED** text (built by the spec builder from the canonical workflow); live re-packaging is not wired | an "evidence" view: the UI stage list has no `evidence` id (the event carries `demo_stage: evidence`, `stage: null`) | n/a |
| Repair | UI **Repair page is a hard-coded "deferred" view** (`lab_views.repair_view`); the engine path (Aider + proxy + mock/real upstream) works end to end | start/stop/resume through the demo API; paid-step approval gate with the worst-case cost; preflight panel (key present boolean, budget remaining, Docker, ports); automatic fallback to STORED RESULT with a banner | n/a |
| Validation | **LIVE** (Docker, frozen engine) | per-stage verdict table; never show held-out contents | n/a |
| PR package | **dry run only** (files under the run directory) | show PR body and commit plan; no push button | `scripts/real_pr_demo.ps1` has a PowerShell 5.1 stderr bug (unvalidated wrapper); two-commit flow to the sandbox repo; every push needs the owner's typed approval |
| CI | template only; never run on GitHub | show "not run" honestly | read the required check `test` on the sandbox PR |
| Source vocabulary | UI event sources are `live / stored / fixture / none`: **there is no `mock`** | add a `mock` source and badge (the run files already emit it) | n/a |

## 4. Event contract the UI will consume (already emitted by the runner)

`storage/demo/<run>/events.jsonl`, one JSON object per line, append-only, fsynced: `run_id, seq, ts, stage` (existing UI stage id or null), `demo_stage` (one of 11), `kind`
(`run_created, run_started, stage_started, stage_completed, stage_failed, stage_status, log, awaiting_approval, run_completed, run_failed`), `source`
(`live, stored, fixture, mock`), `payload` (counts, hashes, labels, artifact paths only). `manifest.json` carries per-stage status, seconds, source and artifact hashes;
`state/<stage>.json` carries each stage's result. Nothing in them holds a key, a prompt, a completion, held-out text or ground-truth text.

Frontend-consumable fields by need: current stage and status (`stage_started/completed`), start and completion timestamps (`manifest.stages[*].started_at/finished_at`),
evidence package location (`evidence` payload `location`), replay and minimization metrics (`replay`, `minimize` payloads), repair status and patch summary (`repair` payload
`category`, `patch_summary`), regression test results (`analysis.regression_test`), independent validation verdict (`validate` payload), PR preparation and human approval
status (`pr_package`, `awaiting_approval`).

## 5. Update after Prompt 41 (Phase 3 UI wiring and Phase 4 local PR flow)

What changed against the gap list in section 3:

| Gap | Now |
|---|---|
| UI source vocabulary had no `mock` | `MOCK` badge added (`Source` type, `SourceBadge`, API stage sources); every stage row shows exactly the source recorded in that stage's event |
| `hb*` not registered | the demo API (`/api/ui/demo`) serves `hb002` and `hb004`; the existing analysis pages are untouched |
| Repair page hard-coded "deferred" | new **Live demo** page (`/demo`, "Repair demo" screen): scenario picker, three modes, pre-flight, Start / Stop / Resume, stage timeline (polled every 1.5 s), artifact tabs, paid-step gate, final-state panel. The old per-analysis Repair tab still says deferred and now links to it |
| Evidence stage id | the evidence stage appears in the demo stage table (`evidence`, source STORED); the 12 stages of the existing overview are unchanged (an end-to-end check asserts exactly 12) |
| PR package dry run only | stage 10 now writes `pr/plan.json` (branch `replaysmith/demo-<scenario>-<timestamp>`, commit 1 = regression test only, CI expected RED; commit 2 = model patch, CI expected GREEN), `PR_BODY.md`, `regression_test.py` and, for an accepted real run only, `patch.diff`. A mock run never carries a patch (its reply is the reference fix) |
| `real_pr_demo.ps1` PowerShell 5.1 stderr bug | fixed (git runs as a child process, stderr captured separately, success decided by exit code); reproduced the old failure first (`NativeCommandError` on a `git apply` whitespace warning) and confirmed the new wrapper succeeds |
| Two-commit flow, every push typed by the owner | `-Package` mode with `-Stage Test / Fix / Both`; real pushes need the allow-list, the token variable, the repository name typed, `PUSH TO SANDBOX` typed, and an interactive terminal. Rehearsed only against a local bare remote and a mock API |
| CI | still **not run on GitHub**; `docs/DEMO_PR_SANDBOX_PLAN.md` holds the options and the owner's commands |

Modes on the screen (default first): **Stored run** (offline, about 1 s: every stage is STORED RESULT or FIXTURE, never LIVE), **Live replay + stored repair** (needs Docker; replay is
LIVE RUN, repair and validation are STORED RESULT), **Mock rehearsal** (needs Docker; repair and validation are MOCK, no diff is shown), **Live real repair (paid)** (one model request
through the budget proxy; refused by the API without the typed word `approve` and without every runner guard). If a live step or the pre-flight fails, the screen shows a banner
"STORED RESULT (live failed: ...)" and opens the stored run; the "Replay stored run" button always works offline.

Ten-minute click path: Live demo -> pick hb002 -> Start stored run -> read the timeline (each row has its source badge) -> Evidence package tab -> Necessity and localization tab ->
Regression test tab -> Validation tab (seven stages) -> Patch tab (local only, never exported) -> PR body tab -> read the final panel ("ReplaySmith never merges"). Optional: Live
replay + stored repair to show the replay turning LIVE.
