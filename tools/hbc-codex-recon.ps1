# hbc-codex-recon.ps1 - one-shot reconciliation kit for HookBrake (Windows PowerShell 5.1)
#
# What it does, in order, stopping at the first step that breaks with a readable message:
#   1. checks python, git and the codex CLI are on PATH, naming whichever is missing
#   2. clones the review branch at current HEAD into an isolated folder and prints the commit
#   3. creates a private venv, installs the checkout into it, and proves `hookbrake --help` responds
#   4. installs HookBrake's Codex hooks in that checkout only - that is the only thing putting HookBrake
#      in the session's path, so the tool output is compacted by the hooks rather than by a wrapper around
#      codex (wrapping codex would compact the very JSONL stream we need to measure)
#   5. runs one real Codex session, unwrapped, capturing its --json stream to a file
#   6. refuses to reconcile if that file is not clean JSONL line by line, and says which line broke
#   7. reconciles our collector against Codex's own reported total from its rollout file, writes hb-recon.json
#
# It does not sign you in to anything, does not touch your existing config or PATH, and keeps everything under
# -WorkDir. No bare `>` redirection is used anywhere: PowerShell 5.1 writes UTF-16 on `>`, which would corrupt
# both the JSONL capture and the JSON output.

[CmdletBinding()]
param(
    [string]$WorkDir = (Join-Path $env:USERPROFILE "hb-recon"),
    [string]$RepoUrl = "https://github.com/appu2712/hookbrake.git",
    [string]$Branch  = "review/audit-phase-a",
    [string]$Task    = "Run 'git log --stat -n 40' and then 'git log -p -n 3' in this folder, read the output, and tell me in a few sentences what changed recently."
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
# best effort: a Python 3.12 venv ships no setuptools and the editable install needs it

Write-Host "installing the checkout into the venv ..."
& $venvPy -m pip install --quiet --disable-pip-version-check -e $repoDir 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { Fail "installing the checkout" "pip install -e $repoDir failed inside the venv." }

$hookbrakeExe = Join-Path $venvDir "Scripts\hookbrake.exe"
if (-not (Test-Path $hookbrakeExe)) { Fail "finding the hookbrake entry point" "Expected $hookbrakeExe after installing. The package installed but its console script is missing." }

$help = & $hookbrakeExe --help 2>&1
if ($LASTEXITCODE -ne 0) { Fail "verifying hookbrake --help" "hookbrake --help exited $LASTEXITCODE. Output:`n$help" }
if (($help -join "`n") -notmatch "usage:") { Fail "verifying hookbrake --help" "hookbrake --help did not print a usage line. Output:`n$help" }
Write-Host "hookbrake: responds (usage line present)"

# ---------------------------------------------------------------- 4. hooks, not a wrapper
$env:HOOKBRAKE_HOME = $homeDir
if (-not (Test-Path $homeDir)) { New-Item -ItemType Directory -Path $homeDir | Out-Null }

Write-Host ""
Write-Host "installing HookBrake's Codex hooks in $repoDir only ..."
Push-Location $repoDir
try {
    & $hookbrakeExe install --codex 2>&1 | ForEach-Object { Write-Host "  $_" }
    if ($LASTEXITCODE -ne 0) { Fail "installing the Codex hooks" "hookbrake install --codex returned $LASTEXITCODE. Without the hooks the session is not compacted, so there is nothing to reconcile." }
}
finally { Pop-Location }

# ---------------------------------------------------------------- 5. one real Codex session, unwrapped
$startedAt = Get-Date
Write-Host ""
Write-Host "running one Codex session. This uses your Codex plan quota, roughly a few thousand tokens." -ForegroundColor Cyan
Write-Host "Codex runs unwrapped: its --json stream is the thing we measure, so nothing may sit in front of it."
Write-Host "(captured to $runFile)"

Push-Location $repoDir
try {
    $codexArgs = @("exec", "--json", "--cd", $repoDir, $Task)
    # stdout only goes to the capture file (stderr stays on screen), and never through a bare '>':
    # PowerShell 5.1 writes UTF-16 there, which would corrupt the JSONL.
    & $codex @codexArgs | Out-File -FilePath $runFile -Encoding utf8
    $codexExit = $LASTEXITCODE
}
finally { Pop-Location }

Write-Host "codex exit: $codexExit (a non-zero exit is fine; the usage still counts)"

# ---------------------------------------------------------------- 6. reconcile, with a JSONL guard
@'
import json, os, sys, glob, time, sqlite3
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

# --- the guard: a mangled stream must never produce a reconciliation row
lines, bad_line, bad_prefix = [], None, None
with open(run_file, encoding="utf-8-sig", errors="replace") as fh:
    for n, line in enumerate(fh, 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            json.loads(stripped)
        except ValueError:
            bad_line, bad_prefix = n, stripped[:160]
            break
        lines.append(stripped)

report["jsonl_valid"] = bad_line is None
report["jsonl_lines"] = len(lines)
if bad_line is not None:
    report["jsonl_bad_line"] = bad_line
    report["jsonl_bad_prefix"] = bad_prefix
    report["reconciliation"] = {"reconciled": False, "notes": "captured stream is not clean JSONL at line %d; refusing to reconcile a mangled stream" % bad_line}
else:
    collector = None
    try:
        collector, note = uc.ingest_codex_jsonl(lines)
        report["collector"] = dict(collector.as_dict())
        report["collector_note"] = note
    except Exception as exc:
        report["collector_error"] = "%s: %s" % (type(exc).__name__, exc)

    # Codex's own reported total: the LAST total_token_usage snapshot in the rollout, never a sum.
    candidates = glob.glob(os.path.join(os.path.expanduser("~"), ".codex", "sessions", "**", "rollout-*.jsonl"), recursive=True)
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
                    if not isinstance(payload, dict):
                        continue
                    block = payload.get("total_token_usage")
                    if not isinstance(block, dict) and isinstance(payload.get("info"), dict):
                        block = payload["info"].get("total_token_usage")
                    if isinstance(block, dict) and "input_tokens" in block:
                        last_total = block  # a running total: keep the last one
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
    elif "reconciliation" not in report:
        report["reconciliation"] = {"reconciled": False, "notes": "one side is missing; see collector_error/provider_error"}

# the session's own compaction rows
rows = {"pointer_emitted": 0, "artifact_retrieval": 0, "other": 0}
db = os.path.join(home_dir, "state.db")
if os.path.exists(db):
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
print("  captured stream:   %s lines, clean JSONL: %s" % (report["jsonl_lines"], report["jsonl_valid"]))
print("  collector total:   %s tokens" % (report.get("collector") or {}).get("total"))
print("  codex reported:    %s tokens" % (report.get("provider") or {}).get("total"))
rec = report.get("reconciliation") or {}
print("  reconciled:        %s" % rec.get("reconciled"))
if rec.get("notes"):
    print("  notes:             %s" % rec["notes"])
print("  pointer rows:      %s" % rows.get("pointer_emitted", 0))
print("  retrieval rows:    %s" % rows.get("artifact_retrieval", 0))
print("")
print("  file:              %s" % out_file)
'@ | Out-File -FilePath $helperPy -Encoding utf8

$env:HB_REPO     = $repoDir
$env:HB_RUN_FILE = $runFile
$env:HB_HOME     = $homeDir
$env:HB_STARTED  = ([datetimeoffset]$startedAt).ToUnixTimeSeconds().ToString()
$env:HB_OUT      = $outFile
$env:HB_SHA      = $sha
$env:HB_EXIT     = "$codexExit"

& $venvPy $helperPy
if ($LASTEXITCODE -ne 0) { Fail "building the reconciliation file" "The helper failed; the captured stream is still at $runFile." }

Write-Host ""
Write-Host "Done. Send hb-recon.json (just that file) back." -ForegroundColor Green
Write-Host "It contains: the commit, whether the captured stream parsed, our collector's total, Codex's own reported total, the per-field reconciliation, and the pointer/retrieval counts for the session."
