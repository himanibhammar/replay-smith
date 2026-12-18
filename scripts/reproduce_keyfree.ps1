<#
.SYNOPSIS
  Re-runs the key-free parts of the ReplaySmith research pipeline. No network, no model call, never reads GEMINI_API_KEY.

.DESCRIPTION
  Steps, in order, all logged to storage\research\reproduce_keyfree\run_<timestamp>.log:
    1. hash verification (canonical artifacts, ablation freezes, ground-truth manifests)
    2. unit tests (fast subset; -Full runs the whole backend suite, about 30 minutes with Docker up)
    3. minimization comparison on a reduced seed set (1 short workflow + the canonical one; -Full uses the pre-registered 20)
    4. TaskBoard pipeline on a reduced set (1 workload per bug; -Full uses 10)
    5. results report build (from the STORED result files, not from this run's reduced outputs)
  Reduced runs write to storage\research\reproduce_keyfree\ and never overwrite the stored research results.
  It uses port 8001 (and 8031/8032/8041): stop other ReplaySmith processes first. Fast mode took about 9.5 minutes on the reference machine (measured 2026-12-19: tests 20 s, minimization 232 s, TaskBoard 307 s)
  (the reduced minimization run dominates); timings are machine dependent.
.EXAMPLE
  .\scripts\reproduce_keyfree.ps1
  .\scripts\reproduce_keyfree.ps1 -Full
#>
[CmdletBinding()]
param([switch]$Full)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location -LiteralPath $root
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$outDir = Join-Path $root 'storage\research\reproduce_keyfree'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$log = Join-Path $outDir "run_$stamp.log"
# the key is never needed here; make sure no child process can see one
Remove-Item Env:\GEMINI_API_KEY -ErrorAction SilentlyContinue
Remove-Item Env:\GOOGLE_API_KEY -ErrorAction SilentlyContinue
$env:PYTHONUTF8 = '1'
$py = 'python'
$failed = @()

function Log([string]$line) { Add-Content -LiteralPath $log -Value $line -Encoding UTF8; Write-Host $line }

function Step([string]$name, [scriptblock]$body) {
    $t0 = Get-Date
    Log "[$(Get-Date -Format s)] === $name"
    # Native tools write warnings to stderr; that must not abort the step (PowerShell 5.1 turns stderr into errors under 'Stop').
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $global:LASTEXITCODE = 0
    try {
        & $body 2>&1 | ForEach-Object { Log "$_" }
        if ($LASTEXITCODE -ne 0) { throw "exit code $LASTEXITCODE" }
        Log "[$(Get-Date -Format s)] OK $name ($([int]((Get-Date) - $t0).TotalSeconds)s)"
    } catch {
        $script:failed += $name
        Log "[$(Get-Date -Format s)] FAILED $name : $_"
    } finally {
        $ErrorActionPreference = $prev
    }
}

Step '1 hash verification' {
    & $py -c @"
import hashlib, json, sys
exp = {
 'demo-shop/src/demo_shop/services/checkout_service.py': '8c32eda938ae1f2c1588d351a2b4e2042267c6f93ee09e06726031e7b04c76ee',
 'storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py': 'f0a0cd6c808aa839604edb394ca9096bfd90d6970dfd6d090a1c133984776f67',
 'storage/benchmarks/localization/loc_demoshop_bug001_report.json': 'fb592fa7ae7e255d206a8f18a01b5ce2dd62745a6d8118311d8a699be4253a2a'}
bad = [p for p, h in exp.items() if hashlib.sha256(open(p, 'rb').read()).hexdigest() != h]
print('canonical hashes:', 'ALL MATCH' if not bad else 'MISMATCH ' + str(bad))
sys.exit(1 if bad else 0)
"@
    if ($LASTEXITCODE -ne 0) { return }
    & $py -c @"
import hashlib, json, sys
sys.path.insert(0, 'apps/backend/src')
from replaysmith.engine.repair.ablation_freeze import verify_freeze_v4
pre = {'docs/research/ablation_freeze_2026-12-05.json': '43a6c75b', 'docs/research/ablation_freeze_2026-12-18_v3.json': '75e6d035',
       'docs/research/ablation_freeze_2026-12-18_v4.json': '5feaa2a3527feaa9b43cf7b595ae7b35f6dedf7886c5e92e2074f68c274e28de'}
bad = [p for p, h in pre.items() if not hashlib.sha256(open(p, 'rb').read()).hexdigest().startswith(h)]
print('freeze files unchanged:', 'YES' if not bad else 'NO ' + str(bad))
drift = verify_freeze_v4(json.load(open('docs/research/ablation_freeze_2026-12-18_v4.json')))
print('v4 freeze verifies against current code:', 'YES' if not drift else 'NO ' + str(drift))
sys.exit(1 if (bad or drift) else 0)
"@
}

Step '2 unit tests' {
    if ($Full) {
        & $py -m pytest apps/backend/tests -q -p no:cacheprovider -c apps/backend/pyproject.toml --rootdir=apps/backend
    } else {
        & $py -m pytest apps/backend/tests/test_minimization_baselines.py apps/backend/tests/test_real_pr_demo.py apps/backend/tests/test_github_pr_adapter.py apps/backend/tests/test_ci_status_and_workflow.py -q -p no:cacheprovider -c apps/backend/pyproject.toml --rootdir=apps/backend
        if ($LASTEXITCODE -eq 0) { & $py -m pytest taskboard-app/tests -q -p no:cacheprovider -c taskboard-app/pyproject.toml --rootdir=taskboard-app }
    }
}

$mw = if ($Full) { 20 } else { 1 }
$tw = if ($Full) { 10 } else { 1 }
$prereg = 'e6dbb4ccd5e9c93414dd6f528d49aa4ef472d8d4'

Step "3 minimization comparison ($mw workflows + canonical)" {
    & $py scripts/run_minimization_comparison.py --out "storage/research/reproduce_keyfree/minimization_$stamp" --workflows $mw --prereg-commit $prereg
    if ($LASTEXITCODE -eq 0) { $sum = & $py scripts/summarize_minimization_comparison.py --dir "storage/research/reproduce_keyfree/minimization_$stamp"; $sum | Select-Object -First 12 }
}

Step "4 TaskBoard pipeline ($tw workloads per bug)" {
    $tb = "storage/research/reproduce_keyfree/taskboard_$stamp"
    & $py scripts/taskboard_workloads.py --out "$tb/workloads" --per-bug $tw
    if ($LASTEXITCODE -eq 0) { & $py scripts/taskboard_pipeline.py --per-bug $tw --out "$tb/run" }
}

Step '5 results report (from stored result files)' {
    & $py scripts/build_results_report.py --out "storage/research/reproduce_keyfree/report_$stamp"
}

Log ""
if ($failed.Count -eq 0) { Log "REPRODUCE: all steps passed. Log: $log"; exit 0 }
else { Log "REPRODUCE: FAILED steps: $($failed -join '; '). Log: $log"; exit 1 }
