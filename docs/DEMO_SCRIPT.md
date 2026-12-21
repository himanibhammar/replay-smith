# ReplaySmith demo script (8 to 10 minutes, click by click)

Screen: the **Live demo** page, `http://127.0.0.1:3100/demo`. Live scenario: **hb002** (cannot add items to the cart after cancelling an order). Second scenario: **hb004**, shown as a **stored result**
(its real run used 6,175 of the 8,192 output tokens, so a live rerun could hit the cap). Everything is local; the room's network is not needed.
The earlier command-line walkthrough (one command per pipeline stage) is kept in [DEMO_SCRIPT_CLI_COMMANDS.md](DEMO_SCRIPT_CLI_COMMANDS.md); use it only for deep-dive questions.

Timings below come from a rehearsal through the demo API on 2026-12-21 (`python scripts/demo_rehearsal_api.py`): stored run about 5 s; live replay + stored repair about 64 s (the replay
stage took 47 s that day, 9 to 11 s on an idle machine); mock rehearsal about 4 minutes that day (80 s earlier). Do not use the mock mode in the room.

## Before the room

1. Laptop on the charger, sleep disabled, Docker Desktop running, notifications off.
2. `scripts\demo_preflight.ps1` must print **GO** (warnings are explained in the output). Then, in your own PowerShell window: `scripts\demo_start.ps1` (run it directly, not through a pipe).
3. Open `http://127.0.0.1:3100/demo`. Browser zoom 100 to 110 percent. Keep the recorded video file open in another window as the last-resort fallback.
4. Stop afterwards with `scripts\demo_stop.ps1`.

## Opening pitch (30 seconds)

"Software fails in production and someone has to turn a bug report into a fix. ReplaySmith starts from a **recorded failing session**, reproduces the failure deterministically, shrinks it to the
essential steps, builds a regression test and localization evidence, lets a repair agent propose a patch under a hard money budget, and then **validates that patch independently** before a person is
asked to approve it. It never merges anything. What you will see is the whole chain on one application, with a badge on every step saying whether it is live, stored, a fixture or a mock."

## Click path

