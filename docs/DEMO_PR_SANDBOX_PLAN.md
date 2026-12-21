# Demo PR sandbox plan (a plan only: nothing in this document has been executed)

Goal: show a pull request whose CI goes **red** with the ReplaySmith regression test (commit 1) and **green** with the model patch (commit 2), on a
repository the owner controls, without ReplaySmith ever merging anything.

Status of the pieces (all verified locally on 2026-12-21, no network, no push):

| piece | state |
|---|---|
| `python -m replaysmith.demo.e2e run ...` writes `pr/plan.json`, `PR_BODY.md`, `regression_test.py` and (accepted real runs only) `patch.diff` | done, leak-scanned |
| `scripts/real_pr_demo.ps1 -Package ... -Stage Test / Fix / Both` (two commits, one branch, one PR, never merges) | done; tested against a **local bare remote** and a **mock GitHub API** |
| `python -m replaysmith.demo.pr_rehearsal --run-dir <run>` (whole red-to-green rehearsal on a local bare remote) | done: commit 1 RED, commit 2 GREEN on the pushed trees |
| The sandbox repository itself | **not touched**; it holds DemoShop, not `demo-shop-l` |
| The CI workflow below on GitHub Actions | **never run on GitHub** (only its steps were run locally); treat as unverified until the first real run |

## Why the existing sandbox cannot be used as it is

1. `himanibhammar/replaysmith-demo-sandbox` holds a DemoShop subtree. The hb002 and hb004 defects live in `demo-shop-l`, a different application, so a patch for them does not apply.
2. Its `main` is protected: pull request required, **1 approval**, required check `test`, no force push, no bypass. GitHub does not let the author approve their own pull request, and the
   token belongs to the owner, so a ReplaySmith PR into `main` can never be approved by the owner alone. That is the designed human gate, but it makes `main` unusable for a one-person demo.
3. `main` is green on the buggy code until a regression test exists, so the red-to-green story needs a base that actually contains the defect and a workflow that runs the new test.

## Options

### (a) An unprotected base branch `demo-base-hb002` in the same repository (recommended)
- **What it is:** a new branch holding `demo-shop-l` with the hb002 defect injected plus `.github/workflows/ci.yml` (job id `test`). ReplaySmith branches are cut from it and the PR targets it.
- **Owner must approve:** pushing one new branch to the sandbox; creating or confirming a token limited to that repository; entering the repository in the allow-list file (her own file).
- **Risk:** low. `main`, its ruleset and its history are not touched. Confirm first that the ruleset targets `main` only (command 0 below); if it targets all branches, stop and use (b).
- **Audience sees:** a PR from `replaysmith/demo-hb002-<timestamp>` into `demo-base-hb002`; the `test` check fails on commit 1 (red), passes after commit 2 (green); the PR body with the
  evidence, the seven validation stages, the cost label and the "AI-generated; human review required; ReplaySmith never merges" line. The owner then reviews, and merging into the demo base (not `main`) is her own click.
- **Cost:** about 4 to 6 minutes live (two Actions runs, queue time included).

### (b) A second throwaway repository
- **What it is:** a new private repository, `demo-shop-l` plus CI on its default branch, PRs into that default branch. No ruleset, so the owner can merge her own PR.
- **Owner must approve:** creating the repository; adding it to the token's repository list (a fine-grained token is bound to chosen repositories); the allow-list entry.
- **Risk:** low, and fully separate from the protected sandbox. More setup (new repo, token edit) and one more repository to delete afterwards.
- **Audience sees:** the same as (a).

### (c) Temporarily relax the ruleset on the existing repository (not recommended)
- **What it is:** disable or loosen the `main` ruleset, replace the DemoShop content by `demo-shop-l`, run the demo, restore the ruleset.
- **Owner must approve:** changing branch protection and rewriting the content of `main`.
- **Risk:** highest. It weakens a security control for the duration, the restore can be forgotten, and it destroys the DemoShop content that PR #1 refers to. It also does not remove the need for a base branch with the right content.

**Recommendation: (a).** It needs the fewest approvals, does not weaken any protection, and keeps `main` and PR #1 exactly as they are. Fall back to (b) only if command 0 shows the ruleset covers every branch.

## Commands the OWNER would run for option (a) (every line marked "needs your approval" changes something outside this machine; nothing here has been run)

PowerShell 5.1, from `D:\data\vs code\replay-smith`. Do not paste a token into chat, a file or a command line.

