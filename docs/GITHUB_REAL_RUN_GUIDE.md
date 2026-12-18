# Real GitHub PR + CI run: step-by-step guide (you do the account steps; nothing here has been run)

**Status (2026-12-18).** Everything that can be tested without your GitHub account has been tested locally: the PR adapter
(dry-run, local bare remote, mocked API), the CI status monitor, the CI workflow template (parsed), and
`scripts/real_pr_demo.ps1` (12 tests against a local bare remote and a mocked loopback API). **No real GitHub call has ever been made.**
The PR the script opens contains the KNOWN BUG-001 fix, labelled *"demo fix, human-authored control"*. It is **not** a model repair.

## What the real run proves, and what it does not
It exercises the push / pull-request / CI-check path with a human-authored change on a throwaway repository.
It says nothing about model repair quality. Do not describe it as such in the paper.

## Safety rules (kept by the script; do not work around them)
- Use a **throwaway repository** that contains only the DemoShop subtree and the CI workflow. Never this research repository.
- A **fine-grained token** limited to that one repository, with only *Contents: read/write* and *Pull requests: read/write*
  (plus *Metadata: read*, which GitHub adds automatically). No Actions, Administration, Workflows, or Secrets permission.
- The token lives only in a **user-level environment variable**. Never paste it into chat, a file, a commit, or a log.
- The script never merges. Branch protection (step e) means even a mistaken merge click needs CI and a human review.

## (a) Create the throwaway repository (in the browser, as you)
1. GitHub > New repository. Name it e.g. `replaysmith-demo-sandbox`. **Private**. Do NOT tick "Add a README" (an empty repo is simplest).
2. Note the exact `owner/name`. Below it is written `YOURNAME/replaysmith-demo-sandbox`.

## (b) Push ONLY the DemoShop subtree plus the CI workflow
The workflow file must sit at `.github/workflows/ci.yml` in the **sandbox repo root**, next to a `demo-shop/` directory
(the template triggers on `demo-shop/**` and runs with `working-directory: demo-shop`).
Run these in PowerShell. They build a fresh folder outside the research repository, so history, `storage/`, ground truth and held-out tests are never copied.

```powershell
$src = "D:\data\vs code\replay-smith"
$sb  = Join-Path $env:TEMP "replaysmith-demo-sandbox"
if (Test-Path $sb) { Remove-Item $sb -Recurse -Force }
New-Item -ItemType Directory -Path $sb | Out-Null
robocopy "$src\demo-shop" "$sb\demo-shop" /E /XD __pycache__ .pytest_cache .venv node_modules .git /XF *.pyc *.db *.sqlite | Out-Null
New-Item -ItemType Directory -Path "$sb\.github\workflows" -Force | Out-Null
Copy-Item "$src\demo-shop\.github\workflows\ci.yml" "$sb\.github\workflows\ci.yml"
Get-ChildItem $sb -Recurse -File | Where-Object { $_.FullName -match 'ground_truth|heldout|\.env|storage' }   # must print nothing
```

The last command must print nothing. If it prints anything, stop and tell me.
Then, still in PowerShell (replace the remote with your repo):

```powershell
Set-Location $sb
git init -b main
git add -A
git -c user.name="you" -c user.email="you@example.com" commit -m "chore: DemoShop sandbox for PR/CI demo"
git remote add origin https://github.com/YOURNAME/replaysmith-demo-sandbox.git
git push -u origin main
```

Git will ask you to sign in in the browser the first time (Git Credential Manager). That is your own login, not the token below.

## (c) Create the fine-grained token (in the browser, as you)
GitHub > Settings > Developer settings > Personal access tokens > **Fine-grained tokens** > Generate new token.
- Resource owner: you. Expiration: **7 days**.
- Repository access: **Only select repositories** > `replaysmith-demo-sandbox`.
- Repository permissions: **Contents: Read and write**, **Pull requests: Read and write**. Leave everything else at "No access".
- Generate, and keep the page open for the next step.