| Time | Click | Say | Point at | If it fails |
|---|---|---|---|---|
| 0:30 | Open **Live demo** | "Three things before any run: what this claims, what is real, and whether the machine is ready." | The grey banner (no claim that evidence improves repair; supported targets; host isolation is weaker than Docker). The footer legend for the badges. | Page blank: the API is down. Run `scripts\demo_start.ps1`; if that fails, play the video. |
| 1:00 | Read the **Pre-flight** panel | "The model key is never shown to this page; it only learns yes or no. Budget so far is a few rupees." | Key present: yes/no; budget remaining; demo spend; Docker; price valid until. | Pre-flight says Docker not running: continue with **Stored run** only. |
| 1:30 | Pick **hb002**, mode **Live replay + stored repair**, click **Start live replay** | "The replay is live right now. Everything after it is a stored result from one real model run, labelled as such." | The timeline: each row has its own badge. "Replay confirmation" turns **LIVE RUN** (about 10 to 50 s). | Live step fails or Docker is down: a banner "STORED RESULT (live failed: ...)" opens the stored run by itself. Say so out loud and carry on. |
| 2:30 | Read the replay row | "The recorded failure reproduces on the buggy app and does **not** on the clean app: that is the control." | `POST /api/v1/cart/items -> 400`, fingerprint, clean app: not reproduced. | n/a |
| 3:00 | Tab **Necessity and localization** | "ReplayDD cut nine recorded steps to the five that matter, in 14 evaluations. The labels are Setup, Noise or Unclear (four, four and one here); the old TRIGGER label is retired because it never fired. These come from a stored analysis, not a live run." | Minimization 9 to 5 interactions, 1-minimal, 14 evaluations (stored result); the tie group in localization (a range, not a verdict). | Tab shows "withheld": the leak scan blocked it; say so and move on. |
| 3:45 | Tab **Regression test** | "A test written from the recording. It fails on the buggy application five times out of five and passes on the fixed one five out of five." | The test header and the five steps. | n/a |
| 4:15 | Tab **Evidence package** | "This text is what the repair agent is given: 885 tokens, leak-scanned. It contains no fix and no held-out test." | Sections list; leak scan clean. | n/a |
| 4:45 | Point at the **Repair agent** row | "One real request to `gemini-3.8-flash` through the budget proxy, recorded earlier: 778 output tokens, INR 0.83 locally computed. The proxy reserves the worst case before the call, makes no retries, and the key never leaves it." | Badge **STORED RESULT**; cost label "locally computed". | Never say it ran just now. |
| 5:30 | Tab **Validation** | "Seven independent stages in Docker: patch policy, static checks, the visible test, the existing test suite, failure reproduction, a secret scan, and a suite the agent never saw. Its contents are never shown." | The seven PASS rows; "independent suite". | n/a |
| 6:15 | Tab **Patch** | "Two lines changed. This diff is the model's own output; it is shown on this machine only and is never in an export." | `local only` note; the two small hunks. | Diff not available: the sidecar is missing; show the summary instead. |
| 6:45 | Tab **PR body**, then the final panel | "The package for a pull request: the evidence, the seven verdicts, the cost, the risks, and the line that matters: **ReplaySmith never merges.** The run ends at *awaiting human approval*." | "Dry run: nothing was pushed"; two planned commits (test first, patch second). | n/a |
| 7:30 | Switch to **hb004**, mode **Stored run**, **Start stored run** | "A second bug, replayed from its recording in five seconds. Its real repair used 6,175 tokens, close to the 8,192 ceiling, so I show it as stored rather than risk a cap hit live." | All badges STORED RESULT or FIXTURE; nothing says LIVE. | Always works offline. |
| 8:15 | OPTIONAL: red-to-green CI (see below) | "The same branch with the test commit alone is red; with the patch commit it is green." | The PR page, the two checks. | Play the recording. |
| 8:45 | Open **Research status** (side navigation) | "What is not done: the study of whether this evidence improves repair is still running, the first benchmark was invalid, the second found a harness bug. No effect is claimed." | The caveat badges. | n/a |
| 9:15 | Close | "Autonomous from a failing recording to a validated, reviewable patch, with a hard budget and a human gate." | | |

### OPTIONAL segment: red-to-green CI (2 minutes)
Show it **only** if the owner has set up and verified the sandbox pull request ([DEMO_PR_SANDBOX_PLAN.md](DEMO_PR_SANDBOX_PLAN.md), option a). The CI workflow has never run on GitHub; the local rehearsal ran
the same steps (commit 1 RED, commit 2 GREEN on the pushed trees). Otherwise play the recorded video of that segment and say it is a recording.

### Fallback ladder (say what happened, never hide it)
- **Live step fails** (Docker, a port, a runner crash): the page opens the stored run with the banner "STORED RESULT (live failed: reason)". Rehearsed on 2026-12-21 by removing Docker from the API's PATH: the request was refused with a 409, the banner appeared, the stored run completed.
- **Docker down:** Stored run only.
- **No network at all:** Stored run works (the page loads nothing from outside this machine; checked in a browser).
- **The page itself is broken:** play the recording; the screenshots are in `docs/demo-screenshots` and `docs/ui/screenshots/phase_3`.
- **Button "Replay stored run"** always works offline.

## Q&A cheat sheet (short, honest answers)

