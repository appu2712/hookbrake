# hbc-codex-recon.ps1 - one-shot reconciliation kit for HookBrake (Windows PowerShell 5.1)
#
# What it does, in order, stopping at the first step that breaks with a readable message:
#   1. checks python, git and the codex CLI are on PATH
#   2. clones the review branch at current HEAD into an isolated folder and prints the commit
#   3. creates a private venv, installs the checkout into it, and proves `hookbrake --help` responds
#   4. runs one real Codex CLI session with HookBrake's Codex hooks installed, so the session's own tool
#      output is compacted and the pointer/retrieval rows are recorded
#   5. captures BOTH usage sides from that same session: our collector's number from Codex's --json stream,
#      and Codex's own reported total from its rollout file
#   6. writes hb-recon.json and prints a short summary
#
# It does not sign you in to anything, does not touch your existing config or PATH, and keeps everything
# under -WorkDir. No bare `>` redirection is used anywhere: PowerShell 5.1 writes UTF-16 on `>`, which would
# corrupt both the JSONL capture and the JSON output.

[CmdletBinding()]
param(
    [string]$WorkDir = (Join-Path $env:USERPROFILE "hb-recon"),
    [string]$RepoUrl = "https://github.com/appu2712/hookbrake.git",
    [string]$Branch  = "review/audit-phase-a",
    [string]$Task    = "Run the test suite in this folder and summarise the failures you find."
)

$ErrorActionPreference = "Stop"

function Fail($step, $detail) {
    Write-Host ""
    Write-Host "FAILED at: $step" -ForegroundColor Red
    Write-Host $detail -ForegroundColor Red
    Write-Host ""
    Write-Host "Nothing was installed outside $WorkDir. Send the lines above to Aprameya." -ForegroundColor Yellow
    exit 1
}

function Have($name) {
    $c = Get-Command $name -ErrorAction SilentlyContinue
    if ($null -eq $c) { return $null }
    return $c.Source
}

Write-Host "HookBrake reconciliation kit" -ForegroundColor Cyan
Write-Host "work dir: $WorkDir"

# ---------------------------------------------------------------- 1. tools
$python = Have "python"
if (-not $python) { $python = Have "py" }
if (-not $python) { Fail "checking for python" "No 'python' or 'py' on PATH. Install Python 3.9 or newer from python.org and run this again." }
$pyVersion = & $python -c "import sys; print('%d.%d.%d' % sys.version_info[:3])" 2>&1
if ($LASTEXITCODE -ne 0) { Fail "checking python" "Found '$python' but it would not run: $pyVersion" }
Write-Host "python:  $python ($pyVersion)"
if ([version]($pyVersion.Split("-")[0]) -lt [version]"3.9.0") {
    Fail "checking python version" "Python $pyVersion is too old; HookBrake needs 3.9 or newer."
}

$git = Have "git"
if (-not $git) { Fail "checking for git" "No 'git' on PATH. Install Git for Windows and run this again." }
Write-Host "git:     $git"

$codex = Have "codex"
if (-not $codex) { Fail "checking for the Codex CLI" "No 'codex' on PATH. This kit needs the Codex CLI you already use; open a new terminal after installing it, or add it to PATH, then run this again." }
Write-Host "codex:   $codex"

if (-not (Test-Path $WorkDir)) { New-Item -ItemType Directory -Path $WorkDir | Out-Null }
$repoDir  = Join-Path $WorkDir "hookbrake"
$venvDir  = Join-Path $WorkDir "venv"
$homeDir  = Join-Path $WorkDir "hbhome"
$runFile  = Join-Path $WorkDir "codex-run.jsonl"
$outFile  = Join-Path $WorkDir "hb-recon.json"
$helperPy = Join-Path $WorkDir "recon_helper.py"

# ---------------------------------------------------------------- 2. checkout
if (-not (Test-Path (Join-Path $repoDir ".git"))) {
    Write-Host "cloning $Branch ..."
    & $git clone --quiet $RepoUrl $repoDir 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "cloning the repository" "git clone failed. Check network access to $RepoUrl." }
}
Push-Location $repoDir
try {
    & $git fetch --quiet origin $Branch 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "fetching the branch" "git fetch origin $Branch failed in $repoDir." }
    & $git checkout --quiet $Branch 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "checking out the branch" "git checkout $Branch failed in $repoDir." }
    & $git reset --hard --quiet "origin/$Branch" 2>&1 | Out-Null
    $sha = (& $git rev-parse HEAD).Trim()
    Write-Host "commit:  $sha"
}
finally { Pop-Location }