## (d) Store the token without pasting it into chat
Run in PowerShell. The prompt hides what you type; the value is never echoed:

```powershell
$s = Read-Host "Paste GitHub token" -AsSecureString
$p = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
[Environment]::SetEnvironmentVariable("REPLAYSMITH_GITHUB_TOKEN", $p, "User")
Remove-Variable s, p
```

Open a **new** terminal, then check it exists without printing it:

```powershell
$t = [Environment]::GetEnvironmentVariable("REPLAYSMITH_GITHUB_TOKEN","User"); "set=$([bool]$t) length=$($t.Length)"; Remove-Variable t
```

When you are done with the demo, delete the token on GitHub and run
`[Environment]::SetEnvironmentVariable("REPLAYSMITH_GITHUB_TOKEN",$null,"User")`.

## (e) Branch protection (in the browser, as you)
Sandbox repo > Settings > Branches > Add branch ruleset (or classic rule) for `main`:
- Require a pull request before merging, with **1 approval**.
- Require status checks to pass: select **`demo-shop-ci / test`** (it appears after the first workflow run; push a trivial commit or open the PR once, then come back and add it).
- Block force pushes and deletions. Do not allow bypass.

Also check Settings > Actions > General: "Fork pull request workflows" can stay default (the sandbox has no forks), and
"Workflow permissions" should be **Read repository contents**.

## (f) Allow-list, dry run, then the real run
1. Edit `scripts\real_pr_allowlist.txt` yourself and add one line: `YOURNAME/replaysmith-demo-sandbox`. It ships empty on purpose.
2. Dry run (no network, no token needed):

```powershell
Set-Location "D:\data\vs code\replay-smith"
.\scripts\real_pr_demo.ps1 -Repo YOURNAME/replaysmith-demo-sandbox
```

   Expect: `mode=DryRun`, the token line, `repo listed`, `fix patch: found`, and "Nothing was sent anywhere".
3. Real run. It asks you to type the repository name and refuses on any mismatch:

```powershell
.\scripts\real_pr_demo.ps1 -Repo YOURNAME/replaysmith-demo-sandbox -Mode Real
```

   What it does: reads the default branch from the API, clones, creates `replaysmith/demo-fix-<timestamp>`, applies the
   BUG-001 fix under `demo-shop/`, commits, pushes **that branch only**, opens a PR into the default branch, then polls the
   CI check runs (read-only) and prints `success`, `failure` or `pending/no_checks`. Exit codes: 0 success, 2 refused, 3 CI failed, 4 CI not finished in time.
   It never merges. Review the PR in the browser and merge it yourself, or close it.

## What the script refuses (all tested)
Token variable missing - repo not in the allow-list - repo not of the form `owner/name` - fix patch missing -
typed confirmation differs - hidden test hooks used without `-LocalTest` - non-local remote or non-loopback API in test mode.
It never targets the default branch for a push and never calls a merge endpoint.

## Workflow template lint (done without actionlint)
`actionlint` is not installed and installing it would download a binary, so it was not used. Instead the YAML was parsed
(PyYAML 6.0.3) and checked by hand against this checklist, all items satisfied:
- trigger is `pull_request` (not `pull_request_target`), `push` only on `main`, path-filtered to `demo-shop/**`
- top-level `permissions: contents: read`; no `secrets.*`, no `GITHUB_TOKEN` write use, no deployment step
- `concurrency` group with cancel-in-progress; `timeout-minutes: 15`; `working-directory: demo-shop`
- `actions/checkout@v4` with `persist-credentials: false`; `actions/setup-python@v5` (Python 3.11 with pip cache)
- steps: editable install with the `dev` extra, then `pytest tests`
Known limits: actions are pinned to major tags rather than commit SHAs (pin before using on a repo you care about);
CI uses Python 3.11 while local runs use 3.13; the workflow has never run on GitHub, so a first-run failure for an
environment reason (missing extra, path) is possible and would be a finding, not a pipeline fault.
