<#
.SYNOPSIS
  Opens ONE demo pull request in a throwaway GitHub repository, waits for CI and reports. Never merges.

.DESCRIPTION
  The change in the PR is the KNOWN ground-truth BUG-001 fix applied by this script and labelled
  "demo fix, human-authored control". It is NOT a model repair. No model is called, no key other than the GitHub token is read.

  Default mode is DryRun: it prints what it would do and makes no network call, no clone and no push.
  Real mode refuses to run unless ALL of these hold:
    1. the token variable ($TokenVar, default REPLAYSMITH_GITHUB_TOKEN) exists (only its length is ever printed);
    2. the repository is listed in the allow-list file you edit (scripts\real_pr_allowlist.txt);
    3. the pull request is opened from a NEW branch, never from the repository default branch, and the push never targets the default branch;
    4. you type the repository name interactively to confirm;
    5. the fix patch exists and applies cleanly to the cloned subtree.
  Test hooks (-LocalTest, -RemoteUrl, -ApiBaseUrl, -ConfirmRepoForTest, -ConfirmPhraseForTest) only work with loopback/local targets and are refused otherwise.

  Real mode additionally needs an interactive terminal (redirected input is refused before any network call) and you must type PUSH TO SANDBOX.

  PACKAGE MODE (-Package <run>\pr): pushes the TWO-COMMIT demo branch described by plan.json instead of the BUG-001 control fix.
    -Stage Test : commit 1 only (the synthesized regression test), PR opened, CI expected RED on the buggy base.
    -Stage Fix  : commit 2 only (the model patch) onto the existing branch (-BranchName), CI expected GREEN.
    -Stage Both : both commits in one push (default).
  The PR targets -BaseBranch (default: the repository default branch; for the demo use an unprotected base such as demo-base-hb002). It never merges.

.EXAMPLE
  .\scripts\real_pr_demo.ps1 -Repo yourname/replaysmith-demo-sandbox                 # dry run
  .\scripts\real_pr_demo.ps1 -Repo yourname/replaysmith-demo-sandbox -Mode Real     # real (after you edited the allow-list)
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Repo,
    [ValidateSet('DryRun', 'Real')][string]$Mode = 'DryRun',
    [string]$AllowListFile = '',
    [string]$TokenVar = 'REPLAYSMITH_GITHUB_TOKEN',
    [string]$FixPatch = '',
    [string]$PatchDirectory = 'demo-shop',
    [int]$MaxCiPolls = 30,
    [int]$PollSeconds = 20,
    [switch]$LocalTest,
    [string]$RemoteUrl = '',
    [string]$ApiBaseUrl = '',
    [string]$ConfirmRepoForTest = '',
    [string]$ConfirmPhraseForTest = '',
    [string]$Package = '',
    [ValidateSet('Both', 'Test', 'Fix')][string]$Stage = 'Both',
    [string]$BaseBranch = '',
    [string]$BranchName = ''
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $AllowListFile) { $AllowListFile = Join-Path $here 'real_pr_allowlist.txt' }
if (-not $FixPatch) { $FixPatch = Join-Path (Split-Path -Parent $here) 'storage\benchmarks\ground_truth\BUG-001\patches\correct_fix.patch' }

function Refuse([string]$msg) { Write-Host "REFUSED: $msg" -ForegroundColor Red; exit 2 }
function Info([string]$msg) { Write-Host "[real-pr] $msg" }