1. **How is this different from Copilot or SWE-agent style tools?** Those start from an issue text and a codebase. ReplaySmith starts from a recorded failing HTTP session, reproduces it deterministically, shrinks it, builds its own regression test and evidence, and validates the patch independently before a human sees it. We do not claim our repair is better than theirs.
2. **What is the research contribution?** The pipeline from a failure recording to a validated patch with a hard cost bound, and honest measurement: for example ReplayDD v2 failed its pre-registered adoption rule and is not adopted. Whether the evidence helps a repair agent is an open study.
3. **Why Aider and Gemini?** Aider is an existing open edit-loop agent, so what we test is the evidence and the validation, not a new agent. `gemini-3.8-flash` is cheap (introductory price to 2026-12-31) and fits an INR 250 total budget.
4. **Is the benchmark valid?** The first one (v4) was not: too easy and partly leaked. The second (v5) pilot found a harness defect (the output cap hid the answer in 6 of 16 attempts). The study is paused until after this demo. We make no effect-size claim.
5. **What stops it merging?** No merge code exists in the demo path; the PR script calls no merge endpoint (a test asserts it); the sandbox `main` needs a human approval; the run ends at awaiting human approval.
6. **What if the patch is wrong?** Seven validation stages including a suite the agent never saw; wrong patches were rejected in our tests; the PR body lists the risks; a person reviews. A patch can still pass everything and be wrong.
7. **How is the regression test made meaningful?** It is synthesized from the minimized recording and checked: it fails on the buggy app and passes on the fixed one. For two TaskBoard bugs the synthesized test did not discriminate, and we say so; the two demo scenarios do.
8. **How do you check overfitting to tests?** The agent sees only the visible test and the evidence. A separate suite it never sees decides acceptance, and a patch inspector blocks edits to tests, hard-coded answers and clamps. With so few bugs this is a small check, not a proof.
9. **What does a repair cost?** hb002: INR 0.83; hb004: INR 2.87, from the reported token counts, **locally computed, not Google-verified**. The log shows tokens in the total that are in neither count (probably hidden thinking); if billed as output that would add roughly INR 2.2 across the two runs, so treat the cost as a lower bound.
10. **How is the key protected?** It lives only in your user environment and is read by the budget proxy process. This page cannot receive a key, shows only yes or no, and the API process never reads it. The proxy refuses a call that would exceed the budget or an unpriced model.
11. **What is the sandbox weakness?** The repair agent runs on the host with its network limited to the budget proxy; validation runs in Docker. Host isolation is weaker than a container.
12. **Which applications are supported?** Three synthetic applications only: DemoShop, TaskBoard and demo-shop-l. It cannot analyse an arbitrary repository, and the UI says so.
13. **Is anything faked?** No stage claims to be live unless it ran live. Stored means replayed from a recorded real result; mock means a scripted local stand-in and is labelled; fixtures are recorded inputs.
14. **Why is CI not shown running?** The CI workflow has never run on GitHub; the same steps were run locally. The recording or the sandbox PR is the only evidence for that moment.
15. **What is future work?** The v5 study with harder, multi-file bugs; a real CI run; localization that is less tied; more applications; browser capture. The research caveats are on the Research status page.

## Appendix: Paid-mode rehearsal (owner only; do not run it from the assistant)

One real request costs about INR 0.6 to 1.3 for hb002 (worst case reserved: INR 4.33). The demo cap is INR 40 and 6 requests; 2 requests and INR 3.70 are used.

1. In your own PowerShell window: `scripts\demo_preflight.ps1` (key line must say present), then `scripts\demo_start.ps1`. Open `/demo`.
2. Pick **hb002**, mode **Live real repair (paid)**. Read the gate: estimate, worst case INR 4.33, budget remaining, demo caps.
3. Type `approve` in the box and click **Start paid run**. There is no key field; if one ever appeared, stop.
4. Expected: about 80 s (79 s last time). Repair row **LIVE RUN**, category ACCEPTED, 7 validation PASS rows, final panel awaiting human approval, no cap hit.
5. Check the ledger afterwards (read-only, no key): `$env:PYTHONPATH = "apps\backend\src"; python -m scripts.gemini_usage_report` (look at the `demo-golden` line: requests 3, cost up by about INR 0.8) and `python -m replaysmith.demo.e2e preflight` (demo requests used 3 of 6).
6. If it shows **CAP_HIT**: the model used its whole output budget. It was not retried and nothing was exported; do not rerun it in the room. If it shows a **refusal**: read the reasons (key absent, budget, Docker, price expired); the page falls back to the stored run with a banner and no money was spent.
7. For the room use the stored hb002 result, not a fresh paid run. A fresh run is only worth doing if you want to verify the live path once.