# ---------------------------------------------------------------- 3. venv
if (-not (Test-Path (Join-Path $venvDir "Scripts\python.exe"))) {
    Write-Host "creating an isolated venv ..."
    & $python -m venv $venvDir 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "creating the venv" "python -m venv failed at $venvDir." }
}
$venvPy = Join-Path $venvDir "Scripts\python.exe"
if (-not (Test-Path $venvPy)) { Fail "finding the venv python" "Expected $venvPy after creating the venv." }

Write-Host "preparing the venv (pip, setuptools) ..."
& $venvPy -m pip install --quiet --disable-pip-version-check --upgrade pip setuptools 2>&1 | Out-Null
# best effort: a Python 3.12 venv has no setuptools, and the editable install needs it. Not fatal on its own.

Write-Host "installing the checkout into the venv ..."
& $venvPy -m pip install --quiet --disable-pip-version-check -e $repoDir 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { Fail "installing the checkout" "pip install -e $repoDir failed inside the venv." }

$hookbrakeExe = Join-Path $venvDir "Scripts\hookbrake.exe"
if (-not (Test-Path $hookbrakeExe)) { Fail "finding the hookbrake entry point" "Expected $hookbrakeExe after installing. The package installed but its console script is missing." }

$help = & $hookbrakeExe --help 2>&1
if ($LASTEXITCODE -ne 0) { Fail "verifying hookbrake --help" "hookbrake --help exited $LASTEXITCODE. Output:`n$help" }
if (($help -join "`n") -notmatch "usage:") { Fail "verifying hookbrake --help" "hookbrake --help did not print a usage line. Output:`n$help" }
Write-Host "hookbrake: responds (usage line present)"

# ---------------------------------------------------------------- 4. one real Codex session, wrapped
$env:HOOKBRAKE_HOME = $homeDir
if (-not (Test-Path $homeDir)) { New-Item -ItemType Directory -Path $homeDir | Out-Null }

Write-Host ""
Write-Host "installing HookBrake's hooks for Codex (inside $repoDir only) ..."
Push-Location $repoDir
try {
    & $hookbrakeExe install --codex 2>&1 | ForEach-Object { Write-Host "  $_" }
    if ($LASTEXITCODE -ne 0) { Write-Host "  note: 'hookbrake install --codex' returned $LASTEXITCODE; the run below still measures usage." -ForegroundColor Yellow }
}
finally { Pop-Location }

$startedAt = Get-Date
Write-Host ""
Write-Host "running one Codex session through the wrapper. This uses your Codex plan quota, roughly a few thousand tokens." -ForegroundColor Cyan
Write-Host "(the session output is captured to $runFile)"

Push-Location $repoDir
try {
    $codexArgs = @("exec", "--json", "--cd", $repoDir, $Task)
    $all = @("wrap", "--", "codex") + $codexArgs
    # stdout only goes to the capture file (stderr stays on screen), and never through a bare '>':
    # PowerShell 5.1 writes UTF-16 there, which would corrupt the JSONL.
    & $hookbrakeExe @all | Out-File -FilePath $runFile -Encoding utf8
    $codexExit = $LASTEXITCODE
}
finally { Pop-Location }

Write-Host "codex exit: $codexExit (a non-zero exit is fine; the usage still counts)"

# ---------------------------------------------------------------- 5. reconcile both sides
@'
import json, os, sys, glob, time
sys.path.insert(0, os.path.join(os.environ["HB_REPO"], "src"))
from hookbrake import usage_collect as uc
from hookbrake.reconcile import reconcile

run_file = os.environ["HB_RUN_FILE"]
home_dir = os.environ["HB_HOME"]
started  = float(os.environ["HB_STARTED"])
out_file = os.environ["HB_OUT"]
sha      = os.environ["HB_SHA"]
exit_code = int(os.environ["HB_EXIT"])

report = {"commit": sha, "codex_exit": exit_code, "collected_at": time.strftime("%Y-%m-%dT%H:%M:%S")}