# ---- 0. input validation -------------------------------------------------------------------------------------------
if ($Repo -notmatch '^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$') { Refuse "Repo must look like owner/name (got '$Repo')." }
$plan = $null
if ($Package) {
    $planFile = Join-Path $Package 'plan.json'
    if (-not (Test-Path -LiteralPath $planFile)) { Refuse "package plan not found at '$planFile'." }
    $plan = Get-Content -LiteralPath $planFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ([string]$plan.branch -notmatch '^replaysmith/demo-[a-z0-9]{3,12}-[0-9]{12}$') { Refuse "package branch '$($plan.branch)' is not replaysmith/demo-<scenario>-<timestamp>." }
    if ($Stage -eq 'Fix' -and -not $BranchName) { Refuse '-Stage Fix needs -BranchName (the branch pushed by -Stage Test).' }
    if ($BranchName -and $BranchName -ne [string]$plan.branch) { Refuse '-BranchName does not match the package plan branch.' }
    if (-not (Test-Path -LiteralPath (Join-Path $Package 'PR_BODY.md'))) { Refuse 'package PR_BODY.md is missing.' }
}
if (-not $LocalTest -and ($RemoteUrl -or $ApiBaseUrl -or $ConfirmRepoForTest -or $ConfirmPhraseForTest)) { Refuse 'test hooks (-RemoteUrl/-ApiBaseUrl/-ConfirmRepoForTest/-ConfirmPhraseForTest) require -LocalTest.' }
if ($LocalTest) {
    if (-not $RemoteUrl -or -not $ApiBaseUrl) { Refuse '-LocalTest needs both -RemoteUrl (a local path) and -ApiBaseUrl (a loopback URL).' }
    if ($RemoteUrl -match '^(https?|ssh|git)://|^git@') { Refuse "-LocalTest remote must be a local path, got '$RemoteUrl'." }
    $u = $null
    if (-not [Uri]::TryCreate($ApiBaseUrl, [UriKind]::Absolute, [ref]$u) -or ($u.Host -notin @('127.0.0.1', 'localhost', '[::1]', '::1'))) { Refuse "-LocalTest API must be loopback, got '$ApiBaseUrl'." }
    $apiBase = $ApiBaseUrl.TrimEnd('/')
    $remote = $RemoteUrl
} else {
    $apiBase = 'https://api.github.com'
    $remote = "https://github.com/$Repo.git"
}

