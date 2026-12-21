    # v5 runbook: freeze day to final report (PowerShell 5.1, no `&&`)

    Everything below is copy-paste. Run each block in a normal PowerShell window opened in the repository root. `PYTHONPATH` is set only where shown.
    Nothing here is run by the agent without your typed approval. The key is never typed, printed or logged by any step; steps only check that it is set.

    **Deadline.** The introductory price of `gemini-3.8-flash` (USD 0.75 in / 3.75 out per 1M tokens) is valid through **2026-12-31**. From 2027-01-01 Google lists
    USD 1.50 / 7.50 (twice as much). The price entry then expires, the proxy refuses every call, and preflight says NO-GO. To run after that date you must
    re-verify the page, add a new dated price entry, and create a NEW freeze version (earlier runs are not poolable with it). At the 2027 price K=5 with three
    bugs is at the edge of the budget (see `V5_COST_PLAN_MEASURED.md`); K=4 is the safe fallback.

    Expected durations are estimates from the v4 run (about 1.5 minutes per attempt including Docker validation) and from the mock rehearsal; the pacing
    (2 s between requests, 20 s between attempts) adds little.

    | Step | Time |
    |---|---|
    | Freeze day set-up (steps 0 to 5) | 20 to 30 min, mostly reading the price page |
    | Pilot: 16 attempts | about 30 to 40 min |
    | Selection + main freeze + preflight | 10 to 15 min |
    | Main: up to 45 attempts (K=5, three bugs) | about 80 to 120 min |

    ## 0. Keep the laptop awake (set now, restore at the end)

    Set (never sleep or hibernate, on charger and on battery):

    ```powershell
    powercfg /change standby-timeout-ac 0
    powercfg /change standby-timeout-dc 0
    powercfg /change hibernate-timeout-ac 0
    powercfg /change hibernate-timeout-dc 0
    powercfg /change monitor-timeout-ac 0
    ```

    Restore (pick the minutes you normally use):

    ```powershell
    powercfg /change standby-timeout-ac 30
    powercfg /change standby-timeout-dc 15
    powercfg /change hibernate-timeout-ac 60
    powercfg /change hibernate-timeout-dc 30
    powercfg /change monitor-timeout-ac 10
    ```

    Keep the charger plugged in for the whole run.

    ## 1. Docker and ports

    Start Docker Desktop yourself and wait until it is idle, then:

    ```powershell
    docker info --format '{{.ServerVersion}}'
    Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue
    ```

    The first prints a version; the second prints nothing. If something listens on 8001 (another project's server), stop that program yourself.

    ## 2. Branch and tree

    ```powershell
    git rev-parse --abbrev-ref HEAD
    git status --porcelain
    ```

    Expected: `v5-runner` (or a successor, never `main`) and no output. If you have uncommitted edits of your own, commit or stash them first: the runner
    refuses a dirty tree. `results/` is excluded locally via `.git/info/exclude`; `storage/experiments/` is git-ignored.

    ## 3. Price and FX verification (freeze day)

    ```powershell
    python scripts\v5_price_helper.py
    ```

    It prints the page to read and the fields to record. Open <https://ai.google.dev/gemini-api/docs/pricing>, find `gemini-3.8-flash` Standard tier and
    record: input and output price per 1M tokens, whether thinking is billed separately, the end date of the introductory price, the model id, the fetch time.
    For FX use a published reference rate (the entry cites the FBIL rate on rbi.org.in) with its date. If anything differs from the configured entry,
    **stop and tell the agent**; do not freeze. The helper edits nothing.

    ## 4. Pilot freeze: dry run, then your own confirmation

    ```powershell
    python scripts\freeze_v5.py --phase pilot --dry-run
    ```

    Read the listing (sealed code, specs, bugs, Aider version and flags, price, FX, plan lock). Then write it yourself, at a terminal:

    ```powershell
    python scripts\freeze_v5.py --phase pilot --write
    ```

    It asks you to type `I CONFIRM FREEZE v5a`. It refuses a pipe, a script, or an existing file. Commit the freeze file:

    ```powershell
    git add docs\research\ablation_freeze_*_v5a.json
    git commit -m "chore(research): freeze v5a (pilot)"
    ```

    ## 5. Pre-flight (pilot)

    ```powershell
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight_v5.ps1 -Phase pilot
    ```

    It must end with `GO (pilot)`. Any `NO-GO` reason is blocking; report it and stop. It sends no model request.

    ## 6. Start the pilot (needs your typed "approved" in chat)

    Tell the agent: `approved` (for the pilot). The agent runs, with the key present in YOUR user environment (it is read only by the proxy process):

    ```powershell
    $env:PYTHONPATH = "apps\backend\src"
    python -m replaysmith.engine.experiment.runner_v5 run --phase pilot --experiment v5-pilot-1 --freeze (Get-ChildItem docs\research\ablation_freeze_*_v5a.json | Select-Object -Last 1).FullName --i-have-approval
    ```

    Sixteen single-shot C0 attempts, seeded random order, sequential. Stop at any time by creating the file `storage\experiments\v5\v5-pilot-1\STOP`.
    If the process is killed, run the same command again: finished attempts are skipped and the killed one becomes INCOMPLETE (never rerun automatically).

    ## 7. Pilot checkpoint after 3 attempts

    The runner stops by itself and writes `storage\experiments\v5\v5-pilot-1\checkpoint_3.json`. Read it with the agent: measured input, output and thinking
    tokens, cost per attempt versus the reservation, raw usage fields, categories. Specifically look at `thinking_gap`:
    if `total - prompt - completion` is greater than 0 in any row, a corrected cost column is required and the main plan is recomputed before the main freeze.
    When you are satisfied, type **`continue`** in chat. The agent then runs:

    ```powershell
    python -m replaysmith.engine.experiment.runner_v5 approve-checkpoint --results storage\experiments\v5\v5-pilot-1 --n 3
    ```

    and starts the same `run` command again. It continues with the remaining 13 attempts.

    ## 8. Selection record

    When the pilot is complete:

    ```powershell
    python -m replaysmith.engine.experiment.runner_v5 select --pilot-results storage\experiments\v5\v5-pilot-1 --out docs\research\v5_selection_record.json
    ```

    Exit code 5 and "no discriminating bug found" mean the main study is **not run**; that is a result, report it. Otherwise commit the record:

    ```powershell
    git add docs\research\v5_selection_record.json
    git commit -m "chore(research): v5 selection record"
    ```

    ## 9. Main freeze (v5b): dry run, then your confirmation

    K is 5 if the E8 plan check passes on pilot-measured cost, else 4. Dry run:

    ```powershell
    $pilotFreeze = (Get-ChildItem docs\research\ablation_freeze_*_v5a.json | Select-Object -Last 1).FullName
    python scripts\freeze_v5.py --phase main --k 5 --pilot-freeze $pilotFreeze --dry-run
    ```

    Then write it (type `I CONFIRM FREEZE v5b`):

    ```powershell
    python scripts\freeze_v5.py --phase main --k 5 --pilot-freeze $pilotFreeze --write
    git add docs\research\ablation_freeze_*_v5b.json
    git commit -m "chore(research): freeze v5b (main)"
    ```

    ## 10. Pre-flight (main) and start (needs your typed "approved" in chat)

    ```powershell
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight_v5.ps1 -Phase main -K 5 -PilotResultsDir storage\experiments\v5\v5-pilot-1 -PilotFreezeFile $pilotFreeze
    ```

    `GO (main)` required. Tell the agent `approved` (for the main study). It runs:

    ```powershell
    $mainFreeze = (Get-ChildItem docs\research\ablation_freeze_*_v5b.json | Select-Object -Last 1).FullName
    python -m replaysmith.engine.experiment.runner_v5 run --phase main --experiment v5-main-1 --freeze $mainFreeze --selection docs\research\v5_selection_record.json --pilot-freeze $pilotFreeze --pilot-results storage\experiments\v5\v5-pilot-1 --i-have-approval
    ```

    ## 11. Main checkpoint after 9 attempts

    The runner computes actual cost versus the projection (E8 per-arm mean without the 1.5 multiplier). If actual exceeds **1.25 x projected** it stops and waits;
    otherwise it continues without asking. If it stopped, read `checkpoint_9.json` with the agent, decide, and type `continue` (the agent runs
    `approve-checkpoint --n 9`) or abort.

    ## 12. Completion and report

    ```powershell
    python -m replaysmith.engine.experiment.runner_v5 report --pilot-results storage\experiments\v5\v5-pilot-1 --main-results storage\experiments\v5\v5-main-1 --out results\v5_report
    ```

    The pilot and the main study are reported in separate tables; mock records are refused. Denominators, infrastructure failures and incomplete runs are listed apart.

    ## 13. Secret scan and cleanup

    ```powershell
    git grep -n -E "AIza[0-9A-Za-z_-]{20,}|ghp_[0-9A-Za-z]{20,}|github_pat_|sk-[0-9A-Za-z]{20,}" -- . ":(exclude)apps/backend/tests"
    Select-String -Path logs\gemini_usage\*.jsonl,storage\experiments\v5\*\runs\*.json -Pattern "AIza" -SimpleMatch -List
    ```

    Expected: no output. Then restore the power settings from step 0, stop Docker Desktop if you like, and archive `storage\experiments\v5\` as it is (append-only).

    ## What stops a run (all automatic)

    STOP file; dirty tree; branch `main`; frozen-hash mismatch; expired price entry; the per-request reservation or the E8 plan check no longer fitting the budget;
    two consecutive infrastructure failures; the key not present; a leak-scan abort; a checkpoint waiting for you. Rate-limit and network errors are recorded as
    INFRA_FAILURE and flagged for manual review; **nothing is rerun automatically**.
