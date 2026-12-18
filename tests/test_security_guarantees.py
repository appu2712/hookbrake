"""Directive 1.2 and 01.2: the security decisions survive optimization, and raw secrets reach no store.

Three guarantees, each observable from the outside:

* redaction happens before anything is stored. After a wrapped run whose output contains a secret, no file under the
  state home contains it, and the artifact that was written holds the redacted text.
* a denial stays a denial. Compaction being configured cannot soften a refusal, and a refusal prints no payload.
* a permitted command does not authorise a different one. The policy is evaluated on the whole command, so a permitted
  prefix cannot carry a destructive suffix through.

The AWS key is the documentation example, not a live credential.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "noisy_pytest_1fail59pass.txt"
PY_EXE = sys.executable
AWS_EXAMPLE = "AKIAIOSFODNN7EXAMPLE"


def _home(tmp_path: Path, name: str) -> Path:
    home = tmp_path / name
    (home / "art").mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        # A single-quoted TOML literal, so a Windows path needs no escaping and the file parses on any platform.
        "compact_threshold_chars = 500\ndigest_min_chars = 0\nartifacts_dir = '" + str(home / "art") + "'\n")
    return home


def _wrap(home: Path, command: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "HOOKBRAKE_HOME": str(home)}
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", "wrap", "--", "bash", "-c", command],
                          env=env, capture_output=True, text=True, timeout=120)


def test_no_raw_secret_reaches_any_stored_file(tmp_path):
    home = _home(tmp_path, "store")
    capture = tmp_path / "with-secret.log"
    capture.write_text(FIXTURE.read_text(encoding="utf-8") + f"token {AWS_EXAMPLE}\n", encoding="utf-8")
    out = _wrap(home, f"cat {capture}")
    assert out.returncode == 0, out.stderr
    stored = [p for p in home.rglob("*") if p.is_file()]
    assert stored, "the run must store something, or this test proves nothing"
    leaked = [str(p) for p in stored if AWS_EXAMPLE in p.read_text(encoding="utf-8", errors="replace")]
    assert leaked == [], f"raw secret reached {leaked}"
    assert AWS_EXAMPLE not in out.stdout


def test_a_denial_stays_a_denial_and_prints_no_payload(tmp_path):
    home = _home(tmp_path, "deny")
    out = _wrap(home, "rm -rf /")
    assert out.returncode == 2, "a refusal keeps its own exit status"
    assert out.stdout.strip() == "", "a refused command produces no payload to compact or leak"
    assert "destructive-rm" in out.stderr, "the refusal names the rule that fired"


def test_a_permitted_prefix_does_not_authorise_a_destructive_suffix(tmp_path):
    home = _home(tmp_path, "compound")
    allowed = _wrap(home, "echo hi")
    assert allowed.returncode == 0, allowed.stderr
    mixed = _wrap(home, "echo hi && rm -rf /")
    assert mixed.returncode == 2, "the whole command is evaluated, not just its first segment"
    assert "destructive-rm" in mixed.stderr
    benign = _wrap(home, "echo one && echo two")
    assert benign.returncode == 0 and "two" in benign.stdout