# ---- 1. guards -----------------------------------------------------------------------------------------------------
$allowed = @()
if (Test-Path -LiteralPath $AllowListFile) {
    $allowed = @(Get-Content -LiteralPath $AllowListFile | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') })
}
$inAllowList = ($allowed | Where-Object { $_ -ieq $Repo }).Count -gt 0
$tokenValue = [Environment]::GetEnvironmentVariable($TokenVar)
$haveToken = -not [string]::IsNullOrEmpty($tokenValue)
$patchOk = if ($Package) { $true } else { Test-Path -LiteralPath $FixPatch }

Info "mode=$Mode repo=$Repo remote=$(if ($LocalTest) { 'LOCAL TEST' } else { 'github.com' })"
Info "token variable $TokenVar : $(if ($haveToken) { 'set, length ' + $tokenValue.Length } else { 'NOT set' })"
Info "allow-list ($AllowListFile): $(if ($inAllowList) { 'repo listed' } else { 'repo NOT listed' })"
if ($Package) { Info "package: $Package (stage $Stage, branch $($plan.branch), $(@($plan.commits).Count) commit(s) planned; base $(if ($BaseBranch) { $BaseBranch } else { 'repository default' }))" }
else { Info "fix patch: $(if ($patchOk) { 'found' } else { 'MISSING' })  (the known BUG-001 ground-truth fix, applied under $PatchDirectory/; a human-authored control, not a model repair)" }

if ($Mode -eq 'DryRun') {
    if ($Package) {
        Info "DRY RUN (package): would (1) verify the repo default branch via the API, (2) clone, (3) create branch $($plan.branch) from '$(if ($BaseBranch) { $BaseBranch } else { 'the default branch' })',"
        foreach ($c in @($plan.commits)) { Info "         commit $($c.n) [$($c.kind)]: $($c.message)  (CI expected $($c.ci_expected))" }
        Info '         then (4) push that branch only, (5) open a PR with the package body, (6) poll the CI check runs. It never merges. Nothing was sent anywhere.'
    } else {
        Info 'DRY RUN: would (1) verify the repo default branch via the API, (2) clone, (3) create branch replaysmith/demo-fix-<timestamp>,'
        Info '         (4) apply the fix patch, (5) commit, (6) push that branch only, (7) open a PR into the default branch,'
        Info '         (8) poll the CI check runs, (9) print the result. It never merges. Nothing was sent anywhere.'
    }
    if (-not $inAllowList) { Info 'note: a Real run would be refused until you add the repo to the allow-list file.' }
    if (-not $haveToken) { Info "note: a Real run would be refused until $TokenVar is set." }
    exit 0
}

if (-not $haveToken) { Refuse "$TokenVar is not set (set it as a user-level environment variable; never paste a token into chat or a file)." }
if (-not $inAllowList) { Refuse "'$Repo' is not in the allow-list file '$AllowListFile'. Edit that file yourself first." }
if (-not $patchOk) { Refuse "fix patch not found at '$FixPatch'." }
if (-not $LocalTest -and [Console]::IsInputRedirected) { Refuse 'a real push needs an interactive terminal (input is redirected). Run it yourself in PowerShell; nothing was sent.' }
if ($Repo -ieq 'replaysmith/replaysmith' -or $Repo -match '(?i)replay-?smith$' -and -not $LocalTest) { Info 'warning: the repo name looks like the research project; the allow-list must only contain a throwaway sandbox repo.' }

# ---- 2. helpers (token only ever travels in a header / askpass, never an argument or a log line) -----------------------
$headers = @{ Authorization = "Bearer $tokenValue"; Accept = 'application/vnd.github+json'; 'X-GitHub-Api-Version' = '2022-11-28'; 'User-Agent' = 'replaysmith-real-pr-demo' }
function Api([string]$method, [string]$path, $body = $null) {
    $p = @{ Method = $method; Uri = "$apiBase$path"; Headers = $headers; TimeoutSec = 60 }
    if ($null -ne $body) { $p.Body = ($body | ConvertTo-Json -Depth 5); $p.ContentType = 'application/json' }
    try { return Invoke-RestMethod @p } catch { Refuse ("API call $method $path failed: " + ($_.Exception.Message -replace [regex]::Escape($tokenValue), '***')) }
}
function Quote-Arg([string]$a) {
    if ($a -eq '') { return '""' }
    if ($a -notmatch '[\s"]') { return $a }
    $a = $a -replace '(\\*)"', '$1$1\"'
    $a = $a -replace '(\\+)$', '$1$1'
    return '"' + $a + '"'
}
# Native git runs as a child process with stdout and stderr captured SEPARATELY. Windows PowerShell 5.1 turns every stderr line of a native command into a terminating
# error under $ErrorActionPreference = 'Stop' (git writes progress and warnings to stderr), so success is decided by the exit code only.
function Invoke-Git([string[]]$GitArgs, [string]$Dir = '') {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = 'git.exe'
    $psi.Arguments = (($GitArgs | ForEach-Object { Quote-Arg $_ }) -join ' ')
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    if ($Dir) { $psi.WorkingDirectory = $Dir }
    $proc = [System.Diagnostics.Process]::Start($psi)
    $so = $proc.StandardOutput.ReadToEndAsync()
    $se = $proc.StandardError.ReadToEndAsync()
    $proc.WaitForExit()
    $text = [string]$so.Result
    $err = [string]$se.Result
    $code = $proc.ExitCode
    if ($tokenValue) { $text = $text -replace [regex]::Escape($tokenValue), '***'; $err = $err -replace [regex]::Escape($tokenValue), '***' }
    $script:GitStderr = $err
    if ($code -ne 0) { Refuse "git $($GitArgs[0]) failed (exit $code): $($err.Trim()) $($text.Trim())" }
    return $text
}

# ---- 3. repository facts and the branch rule -------------------------------------------------------------------------
$meta = Api 'GET' "/repos/$Repo"
$default = [string]$meta.default_branch
if (-not $default) { Refuse 'could not determine the repository default branch.' }
$branch = if ($Package) { [string]$plan.branch } else { 'replaysmith/demo-fix-' + (Get-Date -Format 'yyyyMMddHHmmss') }
$baseRef = if ($BaseBranch) { $BaseBranch } else { $default }
if ($baseRef -notmatch '^[A-Za-z0-9._/-]+$') { Refuse "base branch '$baseRef' has unexpected characters." }
if ($branch -ieq $default -or @('main', 'master', 'develop', 'trunk') -contains $branch.ToLower()) { Refuse "branch '$branch' would be the default/protected branch." }
Info "default branch is '$default'; pushing only the new branch '$branch' and opening a PR into '$baseRef'."

# ---- 4. interactive confirmation -------------------------------------------------------------------------------------
if ($LocalTest) { $typed = $ConfirmRepoForTest } else { $typed = Read-Host "Type the repository name ($Repo) to confirm opening a real pull request" }
if ($typed -cne $Repo) { Refuse 'confirmation text did not match the repository name; nothing was done.' }
if ($LocalTest) { $phrase = $ConfirmPhraseForTest } else { $phrase = Read-Host 'Type PUSH TO SANDBOX to push the branch' }
if ($phrase -cne 'PUSH TO SANDBOX') { Refuse 'the phrase PUSH TO SANDBOX was not typed; nothing was pushed.' }

# ---- 5. clone, patch, commit, push -----------------------------------------------------------------------------------
$work = Join-Path ([IO.Path]::GetTempPath()) ('rs_real_pr_' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$askpass = $null
try {
    if (-not $LocalTest) {
        $askpass = Join-Path ([IO.Path]::GetTempPath()) ('rs_askpass_' + [Guid]::NewGuid().ToString('N').Substring(0, 8) + '.cmd')
        Set-Content -LiteralPath $askpass -Encoding Ascii -Value @('@echo off', 'echo %~1 | findstr /i "username" >nul && (echo x-access-token) || (echo %REPLAYSMITH_PUSH_SECRET%)')
        $env:GIT_ASKPASS = $askpass; $env:GIT_TERMINAL_PROMPT = '0'; $env:REPLAYSMITH_PUSH_SECRET = $tokenValue
    }
    Invoke-Git -GitArgs @('clone', '--quiet', $remote, $work) | Out-Null
    Invoke-Git -GitArgs @('config', 'user.name', $(if ($Package) { 'ReplaySmith demo (AI-generated, needs human review)' } else { 'ReplaySmith demo (human-authored control)' })) -Dir $work | Out-Null
    Invoke-Git -GitArgs @('config', 'user.email', 'noreply@localhost') -Dir $work | Out-Null
    if ($Package) {
        if ($Stage -eq 'Fix') { Invoke-Git -GitArgs @('checkout', '-q', '-b', $branch, "origin/$branch") -Dir $work | Out-Null }
        else { Invoke-Git -GitArgs @('checkout', '-q', '-b', $branch, "origin/$baseRef") -Dir $work | Out-Null }
        $made = 0
        foreach ($c in @($plan.commits)) {
            if ($c.kind -eq 'regression_test' -and $Stage -ne 'Fix') {
                foreach ($a in @($c.add)) {
                    $dest = [string]$a.dest
                    if ($dest -notmatch '^tests/regression/[A-Za-z0-9._/-]+\.py$' -or $dest -match '\.\.') { Refuse "refusing to add '$dest': only tests/regression/*.py may be added by commit 1." }
                    if ([string]$a.src -notmatch '^[A-Za-z0-9._-]+$') { Refuse 'package test source name is not a plain file name.' }
                    $srcFile = Join-Path $Package ([string]$a.src)
                    if (-not (Test-Path -LiteralPath $srcFile)) { Refuse "package file '$($a.src)' is missing." }
                    $target = Join-Path $work ($dest -replace '/', '\')
                    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
                    Copy-Item -LiteralPath $srcFile -Destination $target -Force
                    Invoke-Git -GitArgs @('add', '--', $dest) -Dir $work | Out-Null
                }
                Invoke-Git -GitArgs @('commit', '-q', '-m', [string]$c.message) -Dir $work | Out-Null
                $made++
            }
            if ($c.kind -eq 'patch' -and $Stage -ne 'Test') {
                $patchFile = Join-Path $Package ([string]$c.patch)
                if (-not (Test-Path -LiteralPath $patchFile)) { Refuse 'the package has no patch file (a mock or unaccepted run never carries one).' }
                foreach ($m in [regex]::Matches((Get-Content -LiteralPath $patchFile -Raw -Encoding UTF8), '(?m)^(?:\+\+\+|---) [ab]/(\S+)')) {
                    if ($m.Groups[1].Value -notmatch '^src/' -or $m.Groups[1].Value -match '\.\.') { Refuse "the patch touches '$($m.Groups[1].Value)', outside src/; refused." }
                }
                Invoke-Git -GitArgs @('apply', '--check', $patchFile) -Dir $work | Out-Null
                Invoke-Git -GitArgs @('apply', $patchFile) -Dir $work | Out-Null
                Invoke-Git -GitArgs @('add', '-A') -Dir $work | Out-Null
                Invoke-Git -GitArgs @('commit', '-q', '-m', [string]$c.message) -Dir $work | Out-Null
                $made++
            }
        }
        if ($made -eq 0) { Refuse "the package has no commit for stage $Stage; nothing was pushed." }
    } else {
        Invoke-Git -GitArgs @('checkout', '-q', '-b', $branch) -Dir $work | Out-Null
        Invoke-Git -GitArgs @('apply', '--check', "--directory=$PatchDirectory", $FixPatch) -Dir $work | Out-Null
        Invoke-Git -GitArgs @('apply', "--directory=$PatchDirectory", $FixPatch) -Dir $work | Out-Null
        Invoke-Git -GitArgs @('add', '-A') -Dir $work | Out-Null
        Invoke-Git -GitArgs @('commit', '-q', '-m', 'fix(demo): apply the known BUG-001 coupon fix (demo fix, human-authored control, NOT a model repair)') -Dir $work | Out-Null
    }
    $sha = (Invoke-Git -GitArgs @('rev-parse', 'HEAD') -Dir $work).Trim()
    Invoke-Git -GitArgs @('push', '--quiet', 'origin', "${branch}:refs/heads/$branch") -Dir $work | Out-Null
    Info "pushed branch '$branch' ($($sha.Substring(0, 10)))"
} finally {
    if ($askpass) { Remove-Item -LiteralPath $askpass -Force -ErrorAction SilentlyContinue }
    Remove-Item Env:\GIT_ASKPASS, Env:\REPLAYSMITH_PUSH_SECRET -ErrorAction SilentlyContinue
}

# ---- 6. open the PR (never merged) -----------------------------------------------------------------------------------
if ($Package) {
    if ($Stage -eq 'Fix') { Info 'stage Fix: the pull request from stage Test is already open; none is created.' }
    else {
        $prBodyText = [string](Get-Content -LiteralPath (Join-Path $Package 'PR_BODY.md') -Raw -Encoding UTF8)    # plain string: a bare Get-Content -Raw value serializes as an object in PS 5.1
        $pr = Api 'POST' "/repos/$Repo/pulls" @{ title = [string]$plan.pr_title; head = $branch; base = $baseRef; body = $prBodyText }
        Info "opened PR #$($pr.number) $($pr.html_url)"
    }
} else {
$prBody = "Demo fix, human-authored control.`n`nThis pull request applies the KNOWN BUG-001 fix. It is NOT a model repair and was not produced by an AI agent. " +
          "It exists only to exercise the pull-request and CI path of the ReplaySmith research prototype. Do not merge automatically; a human reviews it."
$pr = Api 'POST' "/repos/$Repo/pulls" @{ title = 'Demo fix (human-authored control): BUG-001 fixed-amount coupon'; head = $branch; base = $default; body = $prBody }
Info "opened PR #$($pr.number) $($pr.html_url)"
}

# ---- 7. wait for CI (read-only) --------------------------------------------------------------------------------------
$bad = @('failure', 'cancelled', 'timed_out', 'action_required', 'startup_failure', 'stale')
$state = 'no_checks'
for ($i = 1; $i -le $MaxCiPolls; $i++) {
    $cr = Api 'GET' "/repos/$Repo/commits/$sha/check-runs"
    $runs = @($cr.check_runs)
    if ($runs.Count -eq 0) { $state = 'no_checks' }
    elseif (@($runs | Where-Object { $_.status -ne 'completed' }).Count -gt 0) {
        if (@($runs | Where-Object { $_.status -eq 'completed' -and $bad -contains $_.conclusion }).Count -gt 0) { $state = 'failure' } else { $state = 'pending' }
    }
    elseif (@($runs | Where-Object { $bad -contains $_.conclusion }).Count -gt 0) { $state = 'failure' }
    else { $state = 'success' }
    Info "CI poll $i/$MaxCiPolls : $state ($($runs.Count) check run(s))"
    if ($state -in @('success', 'failure')) { break }
    if ($i -lt $MaxCiPolls) { Start-Sleep -Seconds $PollSeconds }
}
Info "final CI state: $state. The PR is left open for a human to review; this script never merges."
if ($LocalTest) { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue } else { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue }
if ($Package -and $Stage -eq 'Test') {
    switch ($state) {
        'failure' { Info 'CI is RED with only the regression test commit, as expected.'; exit 0 }
        'success' { Info 'CI is GREEN with only the test commit: the regression test does not discriminate the bug. Not as expected.'; exit 3 }
        default { exit 4 }
    }
}
switch ($state) { 'success' { exit 0 } 'failure' { exit 3 } default { exit 4 } }