# our collector, from the codex --json stream
try:
    with open(run_file, encoding="utf-8-sig", errors="replace") as fh:
        collector, note = uc.ingest_codex_jsonl(fh.read().splitlines())
    report["collector"] = dict(collector.as_dict())
    report["collector_note"] = note
except Exception as exc:
    report["collector_error"] = "%s: %s" % (type(exc).__name__, exc)
    collector = None

# codex's own reported total, from the newest rollout file touched after the run started
candidates = []
for pattern in ("sessions/*/*/*/rollout-*.jsonl", "sessions/**/rollout-*.jsonl"):
    candidates += glob.glob(os.path.join(os.path.expanduser("~"), ".codex", pattern), recursive=True)
candidates = [p for p in candidates if os.path.getmtime(p) >= started - 5]
provider = None
if candidates:
    newest = max(candidates, key=os.path.getmtime)
    report["rollout_file"] = newest
    last_total = None
    try:
        with open(newest, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else rec
                for key in ("total_token_usage", "info"):
                    block = payload.get(key) if isinstance(payload, dict) else None
                    if isinstance(block, dict) and isinstance(block.get("total_token_usage"), dict):
                        block = block["total_token_usage"]
                    if isinstance(block, dict) and "input_tokens" in block:
                        last_total = block  # a running total: the LAST one is the session total
        if last_total:
            provider = uc.from_codex_total(last_total)
            report["provider"] = dict(provider.as_dict())
            report["provider_source"] = "rollout total_token_usage (last snapshot), provider-reported"
    except Exception as exc:
        report["provider_error"] = "%s: %s" % (type(exc).__name__, exc)
else:
    report["provider_error"] = "no rollout file under ~/.codex/sessions was modified during the run"

if collector is not None and provider is not None:
    rep = reconcile(collector, provider, session_id="codex-recon", source="codex exec --json vs rollout total")
    report["reconciliation"] = {
        "reconciled": rep.reconciled,
        "notes": rep.notes,
        "fields": [{"field": f.field, "collector": f.collector, "provider": f.provider,
                    "status": f.status, "delta": f.delta} for f in rep.fields],
    }

# the session's own compaction rows
rows = {"pointer_emitted": 0, "artifact_retrieval": 0, "other": 0}
db = os.path.join(home_dir, "state.db")
if os.path.exists(db):
    import sqlite3
    try:
        with sqlite3.connect(db) as conn:
            for event, n in conn.execute("SELECT event_type, COUNT(*) FROM metrics GROUP BY event_type"):
                rows[event if event in rows else "other"] += n
    except Exception as exc:
        report["metrics_error"] = "%s: %s" % (type(exc).__name__, exc)
report["metrics"] = rows

with open(out_file, "w", encoding="utf-8") as fh:
    json.dump(report, fh, indent=2)

print("")
print("HookBrake reconciliation")
print("  commit:            %s" % sha)
print("  collector total:   %s tokens" % (report.get("collector") or {}).get("total"))
print("  codex reported:    %s tokens" % (report.get("provider") or {}).get("total"))
rec = report.get("reconciliation")
print("  reconciled:        %s" % (rec["reconciled"] if rec else "not attempted"))
if rec and not rec["reconciled"]:
    print("  differences:       %s" % rec["notes"])
print("  pointer rows:      %s" % rows.get("pointer_emitted", 0))
print("  retrieval rows:    %s" % rows.get("artifact_retrieval", 0))
print("")
print("  file:              %s" % out_file)
'@ | Out-File -FilePath $helperPy -Encoding utf8

$env:HB_REPO    = $repoDir
$env:HB_RUN_FILE = $runFile
$env:HB_HOME    = $homeDir
$env:HB_STARTED = ([datetimeoffset]$startedAt).ToUnixTimeSeconds().ToString()
$env:HB_OUT     = $outFile
$env:HB_SHA     = $sha
$env:HB_EXIT    = "$codexExit"

& $venvPy $helperPy
if ($LASTEXITCODE -ne 0) { Fail "building the reconciliation file" "The helper failed; the captured stream is still at $runFile." }

Write-Host ""
Write-Host "Done. Send hb-recon.json (just that file) back." -ForegroundColor Green
Write-Host "It contains: the commit, our collector's token total, Codex's own reported total, the per-field reconciliation, and the pointer/retrieval counts for the session."