```powershell
# 0. READ-ONLY check that the ruleset targets only main (look at conditions.ref_name.include; expect refs/heads/main or ~DEFAULT_BRANCH)
gh api repos/himanibhammar/replaysmith-demo-sandbox/rulesets
gh api repos/himanibhammar/replaysmith-demo-sandbox/rulesets/<id-from-the-list>
```

```powershell
# 1. Build the base tree on this machine (no network, no git): demo-shop-l + the hb002 defect + the CI workflow
$env:PYTHONPATH = "apps\backend\src"
python -m replaysmith.demo.pr_rehearsal --emit-base "$env:TEMP\rs_base_hb002" --scenario hb002
```

```powershell
# 2. NEEDS YOUR APPROVAL: push ONE new branch, demo-base-hb002, to the sandbox (it will sit next to main, unrelated history, main untouched)
Set-Location "$env:TEMP\rs_base_hb002"
git init -b demo-base-hb002
git add -A
git commit -m "base: demo-shop-l with the hb002 defect injected, plus a CI workflow"
git remote add origin https://github.com/himanibhammar/replaysmith-demo-sandbox.git
git push origin demo-base-hb002
Set-Location "D:\data\vs code\replay-smith"
```

```powershell
# 3. NEEDS YOUR APPROVAL (your own file): list the sandbox in scripts\real_pr_allowlist.txt, one line:  himanibhammar/replaysmith-demo-sandbox
#    The token must be a fine-grained token limited to that repository: Contents write, Pull requests write, Checks read, Metadata read.
#    Store it only as the user-level variable REPLAYSMITH_GITHUB_TOKEN. It expires 2027-01-19: revoke it after the demo.
```

```powershell
# 4. Produce the package (stored, offline; no model call, no cost)
$env:PYTHONPATH = "apps\backend\src"
python -m replaysmith.demo.e2e run --scenario hb002 --repair stored --analysis stored --offline --out storage\demo\pr-live-hb002
Get-Content storage\demo\pr-live-hb002\pr\plan.json
```

```powershell
# 5. Dry run (default mode; sends nothing, needs no token): shows both commits and the PR that would be opened
.\scripts\real_pr_demo.ps1 -Repo himanibhammar/replaysmith-demo-sandbox -Package storage\demo\pr-live-hb002\pr -BaseBranch demo-base-hb002
```

```powershell
# 6. NEEDS YOUR APPROVAL: push commit 1 (the regression test only) and open the PR. You will be asked to type the repository name, then PUSH TO SANDBOX.
#    The script refuses to run from a pipe or a script: type this yourself in an interactive PowerShell window.
.\scripts\real_pr_demo.ps1 -Repo himanibhammar/replaysmith-demo-sandbox -Package storage\demo\pr-live-hb002\pr -BaseBranch demo-base-hb002 -Mode Real -Stage Test
#    Expected: "CI is RED with only the regression test commit, as expected." (exit 0). A green result means the test does not discriminate (exit 3).
```

```powershell
# 7. NEEDS YOUR APPROVAL: push commit 2 (the model patch) onto the same branch. Use the branch name printed by step 6.
.\scripts\real_pr_demo.ps1 -Repo himanibhammar/replaysmith-demo-sandbox -Package storage\demo\pr-live-hb002\pr -BaseBranch demo-base-hb002 -Mode Real -Stage Fix -BranchName replaysmith/demo-hb002-<timestamp-from-plan.json>
#    Expected: CI GREEN. The pull request stays open. ReplaySmith never merges; you review it and decide.
```

Cleanup after the demo (also needs your approval): delete the branch `replaysmith/demo-hb002-<timestamp>` and `demo-base-hb002`, close the PR, and revoke or let the token expire (2027-01-19).

## Safety properties already enforced by the script (tested locally)

- Default mode is a dry run; a real push needs the repository in the allow-list, the token variable, the repository name typed, the exact phrase `PUSH TO SANDBOX`, and an interactive terminal (redirected input is refused before any network call).
- Only a new branch is pushed, never the default branch; no merge endpoint is called anywhere in the script.
- Commit 1 may add only `tests/regression/*.py`; the patch may touch only paths under `src/` (a patch that touches `.github/` or anything else is refused and nothing is pushed).
- The token never appears in output (scrubbed from git and API text); it is passed to git through an askpass helper, not on a command line.

## Limits to say out loud

- The CI template has been exercised only through its equivalent local steps, not on GitHub.
- The repair agent ran on the host with network access limited to the budget proxy, which is weaker isolation than Docker.
- Supported targets are DemoShop, TaskBoard and `demo-shop-l` only. No claim is made that ReplaySmith evidence improves repair success: that study is in progress.
